// Jobright job hunt: a fake jobright.ai (job list loaded by fetch, job pages whose "Apply Now" opens the
// employer's page in a new tab) in a browser whose tabs behave like Chrome's. The REAL extension
// scripts run in every tab; the background worker's tab operations are done here.
// Usage: node run_jobright.js <port> <seconds>  -> prints the open tabs at the end (JSON)
const path = require("path");
const fs = require("fs");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const [port, secs] = process.argv.slice(2);
const EXT = path.join(__dirname, "..", "..", "chrome_extension");
const NOW = Date.now();
const h = (x) => NOW - x * 3600e3;
const JOBS = [
  { jobResult: { jobId: "j-old", jobTitle: "Senior Software Engineer", publishTime: h(30), isRemote: true, workModel: "Remote",
                 applyLink: "https://careers.acme-example.com/jobs/old" }, companyResult: { companyName: "Old Co" } },
  { jobResult: { jobId: "j-site", jobTitle: "Backend Engineer (Python)", publishTime: h(5), isRemote: true, workModel: "Remote",
                 applyLink: "https://careers.acme-example.com/jobs/backend" }, companyResult: { companyName: "Acme" } },
  { jobResult: { jobId: "j-onsite", jobTitle: "Frontend Developer", publishTime: h(1), isRemote: false, workModel: "Onsite" },
    companyResult: { companyName: "Office Inc" } },
  { jobResult: { jobId: "j-nurse", jobTitle: "Registered Nurse", publishTime: h(1), isRemote: true, workModel: "Remote" },
    companyResult: { companyName: "Care" } },
  { jobResult: { jobId: "j-li", jobTitle: "Data Engineer", publishTime: h(2), isRemote: true, workModel: "Remote",
                 applyLink: "https://www.linkedin.com/jobs/view/123" }, companyResult: { companyName: "LinkedOnly" } },
  { jobResult: { jobId: "j-click", jobTitle: "DevOps Engineer", publishTime: h(3), isRemote: true, workModel: "Remote" },
    companyResult: { companyName: "Clicky" } },
];
const LIST = `<!doctype html><title>Jobs for you | Jobright</title><body><h1>Recommended</h1><div id="list"></div>
<script>
fetch("/swan/recommend/list/jobs").then(r => r.json()).then(d => {
  document.getElementById("list").innerHTML = d.result.jobList.map(j =>
    '<div class="card"><a href="/jobs/info/' + j.jobResult.jobId + '"><h3>' + j.jobResult.jobTitle + '</h3></a>' +
    '<span>' + j.companyResult.companyName + '</span></div>').join("");
});
</script></body>`;
const INFO = (id) => `<!doctype html><title>${id} | Jobright</title><body><h1>Job ${id}</h1>
<button onclick="window.open('https://careers.acme-example.com/jobs/clicked-${id}', '_blank')">Apply Now</button></body>`;
const SITE = (p) => `<!doctype html><title>Careers ${p}</title><body><h1>Job ${p}</h1><p>About the role ...</p></body>`;

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } });
  const tabs = new Map();           // page -> id
  let nextId = 1, active = null;
  const idOf = (p) => tabs.get(p);
  const pageOf = (id) => Array.from(tabs.keys()).find((p) => tabs.get(p) === Number(id));
  const writeTitle = async () => {
    try { fs.writeFileSync(`/tmp/jr_title_${port}`, (await active.title()) + " - Google Chrome"); } catch (e) { /* closing */ }
  };
  await ctx.route("https://jobright.ai/swan/**", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ success: true, result: { jobList: JOBS } }) }));
  await ctx.route("https://jobright.ai/jobs/recommend", (r) => r.fulfill({ contentType: "text/html", body: LIST }));
  await ctx.route("https://jobright.ai/jobs/info/*", (r) => r.fulfill({ contentType: "text/html", body: INFO(r.request().url().split("/").pop()) }));
  await ctx.route("https://careers.acme-example.com/**", (r) => r.fulfill({ contentType: "text/html", body: SITE(r.request().url().split("/").pop()) }));
  await ctx.route("https://www.linkedin.com/**", (r) => r.fulfill({ contentType: "text/html", body: "<title>LinkedIn</title>" }));
  await ctx.exposeBinding("__abFetch", async (_s, url, init) => (await fetch(url, init || {})).json());
  await ctx.exposeBinding("__abInfo", async ({ page }) => ({
    tab_title: await page.title(), tab_active: page === active ? "1" : "0", frame_id: "0",
    tab_id: String(idOf(page) || ""), window_id: "1",
    opener_id: page.__opener ? String(page.__opener) : "" }));
  await ctx.exposeBinding("__abTab", async ({ page }, msg) => {   // the background worker's tab operations
    const id = msg.tab_id ? Number(msg.tab_id) : idOf(page);
    const target = pageOf(id);
    if (msg.op === "open") {
      const p = await ctx.newPage();
      if (msg.active !== false) { active = p; }
      p.goto(msg.url).catch(() => {});
      await new Promise((r) => setTimeout(r, 50));
      await writeTitle();
      return { tab_id: String(idOf(p)), window_id: "1" };
    }
    if (msg.op === "close") {
      setTimeout(async () => {
        tabs.delete(target);
        if (active === target) active = Array.from(tabs.keys()).pop() || null;
        await target.close().catch(() => {});
        await writeTitle();
      }, 400);
      return { closing: String(id) };
    }
    if (msg.op === "activate") { active = target; await writeTitle(); return { active: String(id) }; }
    if (msg.op === "reload") { target.reload().catch(() => {}); return { reloaded: String(id) }; }
    if (msg.op === "go") { active = target; target.goto(msg.url).catch(() => {}); return { went: String(id) }; }
    return { error: "op " + msg.op };
  });
  ctx.on("page", async (p) => {
    tabs.set(p, nextId++);
    const op = await p.opener();
    if (op) { p.__opener = idOf(op); active = p; }      // window.open: Chrome shows the new tab
    p.on("pageerror", (e) => console.error("PAGEERR " + e.message));
    p.on("load", () => writeTitle());
  });
  const init = (port) => {
    const BASE = `http://127.0.0.1:${port}`;
    window.chrome = { runtime: { lastError: null, getManifest: () => ({ version: "3.0.0" }), sendMessage(msg, cb) {
      window.__abInfo().then((info) => {
        if (msg.type === "poll") {
          window.__abFetch(`${BASE}/command?${new URLSearchParams({ token: msg.token, url: msg.url, ...info })}`).then(cb).catch(() => cb(null));
        } else if (msg.type === "tab") {
          window.__abTab(msg).then(cb).catch((e) => cb({ error: String(e) }));
        } else {
          window.__abFetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...msg.body, ...info }) }).then(cb).catch(() => cb(null));
        }
      });
    } } };
  };
  await ctx.addInitScript(init, port);
  const jr = ["jobright_world.js", "jobright.js"].map((f) => fs.readFileSync(path.join(EXT, f), "utf8")).join("\n");
  await ctx.addInitScript({ content: `if (/jobright\\.ai$/.test(location.hostname)) {\n${jr}\n}` });
  const first = await ctx.newPage();                    // the job description browser shows some page
  active = first;
  await first.goto("https://careers.acme-example.com/jobs/start");
  await writeTitle();
  const end = Date.now() + (+secs) * 1000;
  while (Date.now() < end && !fs.existsSync(`/tmp/jr_done_${port}`)) {
    for (const p of Array.from(tabs.keys())) {
      try {
        if (!p.isClosed() && !(await p.evaluate(() => !!window.AutobidForm))) {
          for (const f of ["form_core.js", "site_flow.js", "content.js"]) await p.addScriptTag({ path: path.join(EXT, f) });
        }
      } catch (e) { /* loading */ }
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  const open = [];
  for (const p of tabs.keys()) if (!p.isClosed()) open.push(p.url());
  console.log(JSON.stringify({ open: open.sort(), active: active ? active.url() : "" }));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
