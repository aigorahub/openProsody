import { RunError, clearKeys, hasKey, languageSent, makePlan, serviceName, setKey, startRun } from "./providers.js";

const $ = id => document.getElementById(id);
const VIEWS = ["listen", "compare", "try", "patterns"];
// Six columns leave no room for a readable sentence and player on a 900 px screen.
const MAX_ACCENTS = 5;
const PRESETS = [
  { id: "portuguese", label: "Portuguese", accents: ["pt-PT", "pt-BR"] },
  { id: "spanish", label: "Spanish", accents: ["es-ES", "es-MX"] },
  { id: "all", label: "All five accents", accents: ["en-US", "pt-PT", "pt-BR", "es-ES", "es-MX"] },
  { id: "one", label: "One accent", accents: ["en-US"] },
];
// Voices that the ElevenLabs library lists under each accent: Talia, Sofia, Raquel, Almudena, and Aurora.
const ACCENT_VOICES = {
  "en-US": "OZ0L6eISlOejga3XjDFt", "pt-PT": "MTAejQCmgXMzsj4Dgq5O", "pt-BR": "GDzHdQOi6jjf8zaXhCYD",
  "es-ES": "yCLssSosdMTxyB24Ts1n", "es-MX": "xNzgxl5bhNtLZLGgaHcN",
};

// Text always goes in as a text node, so provider replies and typed text cannot become markup.
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.className = value;
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter(child => child != null && child !== false));
  return node;
}
function svg(tag, attributes = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

const percent = value => `${Math.round(value * 100)}%`;
const mean = tag => tag.levels.reduce((sum, level, index) => sum + level * tag.pmf[index], 0);
const chance = (tag, level) => tag.pmf[tag.levels.indexOf(level)];
const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

/* Audio */

async function decode(bytes) {
  const context = new OfflineAudioContext(1, 1, 24000);
  // decodeAudioData empties the buffer it receives.
  const buffer = await context.decodeAudioData(bytes.slice().buffer);
  const samples = new Float32Array(buffer.length);
  for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
    const data = buffer.getChannelData(channel);
    for (let index = 0; index < data.length; index += 1) samples[index] += data[index] / buffer.numberOfChannels;
  }
  return { samples, rate: buffer.sampleRate, duration: buffer.duration };
}

function peaks({ samples }, bars) {
  const size = samples.length / bars;
  const values = Array.from({ length: bars }, (_, bar) => {
    let peak = 0;
    for (let index = Math.floor(bar * size); index < Math.floor((bar + 1) * size); index += 1) peak = Math.max(peak, Math.abs(samples[index]));
    return peak;
  });
  const top = Math.max(...values, 1e-6);
  return values.map(value => value / top);
}

const median = values => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};

function browserEstimates({ samples, rate, duration }) {
  const half = Float32Array.from({ length: samples.length >> 1 }, (_, index) => (samples[2 * index] + samples[2 * index + 1]) / 2);
  const step = Math.round(rate / 2 * 0.02);
  const size = step * 2;
  const levels = [];
  const pitches = [];
  let energy = 0;
  for (const value of samples) energy += value * value;
  for (let start = 0; start + size <= half.length; start += step) {
    let power = 0;
    for (let index = start; index < start + size; index += 1) power += half[index] ** 2;
    levels.push(10 * Math.log10(power / size + 1e-12));
  }
  const loudest = levels.reduce((top, level) => Math.max(top, level), -120);
  levels.forEach((level, frame) => {
    if (level < loudest - 30) return;
    const start = frame * step;
    let best = 0;
    let bestLag = 0;
    for (let lag = Math.floor(rate / 2 / 400); lag <= Math.ceil(rate / 2 / 70); lag += 1) {
      if (start + size + lag > half.length) break;
      let cross = 0; let left = 0; let right = 0;
      for (let index = start; index < start + size; index += 1) {
        cross += half[index] * half[index + lag]; left += half[index] ** 2; right += half[index + lag] ** 2;
      }
      const match = cross / Math.sqrt(left * right + 1e-12);
      // A longer lag must match clearly better, or the estimate falls an octave.
      if (match > best + 0.02) { best = match; bestLag = lag; }
    }
    if (best > 0.6) pitches.push(rate / 2 / bestLag);
  });
  let pause = 0;
  let gap = 0;
  const first = levels.findIndex(level => level >= loudest - 35);
  const last = levels.findLastIndex(level => level >= loudest - 35);
  levels.slice(Math.max(first, 0), last + 1).forEach(level => {
    if (level < loudest - 35) { gap += 0.02; return; }
    if (gap >= 0.15) pause += gap;
    gap = 0;
  });
  return {
    length_s: duration, pause_s: pause, level_dbfs: 10 * Math.log10(energy / Math.max(samples.length, 1) + 1e-12),
    median_pitch_hz: pitches.length ? median(pitches) : null,
  };
}

const ESTIMATES = [
  ["length_s", "Length", value => `${value.toFixed(1)} s`],
  ["pause_s", "Pauses", value => `${value.toFixed(1)} s`],
  ["level_dbfs", "Average level", value => `${value.toFixed(1)} dBFS`],
  ["median_pitch_hz", "Median pitch", value => value == null ? "Not found" : `${Math.round(value)} Hz`],
];

let playing = null;
// Clips in one comparison share a time scale, so a longer clip has a longer wave.
const setScale = (node, share) => { node.querySelector(".track").style.width = `${Math.max(share, 0.2) * 100}%`; };

function player({ source, label, tone, audio }) {
  const BARS = 72;
  const media = el("audio", { preload: "metadata", src: source });
  const button = el("button", { class: "play", type: "button", "aria-label": `Play ${label}` });
  const icon = svg("svg", { viewBox: "0 0 20 20", "aria-hidden": "true" });
  const shape = svg("path", { d: "M6 3.5v13l11-6.5z" });
  icon.append(shape);
  button.append(icon);
  const seek = el("input", { type: "range", min: 0, max: 1000, value: 0, step: 1, "aria-label": `Position in ${label}` });
  const wave = svg("svg", { viewBox: `0 0 ${BARS * 4} 48`, preserveAspectRatio: "none", "aria-hidden": "true" });
  const time = el("span", { class: "time" }, clock(0));
  const track = el("div", { class: "track" }, wave, seek);
  const bars = peaks(audio, BARS).map((height, index) => {
    const tall = Math.max(height * 44, 2);
    const bar = svg("rect", { x: index * 4, y: 24 - tall / 2, width: 2.4, height: tall, rx: 1 });
    wave.append(bar);
    return bar;
  });
  const total = audio.duration;
  const show = () => {
    const share = Math.min(media.currentTime / total, 1);
    bars.forEach((bar, index) => bar.classList.toggle("played", index / BARS < share));
    seek.value = String(Math.round(share * 1000));
    seek.setAttribute("aria-valuetext", `${clock(media.currentTime)} of ${clock(Math.round(total))}`);
    time.textContent = `${clock(media.currentTime)} / ${clock(Math.round(total))}`;
  };
  const face = () => {
    shape.setAttribute("d", media.paused ? "M6 3.5v13l11-6.5z" : "M5 4h3.5v12H5zM11.5 4H15v12h-3.5z");
    button.setAttribute("aria-label", `${media.paused ? "Play" : "Pause"} ${label}`);
  };
  let frame = 0;
  const follow = () => { show(); if (!media.paused) frame = requestAnimationFrame(follow); };
  button.addEventListener("click", () => {
    if (!media.paused) { media.pause(); return; }
    if (playing && playing !== media) playing.pause();
    playing = media;
    media.play().catch(() => { time.textContent = "This browser could not play the clip."; });
  });
  media.addEventListener("play", () => { face(); cancelAnimationFrame(frame); follow(); });
  media.addEventListener("pause", () => { face(); show(); });
  media.addEventListener("ended", () => { media.currentTime = 0; face(); show(); });
  seek.addEventListener("input", () => { media.currentTime = Number(seek.value) / 1000 * total; show(); });
  show();
  return el("div", { class: `player ${tone ?? ""}` }, el("div", { class: "player-body" }, button, el("div", { class: "lane" }, track), time, media));
}

/* Listen */

const INPUTS = [
  ["audio_direct", "Audio"], ["plain_transcript", "Plain words"],
  ["heard_marks_transcript", "Words with heard marks"], ["annotated_transcript", "Words with all marks"],
];
const fromTags = read => INPUTS.map(([input, label]) => [label, clip => read(clip.decision_tags[input])]);
// One model answers for every input, so a difference between rows comes from the input.
const MEASURES = [
  {
    label: "Hesitation", low: 0, high: 1, format: percent,
    about: "The probability that the voice hesitates before it gives a preference.",
    rows: fromTags(tags => chance(tags.audible_hesitation, "yes")),
  },
  {
    label: "Willing delivery", low: 0, high: 1, format: percent,
    about: "The probability that the delivery shows clear support and willingness.",
    rows: fromTags(tags => chance(tags.delivery, "affirmative")),
  },
  {
    label: "Liking, 1 to 9", low: 1, high: 9, format: value => value.toFixed(1),
    about: "The average of the predicted liking ratings on a nine point scale.",
    rows: fromTags(tags => mean(tags.liking)),
  },
];
const tones = clips => clips.map(clip => clip.requested_delivery === "positive" ? "warm" : "reluctant");

function renderPair(target, clips, heading) {
  const longest = Math.max(...clips.map(clip => clip.decoded.duration));
  target.replaceChildren(el("div", { class: "pair" }, clips.map((clip, index) => {
    const control = player({ source: `examples/${clip.audio}`, label: clip.title, tone: tones(clips)[index], audio: clip.decoded });
    setScale(control, clip.decoded.duration / longest);
    return el("figure", { class: "clip" },
      el("figcaption", {}, el(heading, { class: "clip-title" }, clip.title)),
      control,
      clip.sameWords ? null : el("p", { lang: clip.language }, clip.script_text),
      el("p", { class: "audio-score" }, el("strong", {}, percent(clip.scores.direct_audio.p_high)), " probability that the voice sounds pleased and willing"),
      el("p", { class: "note" }, `${clip.scorer_model} scored the audio and heard: ${clip.scores.direct_audio.cues}`));
  })));
}

function renderScores(target, clips, name, first) {
  const body = el("tbody", { role: "rowgroup" });
  const axis = el("th", { class: "strip", role: "columnheader", "aria-hidden": "true" });
  const about = el("p", { class: "note" });
  const colors = tones(clips);
  function choose(measure) {
    about.textContent = `${measure.about} ${clips[0].decision_model} scored every row.`;
    axis.replaceChildren(el("div", { class: "axis" }, el("span", {}, measure.format(measure.low)), el("span", {}, measure.format(measure.high))));
    body.replaceChildren(...measure.rows.map(([label, read]) => {
      const values = clips.map(read);
      const dots = values.map((value, index) => {
        const dot = el("span", { class: `dot ${colors[index]}` });
        dot.style.left = `${(value - measure.low) / (measure.high - measure.low) * 100}%`;
        return dot;
      });
      return el("tr", { role: "row" },
        el("th", { scope: "row", role: "rowheader" }, label),
        el("td", { class: "strip", role: "cell", "aria-hidden": "true" }, el("div", { class: "scale" }, dots)),
        values.map((value, index) => el("td", { role: "cell", class: `value ${colors[index]}`, "data-label": clips[index].title }, measure.format(value))));
    }));
  }
  const options = el("div", { class: "options", role: "radiogroup", "aria-label": "Measure" }, MEASURES.map((measure, index) =>
    el("label", {}, el("input", { type: "radio", name, checked: measure.label === first, onchange: () => choose(measure) }), el("span", {}, measure.label))));
  choose(MEASURES.find(({ label }) => label === first));
  target.replaceChildren(options, about,
    el("table", { class: "scores", role: "table" },
      el("thead", { role: "rowgroup" }, el("tr", { role: "row" },
        el("th", { scope: "col", role: "columnheader" }, "What the model received"),
        axis,
        clips.map((clip, index) => el("th", { scope: "col", role: "columnheader", class: `value ${colors[index]}` }, clip.title)))),
      body),
    el("details", {}, el("summary", {}, "Transcripts and clip details"), clips.map(clipDetails)));
}

function clipDetails(clip) {
  const views = [["Plain words", clip.transcript.plain], ["Words with heard marks", clip.transcript.heard_marks_only], ["Words with all marks", clip.transcript.all_marks]];
  const same = views.every(([, text]) => text === views[0][1]);
  const rows = [
    ["Script", clip.script_text],
    ...(same ? [["Transcript, all three versions", views[0][1]]] : views),
    ["Word check", clip.heard_word_match ? "The transcript has the same words as the script." : "The transcript has different words from the script."],
    ["Direction", clip.direction],
    ["Speech model", `${clip.model}, ${clip.voice}, ${clip.language}`],
  ].filter(([, value]) => value);
  return el("div", { class: "detail" }, el("h3", {}, clip.title),
    el("dl", { class: "definitions" }, rows.map(([term, value]) => el("div", {}, el("dt", {}, term), el("dd", {}, value)))),
    el("p", {}, el("a", { href: clip.terms, rel: "noreferrer" }, clip.attribution ? `Speech by ${clip.attribution}. Read the terms` : "Read the terms for this clip")));
}

async function loadListen() {
  const { clips } = await getJson("examples/provenance.json");
  await Promise.all(clips.map(async clip => {
    const response = await fetch(`examples/${clip.audio}`);
    if (!response.ok) throw new Error("missing clip");
    clip.decoded = await decode(new Uint8Array(await response.arrayBuffer()));
  }));
  const pair = provider => ["positive", "reluctant"].map(delivery => clips.find(clip => clip.provider === provider && clip.requested_delivery === delivery));
  const same = pair("gemini");
  const different = pair("elevenlabs");
  for (const clip of same) clip.sameWords = same.every(other => other.script_text === clip.script_text);
  $("shared-sentence").textContent = same[0].script_text;
  renderPair($("pair-same"), same, "h2");
  renderScores($("scores-same"), same, "measure-same", "Hesitation");
  renderPair($("pair-different"), different, "h3");
  renderScores($("scores-different"), different, "measure-different", "Willing delivery");
}

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} did not load`);
  return response.json();
}

/* Keys */

function setUpKeys() {
  const panel = $("key-template").content.firstElementChild.cloneNode(true);
  document.querySelector("#view-try .key-slot").append(panel);
  for (const service of ["google", "elevenlabs"]) {
    const field = $(`key-${service}`);
    field.addEventListener("change", () => {
      if (!field.value) return;
      const { value } = field;
      // An empty field gives the browser and password managers nothing to save.
      field.value = "";
      try {
        setKey(service, value);
        field.removeAttribute("aria-invalid");
        $("key-status").textContent = `${serviceName(service)} key added.`;
      } catch (error) {
        field.setAttribute("aria-invalid", "true");
        field.placeholder = error.message;
        $("key-status").textContent = error.message;
        return;
      }
      showKeys();
    });
  }
  $("clear-keys").addEventListener("click", () => {
    clearKeys();
    for (const service of ["google", "elevenlabs"]) { $(`key-${service}`).value = ""; $(`key-${service}`).removeAttribute("aria-invalid"); }
    $("key-status").textContent = "Keys cleared.";
    showKeys();
  });
  // A page restored from the back button must not bring a typed key back.
  addEventListener("pagehide", () => { for (const service of ["google", "elevenlabs"]) $(`key-${service}`).value = ""; });
  showKeys();
}
function showKeys() {
  for (const service of ["google", "elevenlabs"]) $(`key-${service}`).placeholder = hasKey(service) ? "Added. Paste to replace" : "Paste a key";
  $("clear-keys").disabled = !hasKey("google") && !hasKey("elevenlabs");
  // The count on screen belongs to one set of keys.
  for (const runner of runners) runner.refresh();
}

/* Paid runs, shared by Compare accents and Try it */

let library;
const runners = [];
const decisionTags = { audible_hesitation: "Audible hesitation", delivery: "Willing delivery", liking: "Liking, 1 to 9" };
const readTag = {
  audible_hesitation: tag => percent(chance(tag, "yes")), delivery: tag => percent(chance(tag, "affirmative")), liking: tag => mean(tag).toFixed(1),
};

function setUpRunner({ name, read, onResult, onStart, onState, failed = message => message }) {
  const fields = $(`${name}-fields`);
  const run = $(`${name}-run`);
  const stop = $(`${name}-stop`);
  const count = $(`${name}-count`);
  const message = $(`${name}-message`);
  let shown = null;
  let active = null;

  const say = (text = "") => { message.textContent = text; message.hidden = !text; };
  function refresh() {
    if (active) return;
    try {
      shown = makePlan(read());
      const { calls, maxCalls, retries } = shown;
      count.textContent = retries ? `${plural(calls.length, "call")}. ${maxCalls} at most with retries.` : `${plural(calls.length, "call")}. No retries.`;
      run.disabled = false;
    } catch (error) {
      shown = null;
      count.textContent = error instanceof RunError ? error.message : "These settings are not complete.";
      run.disabled = true;
    }
  }

  async function start() {
    say();
    const plan = shown;
    const missing = [...new Set(plan.calls.map(call => call.service))].find(service => !hasKey(service));
    if (missing) {
      say(`Add your ${serviceName(missing)} key, then select Run.`);
      $(`key-${missing}`).focus();
      return;
    }
    const stopper = new AbortController();
    const session = startRun(plan, () => makePlan(read()), stopper.signal);
    active = stopper;
    fields.disabled = true;
    run.disabled = true;
    stop.hidden = false;
    onState?.();
    let started = false;
    const failures = [];
    let fatal = "";
    const refused = new Set();
    try {
      for (const [index, item] of plan.items.entries()) {
        const calls = plan.calls.filter(call => call.item === index);
        const result = { item, audio: null, scores: null, estimates: null, error: "", sent: 0 };
        const before = session.sent;
        for (const call of calls) {
          if (refused.has(call.service)) { result.error ||= `Not sent, because ${serviceName(call.service)} refused the key on an earlier call.`; break; }
          count.textContent = `Call ${plan.calls.indexOf(call) + 1} of ${plan.calls.length}`;
          try {
            if (call.kind === "speech") {
              const audio = await session.send(call);
              const decoded = await decode(audio.bytes).catch(() => { throw new RunError("This browser could not read the audio.", { reason: "provider" }); });
              result.audio = { ...audio, decoded, url: URL.createObjectURL(new Blob([audio.bytes], { type: audio.mime })) };
              result.estimates = browserEstimates(decoded);
            } else {
              result.scores = await session.send(call, result.audio);
            }
          } catch (error) {
            if (!(error instanceof RunError)) throw error;
            if (["drift", "cap", "stopped", "origin"].includes(error.reason)) {
              result.error = error.message;
              result.sent = session.sent - before;
              if (result.audio) { if (!started) onStart?.(plan); started = true; onResult(index, result); }
              throw error;
            }
            if (error.reason === "key") refused.add(call.service);
            result.error = error.message;
            failures.push(error.message);
            break;
          }
        }
        result.sent = session.sent - before;
        if (!started) onStart?.(plan);
        started = true;
        onResult(index, result);
      }
    } catch (error) {
      fatal = error instanceof RunError ? error.message : "The page had a problem. Reload it and run again.";
    }
    session.close();
    active = null;
    fields.disabled = false;
    stop.hidden = true;
    say(fatal || (failures.length ? failed(failures[0], failures.length, plan.items.length) : ""));
    onState?.();
    refresh();
  }

  fields.addEventListener("input", refresh);
  run.addEventListener("click", start);
  stop.addEventListener("click", () => active?.abort());
  const runner = { refresh, running: () => Boolean(active) };
  runners.push(runner);
  return runner;
}

/* Downloads */

function save(name, type, content) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
const fileName = (...parts) => parts.join("-").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

function csvCell(value) {
  if (value == null) return "";
  if (typeof value === "number") return String(value);
  // A spreadsheet runs text that starts with these characters as a formula.
  const text = /^\s*[=+\-@\t\r\n]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function record({ item, audio, scores, estimates, error, sent }) {
  return {
    provider: item.provider, model: item.model, voice: item.voice, language: item.language, language_sent: languageSent(item), direction: item.direction, text: item.text,
    calls_sent: sent, audio_type: audio?.mime ?? "", error,
    ...Object.fromEntries(ESTIMATES.map(([key]) => [`browser_estimate_${key}`, estimates?.[key] ?? null])),
    audible_hesitation_yes: scores ? chance(scores.audible_hesitation, "yes") : null,
    ...Object.fromEntries(["affirmative", "reluctant", "neutral"].map(level => [`delivery_${level}`, scores ? chance(scores.delivery, level) : null])),
    liking_mean: scores ? mean(scores.liking) : null,
  };
}
function setUpDownloads(name, results) {
  $(`${name}-csv`).addEventListener("click", () => {
    const rows = results().map(record);
    const columns = Object.keys(rows[0]);
    const lines = [columns, ...rows.map(row => columns.map(column => row[column]))].map(cells => cells.map(csvCell).join(","));
    save(`openprosody-${name}.csv`, "text/csv;charset=utf-8", `\ufeff${lines.join("\r\n")}\r\n`);
  });
  $(`${name}-json`).addEventListener("click", () => {
    const rows = results().map(result => ({ ...record(result), decision_pmfs: result.scores }));
    save(`openprosody-${name}.json`, "application/json", `${JSON.stringify({ schema_version: 1, decision_model: library.decision.model, results: rows }, null, 2)}\n`);
  });
  return () => { for (const kind of ["csv", "json"]) $(`${name}-${kind}`).hidden = !results().length; };
}
function downloadAudio(result) {
  const { item, audio } = result;
  const extension = audio.mime === "audio/wav" ? "wav" : "mp3";
  return el("button", { type: "button", onclick: () => save(`${fileName("openprosody", item.provider, item.voice, item.language)}.${extension}`, audio.mime, audio.bytes) }, `Download ${extension.toUpperCase()}`);
}

/* Voices */

const providerDefaults = provider => ({ model: library.speech[provider].model, voices: library.speech[provider].voices });
const deliveryText = (provider, id) => library.deliveries[id][provider === "elevenlabs" ? "tag" : "direction"];

function switchVoice(field, provider) {
  field.setAttribute("list", `${provider}-voices`);
  field.value = providerDefaults(provider).voices[0];
}

/* Compare accents */

const compare = { columns: [], results: [] };

function readCompare() {
  const provider = $("compare-provider").value;
  const choice = $("compare-delivery").value;
  const deliveries = choice === "both" ? ["warm", "hesitant"] : [choice];
  const items = deliveries.flatMap(delivery => compare.columns.map(column => ({
    provider, model: providerDefaults(provider).model, voice: (provider === "elevenlabs" ? column.voiceField : $("compare-voice")).value.trim(),
    language: column.languageField.value.trim(), direction: deliveryText(provider, delivery), text: column.textField.value.trim(),
  })));
  return { items, score: $("compare-score").checked, retries: $("compare-retries").valueAsNumber, decision: library.decision };
}

function column(language) {
  const languageField = el("input", { list: "languages", autocomplete: "off", spellcheck: "false", "aria-label": "Accent" });
  languageField.value = language;
  const textField = el("textarea", { rows: 3 });
  textField.value = library.sentences[language] ?? "";
  const voiceField = el("input", { autocomplete: "off", spellcheck: "false" });
  voiceField.value = ACCENT_VOICES[language] ?? "";
  const entry = { languageField, textField, voiceField, sentence: textField.value, voice: voiceField.value };
  languageField.addEventListener("change", () => {
    const accent = languageField.value.trim();
    const known = library.sentences[accent];
    if (known && textField.value === entry.sentence) { textField.value = known; entry.sentence = known; }
    if (voiceField.value === entry.voice) { entry.voice = ACCENT_VOICES[accent] ?? ""; voiceField.value = entry.voice; }
    clearCompare();
    compareRunner.refresh();
  });
  for (const field of [textField, voiceField]) field.addEventListener("input", clearCompare);
  return entry;
}

// Old clips would sit under settings that did not make them.
function clearCompare() {
  compare.results.forEach(result => result?.audio && URL.revokeObjectURL(result.audio.url));
  compare.results = [];
  drawCompare();
}

function setAccents(languages) {
  compare.columns = languages.map(column);
  clearCompare();
}

function drawCompare() {
  const { columns, results } = compare;
  const names = columns.map(({ languageField }) => languageField.value.trim() || "New accent");
  const choice = $("compare-delivery").value;
  const deliveries = choice === "both" ? ["warm", "hesitant"] : [choice];
  const cell = (index, ...content) => el("td", { role: "cell", "data-label": names[index] }, content);
  const group = label => el("tr", { role: "row", class: "group" }, el("th", { scope: "rowgroup", role: "rowheader", colspan: columns.length + 1 }, label));
  const row = (label, cells) => el("tr", { role: "row" }, el("th", { scope: "row", role: "rowheader" }, label), cells);
  const focused = document.activeElement;
  const running = Boolean(compareRunner?.running());
  for (const { languageField, textField, voiceField } of columns) languageField.disabled = textField.disabled = voiceField.disabled = running;
  const ownVoices = $("compare-provider").value === "elevenlabs";
  $("compare-shared-voice").hidden = ownVoices;
  $("compare-voice-note").hidden = !ownVoices;

  const head = el("tr", { role: "row", class: "accents" }, el("th", { scope: "col", role: "columnheader" }, "Accent"),
    columns.map((entry, index) => el("th", { scope: "col", role: "columnheader" }, el("div", { class: "accent" }, entry.languageField,
      columns.length > 1 ? el("button", {
        type: "button", class: "plain", disabled: running, "aria-label": `Remove ${names[index]}`,
        onclick: () => { compare.columns.splice(index, 1); clearCompare(); compareRunner.refresh(); },
      }, "Remove") : null))));
  const rows = [row("Sentence", columns.map((entry, index) => {
    entry.textField.setAttribute("aria-label", `Sentence for ${names[index]}`);
    entry.textField.lang = entry.languageField.value.trim();
    return cell(index, entry.textField);
  }))];
  if (ownVoices) {
    rows.push(row("Voice ID", columns.map((entry, index) => {
      entry.voiceField.setAttribute("aria-label", `Voice ID for ${names[index]}`);
      return cell(index, entry.voiceField);
    })));
  }
  const durations = results.map(result => result?.audio?.decoded.duration ?? 0);
  deliveries.forEach((delivery, block) => {
    const set = columns.map((_, index) => results[block * columns.length + index]);
    const tone = delivery === "warm" ? "warm" : "reluctant";
    const title = delivery === "warm" ? "Warm" : "Hesitant";
    rows.push(row(`${title} clip`, columns.map((_, index) => {
      const result = set[index];
      if (!result) return cell(index, el("p", { class: "empty" }, "No clip yet"));
      // The same nodes return on each redraw, so a clip keeps playing while others arrive.
      result.nodes ??= [
        result.audio ? player({ source: result.audio.url, label: `${title}, ${names[index]}`, tone, audio: result.audio.decoded }) : null,
        result.error ? el("p", { class: "message" }, result.error) : null,
        result.audio ? downloadAudio(result) : null,
      ].filter(Boolean);
      if (result.audio) setScale(result.nodes[0], result.audio.decoded.duration / Math.max(...durations));
      return cell(index, result.nodes);
    })));
    if (set.some(result => result?.scores)) {
      rows.push(group("Gemini Decisions"));
      for (const [key, label] of Object.entries(decisionTags)) {
        rows.push(row(label, set.map((result, index) => cell(index, result?.scores ? readTag[key](result.scores[key]) : "No score"))));
      }
    }
    if (set.some(result => result?.estimates)) {
      rows.push(group("Browser estimates"));
      for (const [key, label, format] of ESTIMATES) {
        rows.push(row(label, set.map((result, index) => cell(index, result?.estimates ? format(result.estimates[key]) : "No estimate"))));
      }
    }
  });
  $("compare-table").replaceChildren(el("table", { class: "compare", role: "table", "data-columns": columns.length },
    el("thead", { role: "rowgroup" }, head), el("tbody", { role: "rowgroup" }, rows)));
  if (focused?.isConnected && focused !== document.activeElement) focused.focus({ preventScroll: true });
  $("compare-add").disabled = running || columns.length >= MAX_ACCENTS;
  showCompareDownloads();
}

let compareRunner;
let showCompareDownloads = () => {};
function setUpCompare() {
  showCompareDownloads = setUpDownloads("compare", () => compare.results.filter(Boolean));
  const preset = $("compare-preset");
  preset.append(...PRESETS.map(({ id, label }) => el("option", { value: id }, label)), el("option", { value: "custom", hidden: true }, "Your own set"));
  switchVoice($("compare-voice"), "gemini");
  compareRunner = setUpRunner({
    name: "compare", read: readCompare, onState: drawCompare,
    failed: (first, count, total) => total === 1 ? first : `${count} of ${plural(total, "clip")} did not finish. Each column shows the reason.`,
    onStart: plan => { clearCompare(); compare.results = plan.items.map(() => null); },
    onResult: (index, result) => { compare.results[index] = result; drawCompare(); },
  });
  preset.addEventListener("change", () => { setAccents(PRESETS.find(({ id }) => id === preset.value).accents); compareRunner.refresh(); });
  $("compare-provider").addEventListener("change", () => { clearCompare(); compareRunner.refresh(); });
  for (const id of ["compare-voice", "compare-delivery"]) $(id).addEventListener("change", clearCompare);
  $("compare-table").addEventListener("input", () => { preset.value = "custom"; compareRunner.refresh(); });
  $("compare-add").addEventListener("click", () => {
    const used = compare.columns.map(({ languageField }) => languageField.value.trim());
    compare.columns.push(column(Object.keys(library.sentences).find(language => !used.includes(language)) ?? ""));
    preset.value = "custom";
    clearCompare();
    compareRunner.refresh();
  });
  setAccents(PRESETS[0].accents);
  compareRunner.refresh();
}

/* Try it */

const tries = [];
function readTry() {
  const provider = $("try-provider").value;
  return {
    items: [{
      provider, model: providerDefaults(provider).model, voice: $("try-voice").value.trim(), language: $("try-language").value.trim(),
      direction: $("try-direction").value.trim(), text: $("try-text").value.trim(),
    }],
    score: $("try-score").checked, retries: $("try-retries").valueAsNumber, decision: library.decision,
  };
}

function resultView(result) {
  const { item, audio, scores, estimates, error } = result;
  const provider = item.provider === "gemini" ? "Gemini" : "ElevenLabs";
  const list = (title, rows) => el("div", {}, el("h4", {}, title), el("dl", { class: "figures" }, rows.map(([term, value]) => el("div", {}, el("dt", {}, term), el("dd", {}, value)))));
  return el("article", { class: "result" },
    el("h3", { lang: item.language || null }, item.text),
    el("p", { class: "note" }, [`${provider}, ${item.voice}${item.language ? `, ${languageSent(item)}` : ""}.`, item.direction].filter(Boolean).join(" ")),
    audio ? player({ source: audio.url, label: item.text, tone: "own", audio: audio.decoded }) : null,
    error ? el("p", { class: "message" }, error) : null,
    scores ? list("Gemini Decisions", Object.entries(decisionTags).map(([key, label]) => [label, readTag[key](scores[key])])) : null,
    estimates ? list("Browser estimates", ESTIMATES.map(([key, label, format]) => [label, format(estimates[key])])) : null,
    audio ? downloadAudio(result) : null);
}

function setUpTry() {
  const showDownloads = setUpDownloads("try", () => tries);
  const provider = $("try-provider");
  $("try-text").value = library.sentences["en-US"];
  $("try-language").value = "en-US";
  $("try-direction").value = deliveryText("gemini", "warm");
  switchVoice($("try-voice"), "gemini");
  const runner = setUpRunner({
    name: "try", read: readTry,
    onResult: (_, result) => {
      if (!result.audio) return;
      tries.push(result);
      $("try-empty").hidden = true;
      $("try-results").prepend(resultView(result));
      showDownloads();
    },
  });
  let last = "gemini";
  provider.addEventListener("change", () => {
    const direction = $("try-direction");
    for (const id of Object.keys(library.deliveries)) {
      if (direction.value === deliveryText(last, id)) { direction.value = deliveryText(provider.value, id); break; }
    }
    last = provider.value;
    switchVoice($("try-voice"), last);
    $("try-voice-label").textContent = last === "gemini" ? "Voice" : "Voice ID from your ElevenLabs library";
    $("try-language-label").textContent = last === "gemini" ? "Language or accent" : "Language code";
    runner.refresh();
  });
  runner.refresh();
}

/* Patterns */

const SNIPPETS = [
  ["Add the skill to your coding agent", "npx skills add aigorahub/openProsody --skill openprosody"],
  ["Replay a recorded study without a key", "pip install openprosody\nopenprosody demo"],
  ["Read the demo scores in Python", `import json
from pathlib import Path
from openprosody.eval import evaluate

manifest = json.loads(Path("runs/demo/manifest.json").read_text())
print(evaluate(manifest)["scorer_auc"])`],
  ["Read the demo clips in R", `# remotes::install_github("aigorahub/openProsody", subdir = "r")
library(openprosody)

clips <- read_openprosody_clips("runs/demo")
scores <- vapply(clips, function(clip) clip$scores$direct_audio$p_high, numeric(1))
labels <- vapply(clips, function(clip) clip$expected, character(1))
openprosody_auc(labels, scores)`],
];

function copyButton(read, label) {
  const button = el("button", { type: "button", "aria-label": `Copy ${label}` }, "Copy");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(await read());
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed. Select the text";
    }
    setTimeout(() => { button.textContent = "Copy"; }, 2500);
  });
  return button;
}

function recipeView(recipe) {
  let loaded;
  const read = () => {
    loaded ??= fetch(`patterns/${recipe.file}`).then(response => {
      if (!response.ok) throw new Error("missing recipe");
      return response.text();
    }).catch(error => { loaded = null; throw error; });
    return loaded;
  };
  const size = recipe.kind === "clips"
    ? `${plural(recipe.voices, "voice")}, ${plural(recipe.texts, "text")}, ${plural(recipe.deliveries, "delivery").replace("deliverys", "deliveries")}. ${recipe.languages.join(", ")}.`
    : `${plural(recipe.speakers, "speaker")}, ${plural(recipe.turns, "turn")}, ${recipe.recording} recording.`;
  const code = el("code");
  const details = el("details", {}, el("summary", {}, "View the recipe"), el("pre", { tabindex: "0" }, code));
  details.addEventListener("toggle", async () => {
    if (details.open && !code.textContent) code.textContent = await read().catch(() => "The recipe did not load. Close this and open it again.");
  });
  return el("article", { class: "recipe" },
    el("div", {}, el("h3", {}, recipe.question), el("p", { class: "note" }, el("code", {}, recipe.name), ` ${size}`)),
    el("div", { class: "actions" }, copyButton(read, `the ${recipe.name} recipe`), el("a", { class: "button", href: `patterns/${recipe.file}`, download: recipe.file, "aria-label": `Download the ${recipe.name} recipe` }, "Download")),
    details);
}

function setUpPatterns() {
  for (const kind of ["clips", "conversation"]) $(`recipes-${kind}`).replaceChildren(...library.recipes.filter(recipe => recipe.kind === kind).map(recipeView));
  $("snippets").replaceChildren(...SNIPPETS.map(([title, code]) => el("article", { class: "snippet" },
    el("div", { class: "snippet-head" }, el("h3", {}, title), copyButton(async () => code, title.toLowerCase())), el("pre", { tabindex: "0" }, el("code", {}, code)))));
}

/* Views */

function route() {
  const requested = location.hash.slice(1);
  if (requested === "main") return;
  const view = VIEWS.includes(requested) ? requested : "listen";
  if (playing) playing.pause();
  for (const name of VIEWS) $(`view-${name}`).hidden = name !== view;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === `#${view}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const slot = document.querySelector(`#view-${view} .key-slot`);
  if (slot && !slot.contains($("keys"))) slot.append($("keys"));
  document.title = `${document.querySelector(`nav a[href="#${view}"]`).textContent} | openProsody`;
  scrollTo(0, 0);
}

function loadFailed(targets) {
  for (const target of targets) $(target).replaceChildren(el("p", { class: "message" }, "This part did not load. Check your connection, then reload the page."));
}

setUpKeys();
addEventListener("hashchange", route);
route();

loadListen().catch(() => loadFailed(["pair-same", "scores-same", "pair-different", "scores-different"]));
getJson("patterns/index.json").then(data => {
  library = data;
  $("languages").append(...Object.keys(library.sentences).map(value => el("option", { value })));
  for (const provider of ["gemini", "elevenlabs"]) $(`${provider}-voices`).append(...library.speech[provider].voices.map(value => el("option", { value })));
  setUpCompare();
  setUpTry();
  setUpPatterns();
}).catch(() => {
  for (const name of ["compare", "try"]) $(`${name}-run`).disabled = true;
  loadFailed(["compare-table", "try-results", "recipes-clips", "recipes-conversation"]);
});
