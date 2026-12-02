// Autobid Fill - helper that runs in the PAGE's own JavaScript world (manifest "world": "MAIN").
// Some dropdowns (react-select: Greenhouse, many React sites) ignore simulated clicks, so this
// helper talks to the dropdown component itself: read its options, run its search, pick an option -
// exactly what a mouse click would end up calling. The extension's form engine asks via DOM events.
(function () {
  "use strict";
  if (window.__autobidMainWorld) return;
  window.__autobidMainWorld = true;

  function fiberOf(el) {
    for (const k in el) {
      if (k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")) return el[k];
    }
    return null;
  }

  function selectInstance(el) {
    for (let node = el, hops = 0; node && hops < 4; node = node.parentElement, hops++) {
      let f = fiberOf(node);
      for (let i = 0; f && i < 80; i++, f = f.return) {
        const s = f.stateNode;
        if (s && typeof s.selectOption === "function" && s.props && "options" in s.props) return s;
      }
    }
    return null;
  }

  const flat = (opts) => {
    const out = [];
    for (const o of opts || []) {
      if (o && Array.isArray(o.options)) out.push(...o.options); else out.push(o);
    }
    return out;
  };
  const label = (inst, o) => {
    try {
      if (typeof inst.getOptionLabel === "function") return String(inst.getOptionLabel(o));
      if (typeof inst.props.getOptionLabel === "function") return String(inst.props.getOptionLabel(o));
    } catch (e) { /* fall through */ }
    return String(o && (o.label != null ? o.label : o.value) || "");
  };
  const valueOf = (inst) => {
    const v = inst.props.value;
    return (Array.isArray(v) ? v : (v ? [v] : [])).map((o) => label(inst, o));
  };
  const info = (inst) => ({
    rs: true, multi: !!inst.props.isMulti, options: flat(inst.props.options).map((o) => label(inst, o)),
    value: valueOf(inst), loading: !!inst.props.isLoading,
    searchable: inst.props.isSearchable !== false,
  });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function target(id) {
    const els = Array.from(document.querySelectorAll(`[data-autobid-id="${id}"]`));
    return els[0] || null;
  }

  async function handle(req) {
    if (req.action === "ping") return { ok: true };
    const el = target(req.id);
    if (!el) return { error: "field not found" };
    const inst = selectInstance(el);
    if (!inst) return { rs: false };
    if (req.action === "info") return info(inst);
    if (req.action === "search") {
      const before = JSON.stringify(info(inst).options);
      const prev = inst.props.inputValue || "";
      try { if (typeof inst.onMenuOpen === "function") inst.onMenuOpen(); } catch (e) { /* ignore */ }
      inst.props.onInputChange(req.term, { action: "input-change", prevInputValue: prev });
      const start = Date.now();
      const end = start + (req.wait || 6000);
      await sleep(300);
      while (Date.now() < end) {
        const now = info(selectInstance(el) || inst);
        const changed = JSON.stringify(now.options) !== before;
        if (!now.loading && now.options.length && (changed || Date.now() - start > 1500)) return now;
        await sleep(200);
      }
      return info(selectInstance(el) || inst);
    }
    if (req.action === "select") {
      const i = selectInstance(el) || inst;
      const want = Array.isArray(req.labels) ? req.labels : [req.label];
      const opts = flat(i.props.options);
      const picked = [];
      for (const w of want) {
        const o = opts.find((x) => label(i, x) === w);
        if (!o) continue;
        if (i.props.isMulti && valueOf(i).includes(w)) { picked.push(w); continue; }   // already chosen
        i.selectOption(o);
        picked.push(w);
        await sleep(150);
      }
      try { if (typeof i.onMenuClose === "function") i.onMenuClose(); } catch (e) { /* ignore */ }
      await sleep(200);
      const after = selectInstance(el) || i;
      return { ...info(after), picked };
    }
    return { error: "unknown action" };
  }

  document.addEventListener("autobid-main", async (ev) => {
    let req;
    try { req = JSON.parse(ev.detail); } catch (e) { return; }
    let result;
    try { result = await handle(req); } catch (e) { result = { error: String(e && e.message || e) }; }
    document.dispatchEvent(new CustomEvent("autobid-main-reply", { detail: JSON.stringify({ cid: req.cid, result }) }));
  });
})();
