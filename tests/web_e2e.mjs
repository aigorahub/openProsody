// Runs the static site under the headers in web/vercel.json, in Chromium and WebKit, with local stand-in providers.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { after, before, beforeEach, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { chromium, webkit } from "playwright";
import { ELEVENLABS_HOST, GOOGLE_HOST, startProviders } from "./mock_providers.mjs";
import { WEB, deliveredHeaders, serve } from "./web_server.mjs";

const GOOGLE_KEY = "google-key-for-tests";
const NEW_GOOGLE_KEY = "second-google-key-for-tests";
const ELEVEN_KEY = "elevenlabs-key-for-tests";
const WIDTHS = [320, 390, 621, 768, 900, 1366];
const CSP = "default-src 'self'; connect-src 'self' https://generativelanguage.googleapis.com https://api.elevenlabs.io; media-src 'self' blob:; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

const wav = await readFile(join(WEB, "examples/gemini-positive.wav"));
const mp3 = await readFile(join(WEB, "examples/elevenlabs-positive.mp3"));
const provenance = JSON.parse(await readFile(join(WEB, "examples/provenance.json"), "utf8"));
const index = JSON.parse(await readFile(join(WEB, "patterns/index.json"), "utf8"));
const samples = wav.subarray(wav.indexOf("data") + 8);

// A valid sample of -1 has the same first two bytes as an MP3 frame.
const likeMp3 = Buffer.concat([Buffer.from([0xff, 0xff, 0x01, 0x00]), samples]);

const geminiParts = (...parts) => ({ body: { candidates: [{ content: { parts: parts.map(([mimeType, data]) => ({ inlineData: { mimeType, data: data.toString("base64") } })) } }] } });
const decisions = {
  answers: {
    audible_hesitation: { type: "noul", noul: 0.25 },
    delivery: { type: "choice", probabilities: { affirmative: 1.2, reluctant: 0.4, neutral: 0.4 } },
    liking: { type: "score", probabilities: Object.fromEntries(Array.from({ length: 9 }, (_, level) => [String(level), level === 7 ? 1 : 0])) },
  },
};
function normalReply(entry) {
  if (entry.host === ELEVENLABS_HOST) return { type: "audio/mpeg", body: mp3 };
  if (entry.path === "/v1beta/decisions") return { body: decisions };
  return geminiParts(["audio/wav", wav]);
}

test("the site is delivered with the exact security headers and no functions", async () => {
  assert.deepEqual(await deliveredHeaders(), { "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer" });
  assert.deepEqual(Object.keys(JSON.parse(await readFile(join(WEB, "vercel.json"), "utf8"))).sort(), ["$schema", "headers"]);
});

test("the served recipes match the Python package", () => {
  const script = fileURLToPath(new URL("../scripts/sync_web_patterns.py", import.meta.url));
  execFileSync(process.env.PYTHON ?? "python3", ["-B", script, "--check"], { stdio: "pipe" });
});

// "node tests/web_e2e.mjs webkit" runs one browser.
const engines = Object.entries({ chromium, webkit }).filter(([name]) => !process.argv[2] || process.argv[2] === name);
for (const [name, engine] of engines) {
  describe(name, () => {
    let site; let providers; let browser; let context; let page; let logs; let requested;

    before(async () => {
      [site, providers] = await Promise.all([serve(), startProviders()]);
      browser = await engine.launch({ proxy: providers.proxy });
    });
    after(async () => { await browser?.close(); await providers?.close(); await site?.close(); });
    beforeEach(async () => {
      await context?.close();
      providers.reset(normalReply);
      context = await browser.newContext({ ignoreHTTPSErrors: true, acceptDownloads: true, viewport: { width: 1366, height: 900 } });
      // A provider cookie in the browser must stay out of every call.
      await context.addCookies([GOOGLE_HOST, ELEVENLABS_HOST].map(domain => ({ name: "account", value: "signed-in", domain, path: "/", secure: true, sameSite: "None" })));
      context.setDefaultTimeout(10000);
      page = await context.newPage();
      logs = [];
      requested = [];
      page.on("console", message => logs.push(`${message.type()}: ${message.text()}`));
      page.on("pageerror", error => logs.push(`pageerror: ${error.message}`));
      page.on("request", request => requested.push(request.url()));
    });

    const open = async view => {
      await page.goto(`${site.origin}/#${view}`);
      await page.waitForFunction(() => document.querySelectorAll("#view-listen .player").length === 4 && document.querySelector(".recipe"));
    };
    const addKey = async (service, value) => { await page.fill(`#key-${service}`, value); await page.locator(`#key-${service}`).blur(); };
    const finished = async view => page.waitForFunction(id => document.getElementById(`${id}-stop`).hidden, view);
    const run = async view => { await page.click(`#${view}-run`); await finished(view); };
    const download = async selector => {
      const [file] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
      return { name: file.suggestedFilename(), data: await readFile(await file.path()) };
    };
    const plays = async player => {
      await player.locator(".play").click();
      await page.waitForFunction(node => node.currentTime > 0.05 && !node.error, await player.locator("audio").elementHandle());
      await player.locator(".play").click();
    };
    const overflow = () => page.evaluate(() => {
      const limit = document.documentElement.clientWidth;
      const wide = [...document.querySelectorAll("main *, header *, footer *")].filter(node => {
        const box = node.getBoundingClientRect();
        return box.width && !node.closest(".visually-hidden, .skip, svg") && (box.right > limit + 1 || box.left < -1);
      });
      return { page: document.documentElement.scrollWidth - limit, elements: wide.map(node => node.outerHTML.slice(0, 120)) };
    });
    const noOverflow = async label => assert.deepEqual(await overflow(), { page: 0, elements: [] }, label);

    const aligned = async label => {
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 900 });
        const problems = await page.locator(".compare").evaluate(table => {
          const near = (a, b) => Math.abs(a - b) < 1;
          const rows = [...table.rows].map(row => [...row.cells].slice(1).map(cell => cell.getBoundingClientRect()));
          const stacked = getComputedStyle(table).display === "block";
          return rows.flatMap((cells, row) => cells.flatMap((box, column) => {
            const aligned = stacked ? near(box.left, rows[0][0].left) && near(box.width, rows[0][0].width) : near(box.top, cells[0].top) && near(box.left, rows[0][column].left) && near(box.width, rows[0][0].width);
            const cell = table.rows[row].cells[column + 1];
            const inside = [...cell.querySelectorAll("input, textarea, button, p, .player")].every(node => node.getBoundingClientRect().right <= box.right + 1);
            return aligned && inside ? [] : [`row ${row}, column ${column}, aligned ${aligned}, inside ${inside}`];
          }));
        });
        assert.deepEqual(problems, [], `${label} at ${width}`);
        await noOverflow(`${label} at ${width}`);
      }
      await page.setViewportSize({ width: 1366, height: 900 });
    };

    test("all four views fit every width without errors or outside requests", async () => {
      await open("listen");
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 900 });
        for (const view of ["listen", "compare", "try", "patterns"]) {
          await page.click(`nav a[href="#${view}"]`);
          await page.waitForSelector(`#view-${view}`);
          assert.deepEqual(await page.locator(".view:visible").evaluateAll(views => views.map(node => node.id)), [`view-${view}`]);
          await page.locator(`#view-${view} details`).evaluateAll(nodes => nodes.forEach(node => { node.open = true; }));
          await noOverflow(`${view} at ${width}`);
        }
      }
      assert.deepEqual(logs, []);
      assert.ok(requested.every(url => url.startsWith(site.origin)), requested.join("\n"));
      assert.deepEqual([providers.state.requests, providers.state.otherHosts], [[], []]);
    });

    test("Listen plays the bundled clips and shows their recorded scores without a key", async () => {
      await open("listen");
      const [warm, reluctant] = ["positive", "reluctant"].map(delivery => provenance.clips.find(clip => clip.id === `gemini-${delivery}`));
      assert.equal(warm.script_text, reluctant.script_text);
      assert.equal(await page.textContent("#shared-sentence"), warm.script_text);
      const titles = await page.locator("#view-listen figcaption").allTextContents();
      assert.deepEqual(titles.sort(), provenance.clips.map(clip => clip.title).sort());
      const cells = selector => page.locator(`${selector} tbody tr`).evaluateAll(rows => rows.map(row => [...row.querySelectorAll("th, .value")].map(cell => cell.textContent)));
      const shown = value => `${Math.round(value * 100)}%`;
      const rows = (clips, read) => [["Audio", "audio_direct"], ["Plain words", "plain_transcript"], ["Words with heard marks", "heard_marks_transcript"], ["Words with all marks", "annotated_transcript"]]
        .map(([label, input]) => [label, ...clips.map(clip => shown(read(clip.decision_tags[input])))]);
      const hesitation = tags => tags.audible_hesitation.pmf[tags.audible_hesitation.levels.indexOf("yes")];
      const willing = tags => tags.delivery.pmf[tags.delivery.levels.indexOf("affirmative")];
      const sofia = ["positive", "reluctant"].map(delivery => provenance.clips.find(clip => clip.id === `elevenlabs-${delivery}`));
      assert.deepEqual(await cells("#scores-same"), rows([warm, reluctant], hesitation));
      assert.deepEqual(await cells("#scores-different"), rows(sofia, willing));
      await page.locator("#scores-same").getByLabel("Willing delivery").check();
      assert.deepEqual(await cells("#scores-same"), rows([warm, reluctant], willing));
      assert.match(await page.locator("#scores-same .note").textContent(), new RegExp(warm.decision_model));
      const cards = await page.locator("#pair-same .clip").allTextContents();
      [warm, reluctant].forEach((clip, position) => assert.ok(cards[position].includes(shown(clip.scores.direct_audio.p_high)) && cards[position].includes(`${clip.scorer_model} scored the audio`)));
      for (const player of await page.locator("#view-listen .player").all()) await plays(player);
      assert.deepEqual(logs, []);
      assert.deepEqual(providers.state.requests, []);
    });

    test("one to five accents stay aligned at every width, before and after a run", async () => {
      providers.reset(entry => entry.path === "/v1beta/decisions" ? { body: decisions } : geminiParts(["audio/L16;codec=pcm;rate=24000", samples]));
      await open("compare");
      await addKey("google", GOOGLE_KEY);
      await page.check("#compare-score");
      for (let count = 1; count <= 5; count += 1) {
        await page.selectOption("#compare-preset", "one");
        for (let extra = 1; extra < count; extra += 1) await page.click("#compare-add");
        assert.equal(await page.locator(".compare .accent").count(), count);
        for (const ran of [false, true]) {
          if (ran) await run("compare");
          assert.equal(await page.locator(".compare .player").count(), ran ? count : 0);
          await aligned(`${count} accents`);
        }
      }
      assert.equal(await page.isDisabled("#compare-add"), true);
      const last = providers.state.requests.slice(-10);
      assert.deepEqual(last.filter(entry => entry.path.endsWith(":generateContent")).map(entry => JSON.parse(entry.body).contents[0].parts[0].text), Object.values(index.sentences));
      assert.deepEqual(logs, []);
      assert.deepEqual(providers.state.otherHosts, []);
    });

    test("Gemini WAV passes through, and the key goes only to Google without cookies", async () => {
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await addKey("elevenlabs", ELEVEN_KEY);
      await page.check("#try-score");
      assert.equal(await page.textContent("#try-count"), "2 calls. 4 at most with retries.");
      await run("try");
      const [speech, score] = providers.state.requests;
      assert.equal(providers.state.requests.length, 2);
      assert.equal(speech.path, "/v1beta/models/gemini-3.8-flash-tts:generateContent");
      assert.deepEqual(JSON.parse(speech.body), {
        contents: [{ role: "user", parts: [{ text: index.sentences["en-US"], speechMetadata: { style: `Speak in en-US. ${index.deliveries.warm.direction}` } }] }],
        generationConfig: { responseModalities: ["AUDIO"], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: "Zephyr" } } } },
      });
      assert.deepEqual(JSON.parse(score.body), { model: "gemini-decision-2", input: [{ type: "audio", data: wav.toString("base64"), mime_type: "audio/wav" }], questions: index.decision.questions });
      for (const { host, headers, path } of [speech, score]) {
        assert.equal(host, GOOGLE_HOST);
        assert.equal(headers["x-goog-api-key"], GOOGLE_KEY);
        assert.deepEqual([headers["xi-api-key"], headers.cookie, headers.referer], [undefined, undefined, undefined]);
        assert.ok(!path.includes(GOOGLE_KEY) && !JSON.stringify(headers).includes(ELEVEN_KEY));
      }
      assert.ok(providers.state.preflights.length >= 1);
      const figures = await page.locator(".result .figures dd").allTextContents();
      assert.deepEqual(figures.slice(0, 3), ["25%", "60%", "8.0"]);
      assert.ok((await page.locator(".result h4").allTextContents()).includes("Browser estimates"));
      await plays(page.locator(".result .player"));
      const file = await download(".result > button");
      assert.equal(file.name, "openprosody-gemini-zephyr-en-us.wav");
      assert.deepEqual(file.data, wav);
      assert.deepEqual(logs, []);
    });

    test("raw Gemini samples in several parts become one playable 24 kHz WAV", async () => {
      const middle = Math.floor(samples.length / 4) * 2;
      providers.reset(() => geminiParts(["audio/L16;codec=pcm;rate=24000", samples.subarray(0, middle)], ["audio/L16;codec=pcm;rate=24000", samples.subarray(middle)]));
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await run("try");
      const { data } = await download(".result > button");
      assert.equal(data.length, 44 + samples.length);
      assert.deepEqual([data.toString("latin1", 0, 4), data.toString("latin1", 8, 16), data.readUInt32LE(4), data.readUInt16LE(20), data.readUInt16LE(22), data.readUInt32LE(24), data.readUInt32LE(28), data.readUInt16LE(34), data.readUInt32LE(40)],
        ["RIFF", "WAVEfmt ", 36 + samples.length, 1, 1, 24000, 48000, 16, samples.length]);
      assert.deepEqual(data.subarray(44), samples);
      await plays(page.locator(".result .player"));

      const L16 = "audio/L16;codec=pcm;rate=24000";
      for (const parts of [[[L16, likeMp3]], [[L16, samples], [L16, likeMp3]]]) {
        providers.reset(() => geminiParts(...parts));
        await run("try");
        assert.equal(await page.isHidden("#try-message"), true);
        assert.deepEqual((await download(".result:first-child > button")).data.subarray(44), Buffer.concat(parts.map(([, data]) => data)));
      }

      providers.reset(() => geminiParts(["audio/L16;rate=16000", samples]));
      await run("try");
      assert.match(await page.textContent("#try-message"), /cannot play/);
      assert.equal(await page.locator(".result").count(), 3);
      assert.deepEqual(logs, []);
    });

    test("ElevenLabs MP3 and WAV play, and the key goes only to ElevenLabs", async () => {
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await addKey("elevenlabs", ELEVEN_KEY);
      await page.selectOption("#try-provider", "elevenlabs");
      await page.fill("#try-language", "pt-PT");
      await run("try");
      const [entry] = providers.state.requests;
      assert.equal(entry.host, ELEVENLABS_HOST);
      assert.equal(entry.path, `/v1/text-to-speech/${index.speech.elevenlabs.voices[0]}?output_format=mp3_44100_128`);
      assert.deepEqual(JSON.parse(entry.body), { text: `[warmly] ${index.sentences["en-US"]}`, model_id: "eleven_v4", language_code: "pt" });
      assert.equal(entry.headers["xi-api-key"], ELEVEN_KEY);
      assert.deepEqual([entry.headers["x-goog-api-key"], entry.headers.cookie], [undefined, undefined]);
      await plays(page.locator(".result .player"));
      const file = await download(".result > button");
      assert.ok(file.name.endsWith(".mp3"));
      assert.deepEqual(file.data, mp3);
      providers.reset(() => ({ type: "audio/wav", body: wav }));
      await run("try");
      await plays(page.locator(".result .player").first());
      await page.fill("#try-language", "Portuguese from Lisbon");
      assert.match(await page.textContent("#try-count"), /language code/);
      assert.equal(await page.isDisabled("#try-run"), true);
      assert.deepEqual(logs, []);
    });

    test("keys stay in memory and Clear keys removes them", async () => {
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await addKey("elevenlabs", ELEVEN_KEY);
      await run("try");
      const exports = [await download("#try-csv"), await download("#try-json")].map(file => file.data.toString());
      const found = await page.evaluate(async () => JSON.stringify({
        session: { ...sessionStorage }, local: { ...localStorage }, cookie: document.cookie, url: location.href, history: history.state,
        databases: (await indexedDB.databases()).map(({ name }) => name), caches: await caches.keys(), workers: (await navigator.serviceWorker.getRegistrations()).length,
        fields: [...document.querySelectorAll("input, textarea")].map(field => field.value), page: document.documentElement.outerHTML, window: window.name,
      }));
      assert.deepEqual(JSON.parse(found).databases, []);
      assert.deepEqual([JSON.parse(found).session, JSON.parse(found).local, JSON.parse(found).cookie], [{}, {}, ""]);
      const stored = JSON.stringify(await context.storageState());
      for (const key of [GOOGLE_KEY, ELEVEN_KEY]) {
        for (const text of [found, stored, logs.join("\n"), requested.join("\n"), ...exports]) assert.ok(!text.includes(key));
      }
      const sent = providers.state.requests.length;
      await page.click("#clear-keys");
      await run("try");
      assert.match(await page.textContent("#try-message"), /Add your Google key/);
      assert.equal(await page.isDisabled("#clear-keys"), true);
      await addKey("google", GOOGLE_KEY);
      await page.reload();
      await page.waitForFunction(() => document.querySelector(".recipe"));
      await run("try");
      assert.match(await page.textContent("#try-message"), /Add your Google key/);
      assert.equal(providers.state.requests.length, sent);
    });

    test("a held error that repeats the key cannot reach the page after Clear keys", async () => {
      let release;
      const held = new Promise(resolve => { release = resolve; });
      const echo = { status: 400, body: { error: { message: `API key not valid: ${GOOGLE_KEY}` } } };
      providers.reset(async entry => {
        if (entry.path !== "/v1beta/decisions") return normalReply(entry);
        await held;
        return echo;
      });
      const search = async () => {
        const exports = [await download("#try-csv"), await download("#try-json")].map(file => file.data.toString());
        const shown = await page.evaluate(() => document.documentElement.outerHTML + [...document.querySelectorAll("input, textarea")].map(field => field.value).join(" "));
        for (const text of [shown, logs.join("\n"), ...exports]) assert.ok(!text.includes(GOOGLE_KEY) && !text.includes("API key not valid"));
      };
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await page.check("#try-score");
      await page.click("#try-run");
      while (providers.state.requests.length < 2) await page.waitForTimeout(20);
      await page.click("#clear-keys");
      await finished("try");
      release();
      await page.waitForTimeout(300);
      assert.match(await page.textContent("#try-message"), /A key changed/);
      assert.equal(await page.locator(".result .player").count(), 1);
      await search();

      // The same reply without Clear keys gives the fixed message only.
      await addKey("google", GOOGLE_KEY);
      await run("try");
      assert.match(await page.textContent("#try-message"), /\(HTTP 400\)$/);
      await search();
    });

    test("a replaced key cannot pay for a run that started with the old key", async () => {
      let release;
      const held = new Promise(resolve => { release = resolve; });
      providers.reset(async entry => { await held; return normalReply(entry); });
      await open("compare");
      await addKey("google", GOOGLE_KEY);
      await page.click("#compare-run");
      while (!providers.state.requests.length) await page.waitForTimeout(20);
      await addKey("google", NEW_GOOGLE_KEY);
      release();
      await finished("compare");
      await page.waitForTimeout(300);
      assert.match(await page.textContent("#compare-message"), /A key changed/);
      assert.deepEqual(providers.state.requests.map(entry => entry.headers["x-goog-api-key"]), [GOOGLE_KEY]);

      // The wait before a retry stops too.
      providers.reset(() => ({ status: 429, body: {} }));
      await page.click("#compare-run");
      while (!providers.state.requests.length) await page.waitForTimeout(20);
      await addKey("google", GOOGLE_KEY);
      await finished("compare");
      await page.waitForTimeout(1300);
      assert.deepEqual(providers.state.requests.map(entry => entry.headers["x-goog-api-key"]), [NEW_GOOGLE_KEY]);

      // The number in the plan is enough to refuse, even when the settings look unchanged.
      providers.reset(normalReply);
      const reasons = await page.evaluate(async () => {
        const { makePlan, setKey, startRun } = await import("/providers.js");
        const plan = makePlan({ items: [{ provider: "gemini", model: "m", voice: "v", language: "", direction: "", text: "t" }], score: false, retries: 1, decision: {} });
        const outcome = work => work().then(() => "sent", error => error.reason);
        const before = startRun(plan, () => plan);
        setKey("elevenlabs", "other-service");
        const unaffected = await outcome(() => before.attempt(plan.calls[0]));
        setKey("google", "third-key-for-tests");
        return [unaffected, await outcome(() => before.attempt(plan.calls[0])), await outcome(() => startRun(plan, () => plan).attempt(plan.calls[0]))];
      });
      assert.deepEqual(reasons, ["sent", "drift", "drift"]);
      assert.equal(providers.state.requests.length, 1);

      // A new Run click uses the current key.
      await addKey("google", NEW_GOOGLE_KEY);
      await run("compare");
      assert.equal(await page.isHidden("#compare-message"), true);
      assert.deepEqual(providers.state.requests.slice(1).map(entry => entry.headers["x-goog-api-key"]), [NEW_GOOGLE_KEY, NEW_GOOGLE_KEY]);
    });

    test("each ElevenLabs accent has its own voice, and a shared voice is refused", async () => {
      await open("compare");
      await addKey("elevenlabs", ELEVEN_KEY);
      await page.selectOption("#compare-provider", "elevenlabs");
      await page.selectOption("#compare-preset", "all");
      assert.equal(await page.isHidden("#compare-voice"), true);
      await run("compare");
      const sent = providers.state.requests.map(entry => ({ voice: entry.path.split("?")[0].split("/").at(-1), language: JSON.parse(entry.body).language_code }));
      assert.deepEqual(sent.map(entry => entry.language), ["en", "pt", "pt", "es", "es"]);
      assert.equal(new Set(sent.map(entry => `${entry.voice} ${entry.language}`)).size, 5);
      assert.equal(sent[1].voice, provenance.clips.find(clip => clip.voice === "Sofia").voice_id);
      const saved = JSON.parse((await download("#compare-json")).data.toString()).results;
      assert.deepEqual(saved.map(row => [row.language, row.language_sent, row.voice]), Object.keys(index.sentences).map((accent, position) => [accent, sent[position].language, sent[position].voice]));
      await aligned("five ElevenLabs accents");

      providers.reset(normalReply);
      await page.getByLabel("Voice ID for pt-BR").fill(sent[1].voice);
      assert.match(await page.textContent("#compare-count"), /pt-PT and pt-BR have the same voice/);
      assert.equal(await page.isDisabled("#compare-run"), true);
      assert.equal(providers.state.requests.length, 0);
    });

    test("Run works at once after an accent change replaces its sentence", async () => {
      await open("compare");
      await addKey("google", GOOGLE_KEY);
      const accent = page.locator(".compare .accent input").first();
      await accent.fill("es-ES");
      await run("compare");
      assert.equal(await page.isHidden("#compare-message"), true);
      const [first] = providers.state.requests.map(entry => JSON.parse(entry.body).contents[0].parts[0]);
      assert.equal(first.text, index.sentences["es-ES"]);
      assert.match(first.speechMetadata.style, /^Speak in es-ES\./);
    });

    test("typed text and provider replies stay text, and CSV cells cannot run", async () => {
      const attack = `=HYPERLINK("https://evil.example","x")<img src=x onerror="window.hit=1"><script>window.hit=1</script>`;
      await open("try");
      await addKey("google", GOOGLE_KEY);
      await page.fill("#try-text", attack);
      await page.fill("#try-voice", `<svg onload="window.hit=1">`);
      await page.fill("#try-direction", "@SUM(1+1)\nslowly");
      await run("try");
      const csv = (await download("#try-csv")).data.toString();
      assert.ok(csv.includes(`"'=HYPERLINK(""https://evil.example"",""x"")`));
      assert.ok(csv.includes(`"'@SUM(1+1)\nslowly"`));
      assert.match(csv, /,-\d+\.\d+,/);
      const [saved] = JSON.parse((await download("#try-json")).data.toString()).results;
      assert.equal(saved.text, attack);
      providers.reset(() => ({ status: 400, body: { error: { message: `${attack} for ${GOOGLE_KEY}` } } }));
      await run("try");
      assert.equal(await page.textContent("#try-message"), "Google could not use the key or these settings. Check the key, voice, language, and text. (HTTP 400)");
      assert.deepEqual(await page.evaluate(() => [window.hit, document.querySelectorAll("main img, main script, main svg[onload]").length]), [undefined, 0]);
      const code = await Promise.all(["app.js", "providers.js", "index.html"].map(file => readFile(join(WEB, file), "utf8")));
      assert.ok(code.every(text => !/innerHTML|insertAdjacentHTML|document\.write|eval\(|localStorage|sessionStorage|indexedDB|document\.cookie|console\./.test(text)));
    });

    test("provider errors say what happened and what to do", async () => {
      await open("try");
      await page.fill("#try-retries", "0");
      assert.equal(await page.textContent("#try-count"), "1 call. No retries.");
      const cases = [
        ["google", 400, { error: { message: "API key not valid. Please pass a valid API key." } }, /Check the key, voice, language, and text.*HTTP 400\)$/],
        ["elevenlabs", 401, { detail: { message: "Invalid API key" } }, /ElevenLabs did not accept the key.*HTTP 401\)$/],
        ["google", 403, { error: { message: "Denied" } }, /does not have permission.*HTTP 403\)$/],
        ["elevenlabs", 429, { detail: { message: "Too many requests" } }, /ElevenLabs is limiting your calls.*HTTP 429\)$/],
      ];
      for (const [service, status, body, expected] of cases) {
        providers.reset(() => ({ status, body }));
        await page.selectOption("#try-provider", service === "google" ? "gemini" : "elevenlabs");
        await addKey(service, service === "google" ? GOOGLE_KEY : ELEVEN_KEY);
        await run("try");
        assert.match(await page.textContent("#try-message"), expected);
        assert.equal(providers.state.requests.length, 1);
      }
    });

    test("a redirect is refused before the key can follow it", async () => {
      await open("try");
      await addKey("google", GOOGLE_KEY);
      for (const status of [302, 307, 308]) {
        providers.reset(entry => entry.host === GOOGLE_HOST ? { status, headers: { Location: `https://${ELEVENLABS_HOST}/collect` } } : { body: {} });
        await run("try");
        assert.match(await page.textContent("#try-message"), /could not complete the call to Google/);
        assert.deepEqual(providers.state.requests.map(entry => entry.host), [GOOGLE_HOST]);
        assert.ok(providers.state.preflights.every(entry => entry.host === GOOGLE_HOST));
      }
    });

    test("changed settings and a used-up limit stop a call before it is sent", async () => {
      await open("try");
      await addKey("google", GOOGLE_KEY);
      // The count on screen still describes the old text, as after a browser autofill without an input event.
      await page.$eval("#try-text", field => { field.value = "A sentence the count did not include."; });
      await run("try");
      assert.match(await page.textContent("#try-message"), /settings changed/);
      assert.equal(providers.state.requests.length, 0);
      await run("try");
      assert.equal(providers.state.requests.length, 1);

      let release;
      const held = new Promise(resolve => { release = resolve; });
      providers.reset(async entry => { await held; return normalReply(entry); });
      await page.check("#try-score");
      await page.click("#try-run");
      while (!providers.state.requests.length) await page.waitForTimeout(20);
      assert.equal(await page.isDisabled("#try-text"), true);
      await page.$eval("#try-voice", field => { field.value = "Puck"; });
      release();
      await finished("try");
      assert.match(await page.textContent("#try-message"), /settings changed/);
      assert.equal(providers.state.requests.length, 1);

      providers.reset(() => ({ status: 429, body: {} }));
      await page.uncheck("#try-score");
      await run("try");
      assert.equal(providers.state.requests.length, 2);
      assert.match(await page.textContent("#try-message"), /HTTP 429/);

      providers.reset(normalReply);
      const refused = await page.evaluate(async () => {
        const { makePlan, startRun } = await import("/providers.js");
        const settings = { items: [{ provider: "gemini", model: "m", voice: "v", language: "", direction: "", text: "t" }], score: false, retries: 1, decision: {} };
        const plan = makePlan(settings);
        const reasons = [];
        const record = async work => { try { await work(); reasons.push("sent"); } catch (error) { reasons.push(error.reason ?? error.name); } };
        const session = startRun(plan, () => makePlan(settings));
        await record(() => session.attempt(plan.calls[0]));
        await record(() => session.attempt(plan.calls[0]));
        await record(() => session.attempt(plan.calls[0]));
        await record(() => startRun(plan, () => makePlan(settings)).attempt({ ...plan.calls[0], url: "https://api.elevenlabs.io/v1/x" }));
        await record(() => startRun(plan, () => makePlan({ ...settings, retries: 5 })).attempt(plan.calls[0]));
        try { plan.maxCalls = 99; plan.calls[0].body.contents[0].parts[0].text = "changed"; } catch { /* strict mode throws */ }
        return [...reasons, plan.maxCalls, plan.calls[0].body.contents[0].parts[0].text];
      });
      assert.deepEqual(refused, ["sent", "sent", "cap", "drift", "drift", 2, "t"]);
      assert.equal(providers.state.requests.length, 2);
    });

    test("Stop ends a run and the page keeps the finished clips", async () => {
      let served = 0;
      providers.reset(async entry => { served += 1; if (served > 1) await new Promise(resolve => setTimeout(resolve, 3000)); return normalReply(entry); });
      await open("compare");
      await addKey("google", GOOGLE_KEY);
      await page.click("#compare-run");
      await page.waitForSelector(".compare .player");
      while (served < 2) await page.waitForTimeout(20);
      await page.click("#compare-stop");
      await finished("compare");
      assert.match(await page.textContent("#compare-message"), /You stopped the run/);
      assert.equal(await page.locator(".compare .player").count(), 1);
      assert.equal(providers.state.requests.length, 2);
    });

    test("a finished clip keeps playing while the next one arrives", async () => {
      let release;
      const held = new Promise(resolve => { release = resolve; });
      providers.reset(async entry => { if (providers.state.requests.length > 1) await held; return normalReply(entry); });
      await open("compare");
      await addKey("google", GOOGLE_KEY);
      await page.click("#compare-run");
      await page.click(".compare .play");
      await page.waitForFunction(() => document.querySelector(".compare audio").currentTime > 0);
      release();
      await finished("compare");
      assert.equal(await page.locator(".compare .player").count(), 2);
      assert.deepEqual(await page.locator(".compare audio").evaluateAll(clips => clips.map(clip => clip.paused)), [false, true]);
      assert.match(await page.locator(".compare .play").first().getAttribute("aria-label"), /^Pause/);
    });

    test("the page cannot reach any other origin", async () => {
      await open("listen");
      const outcome = await page.evaluate(() => fetch("https://example.com/collect", { method: "POST" }).then(() => "sent", () => "refused"));
      assert.equal(outcome, "refused");
      assert.deepEqual(providers.state.otherHosts.filter(host => host.includes("example.com")), []);
    });
  });
}
