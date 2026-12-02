// Workday replica served at https://acme.wd1.myworkdayjobs.com (real page loads); the REAL extension
// scripts are put into every page as it loads, talking to Autobid's bridge.
// Usage: node run_wd_site.js <port> <seconds> <verify 0|1>  -> prints the final site state (JSON)
const path = require("path");
const fs = require("fs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const [port, secs, mode] = process.argv.slice(2);
const EXT = path.join(__dirname, "..", "..", "chrome_extension");
const HTML = fs.readFileSync(path.join(__dirname, "generic_site.html"), "utf8");
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  page.on("pageerror", (e) => console.error("PAGEERR " + e.message));
  await page.route("https://careers.acme-example.com/**", (r) => r.fulfill({ contentType: "text/html", body: HTML }));
  await page.exposeFunction("__abFetch", async (url, init) => (await fetch(url, init || {})).json());
  await page.exposeFunction("__abReal", async (msg) => {   // the background's real input (Chrome's debugger)
    if (msg.click) await page.mouse.click(msg.x, msg.y);
    for (const ch of String(msg.text || "")) { await page.keyboard.type(ch); await page.waitForTimeout(40); }
    for (const k of msg.keys || []) await page.keyboard.press(k);
    require("fs").appendFileSync(`/tmp/ab_real_${process.argv[2]}`, JSON.stringify(msg) + "\n");
    return { ok: true };
  });
  await page.addInitScript((port) => {
    const BASE = `http://127.0.0.1:${port}`;
    window.chrome = { runtime: { lastError: null, sendMessage(msg, cb) {
      const info = { tab_title: document.title, tab_active: "1", frame_id: "0" };
      if (msg.type === "real") { window.__abReal(msg).then(cb).catch((e) => cb({ error: String(e) })); return; }
      if (msg.type === "poll") {
        window.__abFetch(`${BASE}/command?${new URLSearchParams({ token: msg.token, url: msg.url, ...info })}`).then(cb).catch(() => cb(null));
      } else {
        window.__abFetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...msg.body, ...info }) }).then(cb).catch(() => cb(null));
      }
    } } };
  }, port);
  await page.goto("https://careers.acme-example.com/jobs/123" + (mode === "code" ? "?code=1" : ""));
  const end = Date.now() + (+secs) * 1000;
  while (Date.now() < end && !fs.existsSync(`/tmp/gs_done_${port}`)) {
    try {
      if (!(await page.evaluate(() => !!window.AutobidForm))) {
        for (const f of ["page_world.js", "form_core.js", "site_flow.js", "content.js"]) await page.addScriptTag({ path: path.join(EXT, f) });
      }
      const clickf = `/tmp/gs_click_${port}`;             // Autobid's real mouse click -> a trusted click
      if (fs.existsSync(clickf)) {
        const [x, y] = fs.readFileSync(clickf, "utf8").trim().split(" ").map(Number);
        fs.unlinkSync(clickf);
        await page.mouse.click(x, y);
      }
    } catch (e) { /* page is loading */ }
    await page.waitForTimeout(400);
  }
  await page.waitForTimeout(500);
  const st = await page.evaluate(() => ({ ...JSON.parse(sessionStorage.getItem("gs") || "{}"), url: location.pathname }));
  console.log(JSON.stringify(st));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
