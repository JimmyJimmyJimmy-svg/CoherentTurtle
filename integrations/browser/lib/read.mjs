// read — open one web page in headless Chromium and print what a person would read on it, as one JSON line:
// {"ok":true,"url":final address,"title":...,"text":visible text} (or {"ok":false,"error":...}). Used by the apps
// Turtle builds (core/runtime/runtime.py: turtle.web.read) and usable by members.
//
//   organism browser read URL [--proxy http://127.0.0.1:PORT] [--shot FILE.png] [--max-chars N] [--timeout MS]
//
// --proxy: every request of the page goes through that proxy (Turtle's runtime passes its own, which connects only
// to public internet addresses); loopback is proxied too, WebRTC may not use UDP outside the proxy, and downloads
// are refused. Exit 0 read, 1 not read, 2 usage, 5 Chromium not installed.
import fs from "node:fs";
import { parseArgs, usageError, loadChromium, acquireSlot, releaseSlot, onSignalCleanup } from "./common.mjs";

export async function run(argv) {
  const { opts, rest } = parseArgs(argv, { opts: ["proxy", "shot", "max-chars", "timeout"] });
  if (rest.length !== 1) usageError("read needs one URL");
  let u;
  try { u = new URL(rest[0]); } catch { usageError("not a URL: " + rest[0]); }
  if (u.protocol !== "http:" && u.protocol !== "https:") usageError("only http:// and https:// addresses");
  const maxChars = Math.max(100, Math.min(200000, Number(opts["max-chars"] || 40000)));
  const timeout = Math.max(5000, Math.min(120000, Number(opts.timeout || 45000)));
  const chromium = await loadChromium();
  const launchOpts = { headless: true, args: ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"] };
  if (process.env.BROWSER_CHROMIUM_PATH) launchOpts.executablePath = process.env.BROWSER_CHROMIUM_PATH;
  if (process.env.BROWSER_NO_SANDBOX === "1") launchOpts.args.push("--no-sandbox");
  if (opts.proxy) launchOpts.proxy = { server: opts.proxy, bypass: "" };   // Playwright adds <-loopback>: loopback proxied too
  await acquireSlot({ quiet: true });
  let browser;
  const off = onSignalCleanup(() => browser && browser.close().catch(() => {}));
  try {
    browser = await chromium.launch(launchOpts);
    const ctx = await browser.newContext({ acceptDownloads: false, viewport: { width: 1280, height: 900 },
      serviceWorkers: "block" });
    const page = await ctx.newPage();
    let resp;
    try {
      resp = await page.goto(u.href, { waitUntil: "domcontentloaded", timeout });
      await page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
    } catch (e) {
      const m = String(e.message || e).split("\n")[0];
      console.log(JSON.stringify({ ok: false, error: /ERR_TUNNEL_CONNECTION_FAILED|ERR_PROXY|403/.test(m)
        ? "only public internet addresses can be opened" : "the page did not load: " + m.slice(0, 200) }));
      return 1;
    }
    const status = resp ? resp.status() : null;
    if (resp && resp.headers()["x-turtle-refused"]) {
      console.log(JSON.stringify({ ok: false, error: "only public internet addresses can be opened", url: page.url() }));
      return 1;
    }
    if (status && status >= 400) {
      console.log(JSON.stringify({ ok: false, error: `the page answered ${status}`, url: page.url() }));
      return 1;
    }
    const title = (await page.title().catch(() => "")) || "";
    let text = await page.evaluate(() => (document.body ? document.body.innerText : "")).catch(() => "");
    text = String(text).replace(/\n{3,}/g, "\n\n").trim();
    if (text.length > maxChars) text = text.slice(0, maxChars) + "\n[... cut]";
    if (opts.shot) {
      await page.screenshot({ path: opts.shot, fullPage: false }).catch(() => {});
      try { fs.chmodSync(opts.shot, 0o600); } catch { /* not made */ }
    }
    console.log(JSON.stringify({ ok: true, url: page.url(), title: title.slice(0, 300), text }));
    return 0;
  } finally {
    off();
    if (browser) await browser.close().catch(() => {});
    releaseSlot();
  }
}
