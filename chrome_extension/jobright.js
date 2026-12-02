// Autobid Fill - Jobright (jobright.ai): reads the jobs a page lists (newest first) and where
// "Apply" on a job page leads, for the desktop app's job hunt.
(function () {
  "use strict";
  const isJobright = () => /(^|\.)jobright\.ai$/i.test(location.hostname);
  const byId = new Map();                            // job id -> job (from the page's own data)
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const pick = (o, keys) => { for (const k of keys) { const v = o && o[k]; if (v !== undefined && v !== null && v !== "") return v; } return undefined; };
  const isUrl = (v) => typeof v === "string" && /^https?:\/\//i.test(v);
  const external = (v) => isUrl(v) && !/^https?:\/\/([^/]*\.)?jobright\.ai\b/i.test(v);

  function toMs(v) {
    if (v === undefined || v === null || v === "") return null;
    if (typeof v === "number") return v < 1e12 ? v * 1000 : v;
    if (typeof v === "string" && /^\d{9,13}$/.test(v.trim())) return toMs(Number(v));
    if (typeof v === "string") { const t = Date.parse(v.includes("T") || /z$/i.test(v) ? v : v.replace(" ", "T")); return isNaN(t) ? null : t; }
    return null;
  }

  // "15 hours ago", "2 days ago", "just now", "today", "yesterday" -> minutes
  function agoMinutes(text) {
    const t = String(text || "").toLowerCase();
    if (/\bjust (now|posted)\b|\bmoments? ago\b|\bnew\b(?= ?today)/.test(t)) return 0;
    const m = t.match(/\b(\d+|an?|one)\s*\+?\s*(seconds?|secs?|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|wks?|w|months?|mos?)\s+ago\b/);
    if (m) {
      const n = /^\d+$/.test(m[1]) ? Number(m[1]) : 1;
      const u = m[2];
      if (/^s/.test(u)) return 0;
      if (/^(m|min)/.test(u) && !/^mo/.test(u)) return n;
      if (/^h/.test(u)) return n * 60;
      if (/^d/.test(u)) return n * 1440;
      if (/^w/.test(u)) return n * 10080;
      return n * 43200;
    }
    if (/\btoday\b/.test(t)) return 12 * 60;
    if (/\byesterday\b/.test(t)) return 36 * 60;
    return null;
  }

  function normalize(raw) {
    let o = raw;
    if (raw.jobResult && typeof raw.jobResult === "object") o = { ...(raw.companyResult || {}), ...raw.jobResult };
    const id = pick(o, ["jobId", "job_id", "id", "_id"]);
    const title = pick(o, ["jobTitle", "title", "positionTitle", "job_title"]);
    if (!id || typeof title !== "string") return null;
    const company = pick(o, ["companyName", "company_name", "employerName"]) ||
      (o.company && typeof o.company === "object" ? o.company.name || o.company.companyName : o.company) ||
      (o.hiringOrganization && o.hiringOrganization.name) || "";
    let apply = "";
    for (const k of ["applyLink", "originalUrl", "applyUrl", "apply_url", "jobUrl", "sourceUrl", "externalUrl", "redirectUrl", "url", "link"]) {
      if (external(o[k])) { apply = o[k]; break; }
    }
    const postedMs = toMs(pick(o, ["publishTime", "postedAt", "datePosted", "publishDate", "postTime", "postedTime",
                                    "postDate", "createTime", "createdAt", "firstSeenTime"]));
    const desc = pick(o, ["publishTimeDesc", "postedTimeDesc", "publishTimeText", "postedAgo", "timeAgo"]);
    const where = [o.workModel, o.workType, o.jobLocation, o.location, o.locationType, o.jobLocationType, o.remoteType]
      .filter((x) => typeof x === "string").join(" ");
    const remote = o.isRemote === true || o.remote === true || /remote|telecommute|work from home|anywhere/i.test(where);
    return { id: String(id), title: title.trim(), company: String(company || "").trim(),
             url: "https://jobright.ai/jobs/info/" + encodeURIComponent(String(id)), apply,
             posted: postedMs, ago: typeof desc === "string" ? agoMinutes(desc) : null,
             remote, where: where.trim().slice(0, 120), source: "data" };
  }

  function looksJob(o) {
    if (o.jobResult && typeof o.jobResult === "object") return true;
    const has = (k) => o[k] !== undefined;
    return (has("jobTitle") || (has("title") && (has("jobId") || has("datePosted")))) &&
      ["publishTime", "postedAt", "datePosted", "jobLocation", "workModel", "isRemote", "applyLink", "originalUrl",
       "companyName", "jobSeniority", "publishTimeDesc", "hiringOrganization"].some(has);
  }

  function walk(x, depth) {
    if (!x || depth > 9 || typeof x !== "object") return;
    if (Array.isArray(x)) { for (const y of x) walk(y, depth + 1); return; }
    if (looksJob(x)) {
      const j = normalize(x);
      if (j) { byId.set(j.id, { ...(byId.get(j.id) || {}), ...j }); if (x.jobResult) return; }
    }
    for (const v of Object.values(x)) if (v && typeof v === "object") walk(v, depth + 1);
  }
  function eat(text) { try { walk(JSON.parse(text), 0); } catch (e) { /* not JSON */ } }

  window.addEventListener("message", (e) => {
    if (e.source === window && e.data && e.data.__autobidJobs) eat(e.data.__autobidJobs.text);
  });

  function readScripts() {
    for (const s of document.querySelectorAll('script#__NEXT_DATA__, script[type="application/json"], script[type="application/ld+json"]')) {
      const t = s.textContent || "";
      if (t.length < 8e6 && /job/i.test(t)) eat(t);
    }
  }

  // job cards on the page: links to /jobs/info/<id> and the card around each one
  function cardOf(a) {
    let el = a, best = a;
    for (let i = 0; i < 8 && el.parentElement; i++) {
      el = el.parentElement;
      const n = el.querySelectorAll('a[href*="/jobs/info/"]').length;
      if (n > 1) break;
      best = el;
      if ((el.innerText || "").length > 1500) break;
    }
    return best;
  }
  function readCards() {
    const out = new Map();
    const links = Array.from(document.querySelectorAll('a[href*="/jobs/info/"], [data-job-id], [data-jobid]'));
    for (const a of links) {
      let id = a.getAttribute("data-job-id") || a.getAttribute("data-jobid") || "";
      const href = a.getAttribute("href") || "";
      const m = href.match(/\/jobs\/info\/([^/?#]+)/);
      if (m) id = decodeURIComponent(m[1]);
      if (!id || out.has(id)) continue;
      const card = a.hasAttribute("href") ? cardOf(a) : a;
      const text = (card.innerText || "").replace(/\s+\n/g, "\n");
      const head = card.querySelector("h1, h2, h3, h4, [class*='title' i]");
      const title = ((head && head.innerText) || (a.innerText || "").split("\n")[0] || "").trim();
      const ext = Array.from(card.querySelectorAll("a[href]")).map((x) => x.href).find(external) || "";
      out.set(id, { id, title, company: "", url: "https://jobright.ai/jobs/info/" + encodeURIComponent(id), apply: ext,
                    posted: null, ago: agoMinutes(text), remote: /\bremote\b/i.test(text),
                    where: (text.match(/\b(remote|hybrid|on-?site)\b/i) || [""])[0], source: "page" });
    }
    return out;
  }

  function listBox() {          // the scrolling element that holds the most job links
    let best = document.scrollingElement, n0 = 0;
    for (const el of document.querySelectorAll("div, ul, section, main")) {
      if (el.scrollHeight <= el.clientHeight + 40) continue;
      const st = getComputedStyle(el);
      if (!/(auto|scroll)/.test(st.overflowY)) continue;
      const n = el.querySelectorAll('a[href*="/jobs/info/"], [data-job-id]').length;
      if (n > n0) { n0 = n; best = el; }
    }
    return best;
  }

  function merged() {
    readScripts();
    const cards = readCards();
    const all = new Map(byId);
    for (const [id, c] of cards) {
      const d = all.get(id);
      if (!d) { all.set(id, c); continue; }
      all.set(id, { ...d, title: d.title || c.title, apply: d.apply || c.apply,
                    ago: d.ago != null ? d.ago : c.ago, remote: d.remote || c.remote, onPage: true });
    }
    return Array.from(all.values());
  }

  async function collect(cmd) {
    window.postMessage({ __autobidJobsAgain: true }, location.origin);
    await sleep(300);
    const box = listBox();
    for (let i = 0; i < (cmd.scrolls == null ? 3 : cmd.scrolls); i++) {   // load a few more
      box.scrollTop = box.scrollHeight;
      window.scrollTo(0, document.body.scrollHeight);
      await sleep(cmd.scroll_wait || 1500);
    }
    box.scrollTop = 0;
    window.scrollTo(0, 0);
    const now = Date.now();
    const jobs = merged().map((j) => ({ ...j, age_min: j.posted ? Math.max(0, Math.round((now - j.posted) / 60000)) : j.ago }));
    const signedOut = !!Array.from(document.querySelectorAll("a, button")).find((b) => b.offsetParent &&
      /^(sign in|log in|login|sign up)$/i.test((b.innerText || "").trim())) && !jobs.length;
    return { jobs, url: location.href, signedOut };
  }

  // a Jobright job page: the employer's own link, or click "Apply" (it opens the employer's page)
  async function apply(cmd) {
    readScripts();
    const m = location.pathname.match(/\/jobs\/info\/([^/?#]+)/);
    const id = m ? decodeURIComponent(m[1]) : "";
    for (let i = 0; i < 20; i++) {
      const d = id && byId.get(id);
      if (d && d.apply) return { apply: d.apply, from: "data" };
      const a = Array.from(document.querySelectorAll("a[href]")).find((x) => x.offsetParent && external(x.href) &&
        /apply/i.test((x.innerText || x.getAttribute("aria-label") || "").trim()));
      if (a) return { apply: a.href, from: "link" };
      const btns = Array.from(document.querySelectorAll('button, a, [role="button"]')).filter((b) => b.offsetParent);
      const b = btns.find((x) => /^apply( now)?$|^apply (on|at) (the )?(company|employer)|^apply on (company )?(site|website)/i.test((x.innerText || "").trim())) ||
                btns.find((x) => /^apply\b/i.test((x.innerText || "").trim()) && !/autofill|with ai|similar/i.test(x.innerText || ""));
      if (b && (cmd.click !== false) && i >= 4) { b.click(); return { clicked: (b.innerText || "").trim().slice(0, 40) }; }
      await sleep(500);
    }
    return { error: "no Apply button on this Jobright page" };
  }

  window.AutobidJobs = { isJobright, collect, apply, agoMinutes, normalize, walk, merged, _byId: byId };
})();
