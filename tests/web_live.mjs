// Sends one real request per browser adapter: Gemini speech, Gemini Decisions, and ElevenLabs speech.
// Run it by hand. Keys come from GEMINI_API_KEY and ELEVENLABS_API_KEY and are never printed.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { serve } from "./web_server.mjs";

const KEYS = { google: process.env.GEMINI_API_KEY, elevenlabs: process.env.ELEVENLABS_API_KEY };
const HOSTS = { google: "generativelanguage.googleapis.com", elevenlabs: "api.elevenlabs.io" };
const site = await serve();
const browser = await chromium.launch();
const report = [];
try {
  for (const [service, key] of Object.entries(KEYS)) {
    if (!key) { report.push({ service, result: "not run, no key in the environment" }); continue; }
    const page = await browser.newPage();
    const calls = [];
    const logs = [];
    page.on("console", message => logs.push(message.text()));
    page.on("requestfinished", async request => {
      if (request.method() !== "POST") return;
      const url = new URL(request.url());
      calls.push({ host: url.hostname, path: url.pathname, status: (await request.response()).status() });
    });
    await page.goto(`${site.origin}/#try`);
    await page.waitForFunction(() => document.querySelector(".recipe"));
    await page.fill("#try-retries", "0");
    await page.selectOption("#try-provider", service === "google" ? "gemini" : "elevenlabs");
    if (service === "google") await page.check("#try-score");
    await page.fill(`#key-${service}`, key);
    await page.locator(`#key-${service}`).blur();
    await page.click("#try-run");
    await page.waitForFunction(() => document.getElementById("try-stop").hidden, null, { timeout: 90000 });
    const outcome = await page.evaluate(() => ({
      message: document.getElementById("try-message").textContent,
      figures: [...document.querySelectorAll(".result .figures > div")].map(row => row.textContent),
    }));
    if (await page.locator(".result").count()) {
      await page.click(".result .play");
      await page.waitForFunction(() => document.querySelector(".result audio").currentTime > 0.05);
      outcome.played = true;
    }
    report.push({ service, calls, ...outcome, console: logs.map(text => text.replaceAll(key, "[key]")) });
    assert.ok(calls.length <= (service === "google" ? 2 : 1) && calls.every(call => call.host === HOSTS[service]));
    await page.close();
  }
} finally {
  await browser.close();
  await site.close();
}
let text = JSON.stringify(report, null, 2);
for (const key of Object.values(KEYS).filter(Boolean)) text = text.replaceAll(key, "[key]");
console.log(text);
process.exitCode = report.every(entry => entry.played && !entry.message) ? 0 : 1;
