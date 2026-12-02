// Live protocol test: the real extension scripts (form_core.js + content.js) in a real React page,
// talking to Autobid's bridge over HTTP. chrome.runtime is replaced by a tiny shim that does what
// background.js does (adds the tab title / active flag and calls the bridge).
// Usage: node run_live.js <port>   -> prints the page's React state as JSON when the resume is attached.
const path = require("path");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const port = process.argv[2];

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  page.on("console", (m) => console.error("PAGE " + m.type() + ": " + m.text()));
  page.on("pageerror", (e) => console.error("PAGEERR " + e.message));
  await page.addInitScript((port) => {
    const BASE = `http://127.0.0.1:${port}`;
    window.chrome = { runtime: { lastError: null, sendMessage(msg, cb) {
      const info = { tab_title: document.title, tab_active: "1", frame_id: "0" };
      if (msg.type === "poll") {
        const q = new URLSearchParams({ token: msg.token, url: msg.url, ...info });
        fetch(`${BASE}/command?${q}`).then((r) => r.json()).then(cb).catch(() => cb(null));
      } else if (msg.type === "post") {
        fetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...msg.body, ...info }) }).then((r) => r.json()).then(cb).catch(() => cb(null));
      }
    } } };
  }, port);
  await page.goto("file://" + path.join(__dirname, "form.html"));
  await page.waitForSelector("#first");
  for (const f of ["form_core.js", "content.js"]) {
    await page.addScriptTag({ path: path.join(__dirname, "..", "..", "chrome_extension", f) });
  }
  const end = Date.now() + 60000;
  let state = {};
  while (Date.now() < end) {
    state = JSON.parse(await page.textContent("#state"));
    if (state.resume) break;
    await new Promise((r) => setTimeout(r, 300));
  }
  await new Promise((r) => setTimeout(r, 4000));        // let the page post its last reply
  state = JSON.parse(await page.textContent("#state"));
  console.log(JSON.stringify(state));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
