// Runs the extension's form engine (form_core.js + page_world.js) on the ATS replicas in headless
// Chromium: scan -> fill (answers chosen by question text) -> next page -> ... Prints one JSON line.
// Usage: node run_ats.js greenhouse|ashby|workday|icims
const path = require("path");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const site = process.argv[2];
const EXT = path.join(__dirname, "..", "..", "chrome_extension");

const ANSWERS = [   // [question regex, value]
  [/^first name/i, "Jane"], [/^last name/i, "Doe"], [/^name$/i, "Jane Doe"], [/^email/i, "jane@example.com"],
  [/^phone( number)?$/i, "+1 555 0100"], [/^country$/i, "United States"], [/location/i, "Austin, TX"],
  [/linkedin/i, "https://linkedin.com/in/janedoe"], [/authorized/i, "Yes"], [/sponsorship/i, "No"],
  [/hear about/i, "LinkedIn"], [/languages/i, ["Python", "Go"]], [/^gender/i, "Decline To Self Identify"],
  [/security code/i, "Hk7pQ2xa"], [/relocat/i, "Yes"], [/years of python/i, "6+"], [/pronouns/i, "She/her"],
  [/privacy|certify/i, true], [/previously worked/i, "No"], [/^state$/i, "Texas"], [/device type/i, "Mobile"],
  [/^city$/i, "Austin"], [/18 years/i, "Yes"], [/salary/i, "150000"],
];

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  page.on("pageerror", (e) => console.error("PAGEERR " + e.message));
  const url = site === "icims" ? "file://" + path.join(__dirname, "icims.html") : "file://" + path.join(__dirname, "ats.html") + "#" + site;
  await page.goto(url);
  await page.waitForTimeout(800);
  const frameOf = () => site === "icims" ? page.frames().find((f) => /icims_frame/.test(f.url())) : page.mainFrame();
  const inject = async (fr) => {
    if (await fr.evaluate(() => !!window.AutobidForm)) return;
    for (const f of ["page_world.js", "form_core.js"]) await fr.addScriptTag({ path: path.join(EXT, f) });
  };
  const pages = [];
  for (let p = 0; p < 4; p++) {
    const fr = frameOf();
    await inject(fr);
    const res = await fr.evaluate(async (ANS) => {
      const ANSWERS = ANS.map(([r, v]) => [new RegExp(r.source, r.flags), v]);
      const AB = window.AutobidForm;
      const scan = await AB.scanForm();
      const fills = {};
      for (const f of scan) {
        const hit = ANSWERS.find(([r]) => r.test(f.question));
        if (!hit) continue;
        fills[f.question] = await AB.fillField(f.id, hit[1]).catch((e) => "ERROR " + e.message);
        await new Promise((r) => setTimeout(r, 120));
      }
      let attach = null;
      if (AB.findResumeInput()) attach = await AB.attachResume(btoa("%PDF-1.4 test"), "Jane_Doe_Resume.pdf", "application/pdf");
      await new Promise((r) => setTimeout(r, 400));
      const rescan = await AB.scanForm({ readDropdowns: false });
      const nxt = await AB.nextPage();
      return { scan, fills, attach, rescan, next: nxt };
    }, ANSWERS.map(([r, v]) => [{ source: r.source, flags: r.flags }, v]));
    await page.waitForTimeout(1200);
    const fr2 = frameOf();
    res.state = JSON.parse(await fr2.textContent("#state"));
    res.errors = await fr2.evaluate(() => Array.from(document.querySelectorAll('[role=alert],.iCIMS_Error')).filter((e) => e.offsetParent).map((e) => e.textContent));
    pages.push(res);
    if (!res.next.clicked) break;
  }
  console.log(JSON.stringify(pages));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
