// Direct browser calls to Google and ElevenLabs. Every paid request passes through startRun().

export const GOOGLE = "https://generativelanguage.googleapis.com";
export const ELEVENLABS = "https://api.elevenlabs.io";

const SERVICES = Object.freeze({
  google: Object.freeze({ name: "Google", origin: GOOGLE, header: "x-goog-api-key" }),
  elevenlabs: Object.freeze({ name: "ElevenLabs", origin: ELEVENLABS, header: "xi-api-key" }),
});
const SAMPLE_RATE = 24000;
const RETRY_STATUSES = new Set([429, 500, 502, 503, 504]);

// The only place a key exists. Nothing reads it back except request().
const keys = new Map();
// Each change to a key gives its service a new number. A plan holds the number, never the key.
const revisions = new Map(Object.keys(SERVICES).map(service => [service, 0]));
const runs = new Set();

function keyMoved(service) {
  revisions.set(service, revisions.get(service) + 1);
  for (const run of runs) if (run.services.includes(service)) run.abort();
}

export function setKey(service, value) {
  const key = value.trim();
  if (!Object.hasOwn(SERVICES, service)) throw new Error("Unknown service.");
  // A request header cannot carry other characters, and the browser error for them is hard to read.
  if (!/^[\x21-\x7e]+$/.test(key)) throw new Error("This key has a space or a character that keys do not use. Copy it again.");
  keys.set(service, key);
  keyMoved(service);
}
export const hasKey = service => keys.has(service);
export function clearKeys() {
  keys.clear();
  for (const service of revisions.keys()) keyMoved(service);
}
export const serviceName = service => SERVICES[service].name;

export class RunError extends Error {
  constructor(message, { status = 0, reason = "failed" } = {}) {
    super(message);
    this.name = "RunError";
    this.status = status;
    this.reason = reason;
  }
}

const keyChanged = () => new RunError("A key changed after you selected Run. Select Run again to use the current key.", { reason: "drift" });

function deepFreeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    Object.values(value).forEach(deepFreeze);
  }
  return value;
}

// ElevenLabs takes a language code without a region. The regional accent comes from the voice.
export const languageSent = ({ provider, language }) => provider === "elevenlabs" ? language.split("-")[0].toLowerCase() : language;

function speechRequest(item) {
  const { provider, model, voice, language, direction, text } = item;
  if (provider === "gemini") {
    const style = [language && `Speak in ${language}.`, direction].filter(Boolean).join(" ");
    const part = style ? { text, speechMetadata: { style } } : { text };
    return {
      service: "google",
      url: `${GOOGLE}/v1beta/models/${encodeURIComponent(model)}:generateContent`,
      body: {
        contents: [{ role: "user", parts: [part] }],
        generationConfig: {
          responseModalities: ["AUDIO"],
          speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } },
        },
      },
    };
  }
  if (provider === "elevenlabs") {
    const body = { text: direction ? `[${direction}] ${text}` : text, model_id: model };
    if (language) body.language_code = languageSent(item);
    return {
      service: "elevenlabs",
      url: `${ELEVENLABS}/v1/text-to-speech/${encodeURIComponent(voice)}?output_format=mp3_44100_128`,
      body,
    };
  }
  throw new RunError("Choose Gemini or ElevenLabs.", { reason: "settings" });
}

function checkItem(item) {
  if (!item.text) throw new RunError("Write a sentence to speak.", { reason: "settings" });
  if (!item.voice) throw new RunError("Choose a voice.", { reason: "settings" });
  if (item.provider === "elevenlabs" && item.language && !/^[a-z]{2,3}(-|$)/i.test(item.language)) {
    throw new RunError(`ElevenLabs needs a language code such as pt-PT. "${item.language}" is not a code.`, { reason: "settings" });
  }
}

function checkAccents(items) {
  const accents = new Map();
  for (const item of items.filter(({ provider }) => provider === "elevenlabs")) {
    const sound = JSON.stringify([item.voice, languageSent(item)]);
    const other = accents.get(sound) ?? item.language;
    if (other.toLowerCase() !== item.language.toLowerCase()) {
      throw new RunError(`${other} and ${item.language} have the same voice, so ElevenLabs would not change the accent. Give each accent its own voice ID.`, { reason: "settings" });
    }
    accents.set(sound, item.language);
  }
}

export function makePlan({ items, score, retries, decision }) {
  if (!Number.isSafeInteger(retries) || retries < 0) {
    throw new RunError("Retries must be a whole number, 0 or more.", { reason: "settings" });
  }
  const calls = items.flatMap((item, index) => {
    checkItem(item);
    const speech = { id: `speech-${index}`, kind: "speech", item: index, ...speechRequest(item) };
    if (!score) return [speech];
    return [speech, {
      id: `score-${index}`, kind: "score", item: index, service: "google", url: `${GOOGLE}/v1beta/decisions`,
      body: { model: decision.model, input: "audio from the speech call", questions: decision.questions },
    }];
  });
  checkAccents(items);
  const keyRevisions = Object.fromEntries([...new Set(calls.map(call => call.service))].map(service => [service, revisions.get(service)]));
  const plan = structuredClone({ items, calls, retries, maxCalls: calls.length * (1 + retries), keyRevisions });
  plan.fingerprint = JSON.stringify(plan);
  return deepFreeze(plan);
}

// Refuses a call before it leaves the browser when the settings or a key moved, or the ceiling is used up.
export function startRun(plan, currentPlan, signal) {
  if (!Object.isFrozen(plan) || !Object.isFrozen(plan.calls)) throw new RunError("The run needs a frozen plan.", { reason: "drift" });
  const attempts = new Map(plan.calls.map(call => [call, 0]));
  const controller = new AbortController();
  const stop = () => controller.abort(new RunError("You stopped the run.", { reason: "stopped" }));
  const run = { services: Object.keys(plan.keyRevisions), abort: () => controller.abort(keyChanged()) };
  let sent = 0;
  runs.add(run);
  if (signal?.aborted) stop();
  else signal?.addEventListener("abort", stop, { once: true });

  function guard(call) {
    controller.signal.throwIfAborted();
    if (run.services.some(service => revisions.get(service) !== plan.keyRevisions[service])) throw keyChanged();
    let fingerprint;
    try {
      fingerprint = currentPlan().fingerprint;
    } catch {
      fingerprint = null;
    }
    if (fingerprint !== plan.fingerprint) {
      throw new RunError("The settings changed after the call count was shown. Check the new count, then run again.", { reason: "drift" });
    }
    if (!attempts.has(call)) throw new RunError("This call is not in the plan.", { reason: "drift" });
    if (sent >= plan.maxCalls || attempts.get(call) > plan.retries) {
      throw new RunError(`The run reached its limit of ${plan.maxCalls} calls.`, { reason: "cap" });
    }
  }

  async function attempt(call, audio) {
    guard(call);
    let body = call.body;
    if (call.kind === "score") {
      body = { ...body, input: [{ type: "audio", data: toBase64(audio.bytes), mime_type: audio.mime }] };
    }
    const response = request(call, body, controller.signal);
    attempts.set(call, attempts.get(call) + 1);
    sent += 1;
    return response;
  }

  async function once(call, audio) {
    try {
      const response = await attempt(call, audio);
      const result = call.kind === "speech" ? await readSpeech(call, response) : await readScores(call, response);
      controller.signal.throwIfAborted();
      return result;
    } catch (error) {
      // A reply that arrives after a stop or a key change is dropped, whatever it says.
      controller.signal.throwIfAborted();
      throw error;
    }
  }

  async function send(call, audio) {
    for (;;) {
      try {
        return await once(call, audio);
      } catch (error) {
        if (!RETRY_STATUSES.has(error.status) || attempts.get(call) > plan.retries) throw error;
        await pause(1000 * 2 ** (attempts.get(call) - 1), controller.signal);
      }
    }
  }

  function close() {
    runs.delete(run);
    signal?.removeEventListener("abort", stop);
  }

  return Object.freeze({ attempt, send, close, get sent() { return sent; } });
}

function pause(milliseconds, signal) {
  return new Promise((resolve, reject) => {
    const stop = () => { clearTimeout(timer); reject(signal.reason); };
    const timer = setTimeout(() => { signal.removeEventListener("abort", stop); resolve(); }, milliseconds);
    if (signal.aborted) stop();
    else signal.addEventListener("abort", stop, { once: true });
  });
}

function request(call, body, signal) {
  const service = SERVICES[call.service];
  const url = new URL(call.url);
  if (!service || url.origin !== service.origin || url.username || url.password) {
    throw new RunError("This address does not belong to the chosen provider.", { reason: "origin" });
  }
  const key = keys.get(call.service);
  if (!key) throw new RunError(`Add your ${service.name} key first.`, { reason: "key" });
  return fetch(url, {
    method: "POST", mode: "cors", credentials: "omit", redirect: "error", cache: "no-store", referrerPolicy: "no-referrer",
    headers: { "Content-Type": "application/json", [service.header]: key }, body: JSON.stringify(body), signal,
  }).catch(() => {
    signal.throwIfAborted();
    throw new RunError(`The browser could not complete the call to ${service.name}. Check your connection and any browser extension that blocks requests.`, { reason: "network" });
  });
}

// A provider can repeat a key in its error text, so the page never reads that text.
function requireOk(call, response) {
  if (response.ok) return;
  const { name } = SERVICES[call.service];
  const { status } = response;
  const advice = status === 401 ? `${name} did not accept the key. Enter it again.`
    : status === 400 || status === 422 ? `${name} could not use the key or these settings. Check the key, voice, language, and text.`
    : status === 403 ? `This ${name} key does not have permission for this call. Check the key's permissions and your plan.`
    : status === 404 ? `${name} did not find this voice or model. Check the voice.`
    : status === 429 ? `${name} is limiting your calls or your quota is used up. Wait, or check your usage, then run again.`
    : status >= 500 ? `${name} had a problem. Run again.`
    : `${name} refused the call.`;
  throw new RunError(`${advice} (HTTP ${status})`, { status, reason: status === 401 || status === 403 ? "key" : "provider" });
}

async function readSpeech(call, response) {
  requireOk(call, response);
  if (call.service === "google") return geminiAudio(await response.json().catch(() => ({})));
  const bytes = new Uint8Array(await response.arrayBuffer());
  const mime = sniff(bytes);
  if (!mime) throw new RunError("ElevenLabs returned a reply without playable audio. Run again.", { reason: "provider" });
  return { bytes, mime };
}

const header = bytes => String.fromCharCode(...bytes.subarray(0, 12));
const isWav = bytes => header(bytes).startsWith("RIFF") && header(bytes).slice(8) === "WAVE";

function sniff(bytes) {
  if (isWav(bytes)) return "audio/wav";
  if (header(bytes).startsWith("ID3") || bytes[0] === 0xff && (bytes[1] & 0xe0) === 0xe0) return "audio/mpeg";
  return "";
}

export function geminiAudio(payload) {
  const parts = (payload.candidates?.[0]?.content?.parts ?? []).filter(part => !part.thought && part.inlineData);
  const refuse = message => { throw new RunError(message, { reason: "provider" }); };
  if (!parts.length) refuse("Google returned a reply without audio. Change the text or the direction, then run again.");
  const chunks = parts.map(({ inlineData }) => {
    const [type, ...settings] = String(inlineData.mimeType).toLowerCase().split(";").map(value => value.trim());
    const options = Object.fromEntries(settings.map(value => value.split("=").map(piece => piece.trim())));
    return { type, options, bytes: fromBase64(inlineData.data) };
  });
  if (chunks.some(chunk => !chunk.bytes.length)) refuse("Google returned empty audio. Run again.");
  if (chunks.length === 1 && ["audio/wav", "audio/x-wav", "audio/wave"].includes(chunks[0].type)) {
    if (!isWav(chunks[0].bytes)) refuse("Google returned a damaged WAV file. Run again.");
    return { bytes: chunks[0].bytes, mime: "audio/wav" };
  }
  for (const { type, options, bytes } of chunks) {
    // Raw samples can start with the same two bytes as an MP3 frame, so only a WAV header counts as a wrong format.
    if (type !== "audio/l16" || Number(options.rate ?? SAMPLE_RATE) !== SAMPLE_RATE || Number(options.channels ?? 1) !== 1 || isWav(bytes)) {
      refuse("Google returned an audio format that this page cannot play.");
    }
  }
  return { bytes: frameWav(chunks.map(chunk => chunk.bytes)), mime: "audio/wav" };
}

// Raw 24 kHz mono samples need a 44-byte WAV header before a browser can play them.
export function frameWav(chunks) {
  const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
  if (length % 2) throw new RunError("Google returned an incomplete audio sample. Run again.", { reason: "provider" });
  const bytes = new Uint8Array(44 + length);
  const view = new DataView(bytes.buffer);
  const label = (offset, text) => [...text].forEach((letter, index) => view.setUint8(offset + index, letter.charCodeAt(0)));
  label(0, "RIFF"); view.setUint32(4, 36 + length, true); label(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, SAMPLE_RATE, true); view.setUint32(28, SAMPLE_RATE * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  label(36, "data"); view.setUint32(40, length, true);
  let offset = 44;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  return bytes;
}

async function readScores(call, response) {
  requireOk(call, response);
  const payload = await response.json().catch(() => ({}));
  try {
    return parseAnswers(payload, call.body.questions);
  } catch (error) {
    throw new RunError(`Google returned scores that this page cannot read. ${error.message}`, { reason: "provider" });
  }
}

function normalize(weights) {
  if (weights.some(weight => typeof weight !== "number" || !Number.isFinite(weight) || weight < 0)) throw new Error("A probability is not valid.");
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  if (!(total > 0) || !Number.isFinite(total)) throw new Error("The probabilities have no total.");
  return weights.map(weight => weight / total);
}

export function parseAnswers(payload, questions) {
  return Object.fromEntries(Object.entries(questions).map(([name, question]) => {
    const answer = payload.answers?.[name];
    if (answer?.type !== question.type) throw new Error(`The answer for ${name} is missing or has the wrong type.`);
    if (question.type === "noul") {
      const yes = answer.noul;
      if (typeof yes !== "number" || !(yes >= 0 && yes <= 1)) throw new Error(`The answer for ${name} is not a probability.`);
      return [name, { type: "yes_no", levels: ["no", "yes"], pmf: [1 - yes, yes] }];
    }
    const labels = question.type === "score" ? question.criteria.map((_, index) => String(index)) : Object.keys(question.criteria);
    const given = answer.probabilities;
    if (!given || typeof given !== "object" || Object.keys(given).some(label => !labels.includes(label)) || labels.some(label => !Object.hasOwn(given, label))) {
      throw new Error(`The answer for ${name} does not match its options.`);
    }
    const levels = question.type === "score" ? labels.map(label => Number(label) + 1) : labels;
    return [name, { type: question.type, levels, pmf: normalize(labels.map(label => given[label])) }];
  }));
}

function toBase64(bytes) {
  let text = "";
  // A single spread of a long clip exceeds the engine's argument limit.
  for (let start = 0; start < bytes.length; start += 32768) text += String.fromCharCode(...bytes.subarray(start, start + 32768));
  return btoa(text);
}

function fromBase64(text) {
  try {
    return Uint8Array.from(atob(text), letter => letter.charCodeAt(0));
  } catch {
    throw new RunError("Google returned damaged audio. Run again.", { reason: "provider" });
  }
}
