// Serves one ATS replica in headless Chromium with the REAL extension scripts in every frame
// (page_world.js, form_core.js, content.js) talking to Autobid's bridge, like Chrome would.
// Usage: node run_ats_live.js <site> <port> <seconds>  -> prints the page state(s) as JSON at the end.
const path = require("path");
const fs = require("fs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const [site, port, secs, title] = process.argv.slice(2);
const EXT = path.join(__dirname, "..", "..", "chrome_extension");
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  page.on("pageerror", (e) => console.error("PAGEERR " + e.message));
  await page.exposeFunction("__abFetch", async (url, init) => (await fetch(url, init || {})).json());
  await page.exposeFunction("__abReal", async (msg) => {   // the background's real input (Chrome's debugger)
    if (msg.click) await page.mouse.click(msg.x, msg.y);
    for (const ch of String(msg.text || "")) { await page.keyboard.type(ch); await page.waitForTimeout(40); }
    for (const k of msg.keys || []) await page.keyboard.press(k);
    require("fs").appendFileSync(`/tmp/ab_real_${process.argv[2]}`, JSON.stringify(msg) + "\n");
    return { ok: true };
  });
  await page.addInitScript(([port, title]) => {
    const BASE = `http://127.0.0.1:${port}`;
    const tab = () => title;                                  // Chrome gives every frame its tab's title
    window.chrome = { runtime: { lastError: null, sendMessage(msg, cb) {
      const info = { tab_title: tab(), tab_active: "1", frame_id: window === window.top ? "0" : "1" };
      if (msg.type === "real") { window.__abReal(msg).then(cb).catch((e) => cb({ error: String(e) })); return; }
      if (msg.type === "poll") {
        window.__abFetch(`${BASE}/command?${new URLSearchParams({ token: msg.token, url: msg.url, ...info })}`).then(cb).catch(() => cb(null));
      } else {
        window.__abFetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...msg.body, ...info }) }).then(cb).catch(() => cb(null));
      }
    } } };
  }, [port, title || "Apply"]);
  const url = site === "icims" ? "file://" + path.join(__dirname, "icims.html")
    : site === "thanks" ? "file://" + path.join(__dirname, "thanks.html")
    : site === "icims_flow" ? "file://" + path.join(__dirname, "icims.html") + "#flow"
    : "file://" + path.join(__dirname, "ats.html") + "#" + site;
  await page.goto(url);
  await page.waitForTimeout(800);
  // like Chrome's content scripts: every page that loads (also inside frames) gets the extension
  const inject = async () => {
    for (const fr of page.frames()) {
      try {
        if (await fr.evaluate(() => !!window.AutobidForm)) continue;
        for (const f of ["page_world.js", "form_core.js", "site_flow.js", "content.js"]) await fr.addScriptTag({ path: path.join(EXT, f) });
      } catch (e) { /* frame is loading */ }
    }
  };
  await inject();
  const end = Date.now() + (+secs) * 1000;
  while (Date.now() < end) {
    await page.waitForTimeout(300);
    await inject();
    const clickf = `/tmp/ats_click_${port}`, keysf = `/tmp/ats_keys_${port}`;
    if (fs.existsSync(clickf)) {
      const [x, y] = fs.readFileSync(clickf, "utf8").trim().split(" ").map(Number);
      fs.unlinkSync(clickf);
      await page.mouse.click(x, y);
    }
    if (fs.existsSync(keysf)) {
      const keys = fs.readFileSync(keysf, "utf8");
      fs.unlinkSync(keysf);
      await page.keyboard.type(keys, { delay: 40 });
    }
    if (fs.existsSync(`/tmp/ats_done_${port}`)) break;
  }
  const states = [];
  for (const fr of page.frames()) {
    const t = await fr.evaluate(() => (document.getElementById("state") || {}).textContent || "").catch(() => "");
    if (t) states.push(JSON.parse(t));
  }
  console.log(JSON.stringify(states[states.length - 1]));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
