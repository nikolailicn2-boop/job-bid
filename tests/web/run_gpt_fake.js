// The REAL gpt_page.js against a page that behaves like ChatGPT: put -> send -> wait -> latest answer.
let chromium;
try { ({ chromium } = require("playwright")); } catch (e) { ({ chromium } = require("/opt/npm-tools/node_modules/playwright")); }
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "..", "chrome_extension", "gpt_page.js"), "utf8")
  .replace("const isGpt = () =>", "const isGpt = () => true || ");
(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const mode of ["code", "text", "virt", "no-role"]) {
    const p = await b.newPage();
    await p.goto("file://" + path.join(__dirname, "gpt_fake.html") + "#" + mode);
    await p.addScriptTag({ content: src });
    const r = await p.evaluate(async () => {
      const G = window.AutobidGPT;
      const before = G.state().answers;
      const put = await G.put("PROMPT line 1\nJOB_DESCRIPTION: build agents");
      const typed = G.state().typed;
      const sent = await G.send();
      const t0 = Date.now();
      let st;
      for (;;) {                                         // what the desktop app does: poll until done
        await new Promise((r) => setTimeout(r, 300));
        st = { ...G.answer(), ...G.state() };
        if ((st.afterUser || st.freshFallback) && !st.generating && st.answerChars) break;
        if (Date.now() - t0 > 15000) break;
      }
      return { before, typed, sent: sent.sent, prompt: window.lastPrompt, answers: st.answers, text: st.text, code: st.code,
               afterUser: st.afterUser, freshFallback: st.freshFallback, lastUser: st.lastUser };
    });
    out[mode] = r;
    await p.close();
  }
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
