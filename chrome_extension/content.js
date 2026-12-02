// Autobid Fill - waits for commands from the Autobid app and runs them in this page / frame.
(function () {
  "use strict";
  const AB = window.AutobidForm;
  const token = Math.random().toString(36).slice(2) + Date.now().toString(36);
  let lastId = null;
  let busy = false;

  function send(msg) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(msg, (r) => { void chrome.runtime.lastError; resolve(r || null); });
      } catch (e) { resolve(null); }                       // extension reloaded: stop quietly
    });
  }

  async function run(cmd) {
    if (cmd.action === "scan") {
      const fields = await AB.scanForm({ readDropdowns: cmd.readDropdowns !== false });
      const hasResumeInput = !!AB.findResumeInput();
      const hasAttachButton = !!AB.findAttachButton();
      const nb = AB.nextButton();
      // nothing here: stay silent - unless it is a page of a multi-page form (Next / Submit showing)
      if (!fields.length && !hasResumeInput && !hasAttachButton && !(window === window.top && (nb.next || nb.submit))) return null;
      const step = document.querySelector('[data-automation-id="progressBarActiveStep"], [aria-current="step"]');
      const h = Array.from(document.querySelectorAll("h1, h2")).find((x) => x.offsetParent);
      const pageKey = [step && step.textContent, h && h.textContent, location.pathname].map((x) => (x || "").trim()).join(" | ");
      const site = window.AutobidSite ? (window.AutobidSite.site ? window.AutobidSite.site() : "") : "";
      return { fields, hasResumeInput, hasAttachButton, title: document.title, errors: AB.pageErrors(),
               hasPassword: !!document.querySelector('input[type="password"]'),
               passwordCount: document.querySelectorAll('input[type="password"]').length,
               hasNext: !!nb.next, hasSubmit: !!nb.submit || !!AB.submitButton(), pageKey, site,
               submitted: AB.submitted(), busy: busyNow(), host: location.hostname, url: location.href,
               workExp: window.AutobidSite && window.AutobidSite.expInfo ? window.AutobidSite.expInfo() : null };
    }
    if (cmd.action === "fill") {
      const report = {};
      for (const [id, value] of Object.entries(cmd.answers || {})) {
        try { report[id] = await AB.fillField(id, value); } catch (e) { report[id] = "FAILED: " + e.message; }
        await new Promise((r) => setTimeout(r, cmd.delay || 150));
      }
      return { report };
    }
    if (cmd.action === "attach") {
      try { return await AB.attachResume(cmd.b64, cmd.name, cmd.mime); } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "mail") {
      if (!window.AutobidMail || !window.AutobidMail.isOutlook() || window !== window.top) return null;
      try { return await window.AutobidMail.readMail(cmd); } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "site") {      // job-site steps (Workday: top frame; iCIMS: also its content frame)
      if (!window.AutobidSite) return null;
      if (window !== window.top && !window.AutobidSite.site()) return null;
      try { return await window.AutobidSite.act(cmd); } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "submit") {
      if (cmd.peek) {
        const inputs = Array.from(document.querySelectorAll('input:not([type="hidden"]), select, textarea'))
          .filter((e) => e.offsetParent && e.getBoundingClientRect().width > 0).length;
        return { submitted: AB.submitted(), errors: AB.pageErrors(), hasSubmit: !!AB.submitButton(), inputs };
      }
      const r = await AB.submitPage();
      return r.clicked ? r : null;
    }
    if (cmd.action === "next") {
      const r = await AB.nextPage();
      return r.clicked || r.final ? r : null;
    }
    if (cmd.action === "gpt") {       // ChatGPT tab: state / put / send / answer (top frame only)
      if (window !== window.top || !window.AutobidGPT || !window.AutobidGPT.isGpt()) return null;
      const G = window.AutobidGPT;
      try {
        if (cmd.op === "put") return await G.put(cmd.text || "");
        if (cmd.op === "send") return await G.send();
        if (cmd.op === "answer") return { ...G.answer(), ...G.state() };
        return G.state();
      } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "pagetext") {  // the job page's text (instead of Ctrl+A, Ctrl+C)
      if (window !== window.top) return null;
      let t = document.body ? document.body.innerText : "";
      for (const f of document.querySelectorAll("iframe")) {          // same-site frames hold the job too
        try { const d = f.contentDocument; if (d && d.body && f.offsetHeight > 200) t += "\n" + d.body.innerText; } catch (e) { /* other site */ }
      }
      return { text: t, title: document.title, url: location.href };
    }
    if (cmd.action === "real") {      // a REAL click / key presses at an element (Chrome's debugger: the pointer stays put)
      let x = cmd.rect.x + cmd.rect.w / 2, y = cmd.rect.y + cmd.rect.h / 2, w = window;
      while (w !== w.top) {                                             // the rect is inside this frame
        let fe = null;
        try { fe = w.frameElement; } catch (e) { fe = null; }
        if (!fe) return { error: "inside a frame of another site" };
        const r = fe.getBoundingClientRect();
        x += r.left + fe.clientLeft; y += r.top + fe.clientTop; w = w.parent;
      }
      return await send({ type: "real", x, y, text: cmd.text || "", keys: cmd.keys || [], click: cmd.click !== false });
    }
    if (cmd.action === "tab") {       // open / close / switch tabs (top frame only)
      if (window !== window.top) return null;
      return await send({ type: "tab", op: cmd.op, url: cmd.url, tab_id: cmd.tab_id, active: cmd.active });
    }
    if (cmd.action === "jobs") {      // Jobright: the jobs this page lists
      if (window !== window.top || !window.AutobidJobs || !window.AutobidJobs.isJobright()) return null;
      try { return await window.AutobidJobs.collect(cmd); } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "jobright_apply") {   // Jobright job page: where does "Apply" lead?
      if (window !== window.top || !window.AutobidJobs || !window.AutobidJobs.isJobright()) return null;
      try { return await window.AutobidJobs.apply(cmd); } catch (e) { return { error: e.message }; }
    }
    if (cmd.action === "ping") return { ok: true };
    return null;
  }

  async function handle(cmd) {
    if (cmd.target && cmd.target !== token) return;
    lastId = cmd.id;
    busy = true;
    try {
      const result = await run(cmd);
      if (result) {
        await send({ type: "post", path: "/result",
                     body: { cmd_id: cmd.id, token, url: location.href, top: window === window.top, result } });
      }
    } finally { busy = false; }
  }

  // the page is still working (uploading / reading the resume)
  function busyNow() {
    const spin = Array.from(document.querySelectorAll('[class*="loading" i], [class*="spinner" i], [aria-busy="true"]'))
      .some((e) => e.offsetParent && e.getBoundingClientRect().width > 0);
    const text = (document.body ? document.body.innerText : "").slice(0, 20000);
    return spin || /\b(uploading|parsing|processing|analy[sz]ing|reading)\b[^.\n]{0,40}\b(resume|r\u00e9sum\u00e9|cv|file|document)/i.test(text) ||
           /\bplease wait\b/i.test(text);
  }

  let VERSION = "";
  try { VERSION = chrome.runtime.getManifest().version; } catch (e) { /* old Chrome */ }
  async function poll() {
    if (!busy) {
      const cmd = await send({ type: "poll", token, url: location.href, v: VERSION });
      if (cmd && cmd.id && cmd.id !== lastId) handle(cmd);
    }
    setTimeout(poll, document.visibilityState === "visible" ? 1000 : 3000);
  }
  poll();
})();
