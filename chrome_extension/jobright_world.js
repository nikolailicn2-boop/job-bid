// Autobid Fill - Jobright only, page world: copies the job lists the page downloads (fetch / XHR JSON)
// to the Autobid content script, which turns them into job links for the job hunt.
(function () {
  "use strict";
  if (window.__autobidJobTap) return;
  window.__autobidJobTap = true;
  const kept = [];                                   // the last JSON bodies (re-sent when asked)
  function share(text, url) {
    if (!text || text.length > 6e6 || !/^\s*[\[{]/.test(text)) return;
    if (!/job/i.test(text.slice(0, 200000))) return;
    kept.push({ text, url });
    if (kept.length > 40) kept.shift();
    window.postMessage({ __autobidJobs: { text, url } }, location.origin);
  }
  const of = window.fetch;
  if (of) {
    window.fetch = function (...a) {
      const p = of.apply(this, a);
      p.then((r) => {
        try {
          const ct = (r.headers && r.headers.get("content-type")) || "";
          if (/json/i.test(ct)) r.clone().text().then((t) => share(t, r.url)).catch(() => {});
        } catch (e) { /* never disturb the page */ }
      }).catch(() => {});
      return p;
    };
  }
  const XO = XMLHttpRequest.prototype.open, XS = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u, ...rest) { this.__abUrl = u; return XO.call(this, m, u, ...rest); };
  XMLHttpRequest.prototype.send = function (...a) {
    this.addEventListener("load", () => {
      try {
        if (!this.responseType || this.responseType === "text") share(this.responseText, String(this.__abUrl || ""));
        else if (this.responseType === "json" && this.response) share(JSON.stringify(this.response), String(this.__abUrl || ""));
      } catch (e) { /* ignore */ }
    });
    return XS.apply(this, a);
  };
  window.addEventListener("message", (e) => {
    if (e.source === window && e.data && e.data.__autobidJobsAgain) {
      for (const k of kept) window.postMessage({ __autobidJobs: k }, location.origin);
    }
  });
})();
