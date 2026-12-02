// Runs chrome_extension/form_core.js against a real React form in headless Chromium.
// Prints one JSON line: {scan, fills, attach, state}. Used by tests/test_extension.py.
const path = require("path");
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto("file://" + path.join(__dirname, "form.html"));
  await page.waitForSelector("#first");
  await page.addScriptTag({ path: path.join(__dirname, "..", "..", "chrome_extension", "form_core.js") });
  const out = await page.evaluate(async () => {
    const AB = window.AutobidForm;
    const scan = await AB.scanForm();
    const byQ = Object.fromEntries(scan.map((f) => [f.question, f]));
    const want = {
      "First Name": "Jane", "Last Name": "Doe", "Email": "jane@example.com", "Phone": "+1 555 0100",
      "Country": "United States", "How did you hear about us?": "LinkedIn",
      "Are you legally authorized to work in the United States?": "Yes",
      "Which languages do you use professionally?": ["Python", "Go"],
      "I acknowledge the privacy policy": true, "Why do you want to work at Livefront?": "Because I build agents.",
      "Are you willing to work onsite in Austin?": "Yes", "Years of professional experience": "6+",
    };
    const fills = {};
    for (const [q, v] of Object.entries(want)) {
      const f = byQ[q];
      fills[q] = f ? await AB.fillField(f.id, v).catch((e) => "ERROR " + e.message) : "NOT FOUND";
    }
    const pdf = btoa("%PDF-1.4 test");
    const attach = await AB.attachResume(pdf, "Jane_Doe_Resume.pdf", "application/pdf");
    await new Promise((r) => setTimeout(r, 300));
    const rescan = await AB.scanForm({ readDropdowns: false });
    return { scan, fills, attach, state: JSON.parse(document.getElementById("state").textContent), rescan };
  });
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error("ERR " + e.stack); process.exit(1); });
