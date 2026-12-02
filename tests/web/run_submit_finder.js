let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const fs = require("fs");
const path = require("path");
const core = fs.readFileSync(path.join(__dirname, "..", "..", "chrome_extension", "form_core.js"), "utf8");
const cases = {
  footer: `<header><a href="#">Apply</a></header><form><input name=a><footer><button type="submit">Submit Application →</button></footer></form>`,
  arrow: `<form><input name=a><button>Back</button><button type="button">Submit application ›</button></form>`,
  inputSubmit: `<form><input name=a><input type="submit" value="Submit Application"></form>`,
  link: `<div><input name=a><a class="btn" href="#">Submit Your Application</a></div>`,
  applyBtn: `<form><input name=a><button type="submit">Apply</button></form><a href="#">Apply with LinkedIn</a>`,
  divRole: `<div><input name=a><div role="button" tabindex=0>Send application</div></div>`,
  notThese: `<form><input name=a><button>Apply with LinkedIn</button><button>Save as draft</button></form><a href="/jobs">Apply now</a>`,
  twoSubmits: `<form><button>Submit feedback</button><input name=a><button type=submit>Submit</button></form>`,
};
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  const out = {};
  for (const [k, html] of Object.entries(cases)) {
    await p.setContent(`<!doctype html><body>${html}</body>`);
    await p.addScriptTag({ content: core });
    const r = await p.evaluate(() => { const x = window.AutobidForm.submitButton(); return x ? (x.value || x.innerText) : null; });
    out[k] = r;
  }
  console.log(JSON.stringify(out));
  await b.close();
})();
