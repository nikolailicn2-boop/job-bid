// Outlook-on-the-web test: the real extension scripts on a mock Outlook page served at outlook.live.com.
// Usage: node run_owa.js <port>  (keeps running ~40 s so Autobid can send "mail" commands)
const path = require("path");
const fs = require("fs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const port = process.argv[2];
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  page.on("pageerror", (e) => console.error("PAGEERR " + e.message));
  await page.route("https://outlook.live.com/**", (r) => r.fulfill({ contentType: "text/html", body: fs.readFileSync(path.join(__dirname, "owa.html"), "utf8") }));
  // like background.js: the extension's worker (here: Node) talks to the bridge, not the https page
  await page.exposeFunction("__abFetch", async (url, init) => {
    const r = await fetch(url, init || {});
    return await r.json();
  });
  await page.addInitScript((port) => {
    const BASE = `http://127.0.0.1:${port}`;
    window.chrome = { runtime: { lastError: null, sendMessage(msg, cb) {
      const info = { tab_title: document.title, tab_active: "0", frame_id: "0" };
      if (msg.type === "poll") {
        window.__abFetch(`${BASE}/command?${new URLSearchParams({ token: msg.token, url: msg.url, ...info })}`)
          .then(cb).catch(() => cb(null));
      } else {
        window.__abFetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...msg.body, ...info }) }).then(cb).catch(() => cb(null));
      }
    } } };
  }, port);
  await page.goto("https://outlook.live.com/mail/0/");
  for (const f of ["form_core.js", "mail_web.js", "content.js"])
    await page.addScriptTag({ path: path.join(__dirname, "..", "..", "chrome_extension", f) });
  await new Promise((r) => setTimeout(r, 40000));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
