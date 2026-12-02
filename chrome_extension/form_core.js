/* Autobid Fill - form engine (runs inside the job page, in every frame).
 *
 * scanForm()        -> every field: id, kind, question, required, options, current value
 * fillField(id, v)  -> sets the value the way the page expects:
 *                        text      : real typing (insertText) or React-safe value setter
 *                        choices   : real clicks (radio, checkbox, Yes/No buttons)
 *                        dropdowns : native <select> (also hidden ones behind iCIMS/select2 widgets),
 *                                    react-select (Greenhouse) through the component itself,
 *                                    Workday button lists and "prompt" search lists,
 *                                    search-as-you-type comboboxes (Ashby / Greenhouse location)
 *                        codes     : 6-8 one-letter boxes (security / verification codes)
 * nextPage()        -> clicks "Save and Continue" / "Next" (not Submit - see submitPage())
 * submitPage()      -> clicks Submit / Submit application (the runner calls it when the form is done)
 * attachResume(...) -> puts a PDF into the resume <input type=file> (no Windows file window)
 *
 * Tuned on the markup of Greenhouse (job-boards + classic boards), Ashby, Workday and iCIMS.
 */
(function (root) {
  "use strict";
  const AB = {};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const key = (s) => norm(s).toLowerCase().replace(/[^a-z0-9+$%]+/g, " ").trim();
  const PLACEHOLDER = /^(select\.*|select…|select one|select an option|select\.\.\.|choose\.*|choose one|choose an option|please select( one)?|--+.*--+|--+|none selected|\(?make a selection\)?|select from list|start typing\.*|search\.*|type to search\.*|no selection)$/i;
  const RESUME = /(r[eé]sum[eé]|\bcv\b|curriculum)/i;
  const COVER = /cover\s*letter|motivation/i;
  const FIELD_BOX = '[data-automation-id^="formField"], .ashby-application-form-field-entry, .select__container, ' +
                    '.field, .form-field, .form-group, .application-question, .iCIMS_FieldRow, .iCIMS_TableRow, ' +
                    '[class*="FieldRow"], [class*="field-wrapper"], [class*="question"]';
  const LABELISH = 'label, legend, [class*="question-title"], [class*="questionTitle"], [class*="label" i], ' +
                   '[data-automation-id="richText"], [id$="-label"], .iCIMS_InfoMsg_Label';

  function textOf(el) {
    if (!el) return "";
    return norm(el.innerText !== undefined && el.innerText !== "" ? el.innerText : el.textContent);
  }

  function visible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const st = getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 || r.height > 0;
  }

  function cleanLabel(t) {
    return norm(t).replace(/\s*\*+\s*/g, " ").replace(/\s*\((required|optional)\)\s*/gi, " ")
      .replace(/\s+required\s*$/i, "").trim();
  }

  function byIds(doc, ids) {
    return norm((ids || "").split(/\s+/).map((i) => textOf(doc.getElementById(i))).filter(Boolean).join(" "));
  }

  // label text without the values of controls nested in it
  function labelText(lab) {
    if (!lab) return "";
    if (!lab.querySelector("input,select,textarea,button")) return textOf(lab);
    const c = lab.cloneNode(true);
    c.querySelectorAll("input,select,textarea,button,[role=listbox]").forEach((x) => x.remove());
    return norm(c.textContent);
  }

  function fieldBox(el) {
    return el.closest(FIELD_BOX);
  }

  // label text found inside the control's field box (Workday formField-*, Ashby field entry, ...)
  function boxLabel(el) {
    const box = fieldBox(el);
    if (!box) return null;
    for (const lab of box.querySelectorAll(LABELISH)) {
      if (lab.contains(el) || lab.querySelector("input,select,textarea,[role=combobox],[role=listbox]")) continue;
      const t = labelText(lab);
      if (t && t.length <= 400 && !PLACEHOLDER.test(t)) return { text: t, node: lab };
    }
    return null;
  }

  // the question a control belongs to: { text, nodes (for the "required" check) }
  function labelInfo(el) {
    const doc = el.ownerDocument;
    const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
      .map((i) => doc.getElementById(i)).filter((n) => n && !n.contains(el) && !/value|placeholder|single/i.test(n.className || ""));
    if (ids.length) {
      const t = norm(ids.map(labelText).join(" "));
      if (t) return { text: t, nodes: ids };
    }
    if (el.labels && el.labels.length) {
      const t = labelText(el.labels[0]);
      if (t) return { text: t, nodes: [el.labels[0]] };
    }
    const lab = el.closest("label");
    if (lab && labelText(lab)) return { text: labelText(lab), nodes: [lab] };
    const bl = boxLabel(el);
    if (bl) return { text: bl.text, nodes: [bl.node] };
    const al = el.getAttribute("aria-label");
    if (al) return { text: norm(al.replace(/\b(select one|required)\b/gi, "")), nodes: [], aria: al };
    let node = el;
    for (let i = 0; i < 6 && node; i++) {                 // nearest text before the control
      let prev = node.previousElementSibling;
      while (prev) {
        if (!prev.querySelector("input,select,textarea,[role=combobox]")) {
          const t = textOf(prev);
          if (t && t.length <= 250) return { text: t, nodes: [prev] };
        }
        prev = prev.previousElementSibling;
      }
      node = node.parentElement;
    }
    return { text: norm(el.getAttribute("placeholder") || el.getAttribute("name") || el.id || ""), nodes: [] };
  }
  const labelFor = (el) => labelInfo(el).text;

  function ownLabel(input) {                              // text of one radio / checkbox option
    if (input.labels && input.labels.length) return labelText(input.labels[0]);
    const lab = input.closest("label");
    if (lab) return labelText(lab);
    const al = input.getAttribute("aria-label");
    if (al) return norm(al);
    const lb = byIds(input.ownerDocument, input.getAttribute("aria-labelledby"));
    if (lb) return lb;
    const next = input.nextElementSibling;
    return next ? textOf(next) : norm(input.value);
  }

  const REQ_CLASS = /(^|[\s_-])(required|is-required|iCIMS_Required)([\s_-]|$)|_required_/i;
  function marksRequired(node) {
    if (!node || node.nodeType !== 1) return false;
    if (REQ_CLASS.test(String(node.className || ""))) return true;
    if (/\*\s*$/.test(textOf(node)) || /\(required\)/i.test(textOf(node))) return true;
    return !!node.querySelector('abbr[title*="required" i], .required, [class*="required" i], [aria-label="required" i]');
  }

  function isRequired(el, info) {
    if (el.required || el.getAttribute("aria-required") === "true") return true;
    const t = norm(info.text);
    if (/\*/.test(t) || /\(required\)/i.test(t)) return true;
    if (info.aria && /\brequired\b/i.test(info.aria)) return true;
    if ((info.nodes || []).some(marksRequired)) return true;
    const box = el.closest('[aria-required="true"], [data-required="true"]');
    return !!box;
  }

  // ---------------------------------------------------- choice BUTTONS (Yes / No pills etc.)
  const NOT_CHOICE = /^(submit|apply|next|back|previous|continue|save|cancel|upload|attach|remove|delete|add|edit|close|browse|search|sign in|log in|done|ok|clear|reset|dropbox|google drive|enter manually|locate me|show more|show less|view|download|send|skip|menu|share|copy|×|x|select files?|autofill|use my)\b/i;

  function optionText(el) {
    if (el.tagName === "INPUT") return ownLabel(el);
    return textOf(el) || norm(el.getAttribute("aria-label") || el.getAttribute("title") || "");
  }

  function isOn(el) {
    if (el.tagName === "INPUT") return !!el.checked;
    for (const a of ["aria-pressed", "aria-checked", "aria-selected"]) if (el.getAttribute(a) === "true") return true;
    const ds = (el.getAttribute("data-state") || "").toLowerCase();
    if (/^(on|checked|active|selected)$/.test(ds)) return true;
    const inner = el.querySelector('input[type="radio"],input[type="checkbox"]');
    if (inner && inner.checked) return true;
    return /(^|[\s_-])(active|selected|checked|is-selected|is-active|isselected|pressed)([\s_-]|$)|_active_|_selected_/i.test(String(el.className || ""));
  }

  function choiceButtonGroups(doc) {
    const cands = Array.from(doc.querySelectorAll('button, [role="button"], [role="radio"], [role="switch"], [role="checkbox"]:not(input)'))
      .filter((b) => {
        if (!visible(b) || b.closest('[role="listbox"],nav,header,footer,[role="dialog"] [aria-label="Close"]')) return false;
        if ((b.getAttribute("type") || "").toLowerCase() === "submit" || b.getAttribute("aria-haspopup")) return false;
        const t = optionText(b);
        return t && t.length <= 40 && !NOT_CHOICE.test(t);
      });
    const byParent = new Map();
    for (const b of cands) {
      const p = b.closest('[role="radiogroup"]') || b.parentElement;
      if (!byParent.has(p)) byParent.set(p, []);
      byParent.get(p).push(b);
    }
    const groups = [];
    for (const [box, members] of byParent) {
      if (members.length < 2 || members.length > 8) continue;
      if (members.some((m) => m.querySelector("button,[role=button],input:not([type=radio]):not([type=checkbox])"))) continue;
      groups.push({ box, members });
    }
    return groups;
  }

  function groupQuestion(inputs) {
    const first = inputs[0];
    const fs = first.closest("fieldset");
    if (fs) {
      const lg = fs.querySelector("legend");
      if (lg && textOf(lg)) return { text: textOf(lg), nodes: [lg] };
    }
    const g = first.closest('[role="radiogroup"],[role="group"]');
    if (g) {
      const t = g.getAttribute("aria-label") || byIds(g.ownerDocument, g.getAttribute("aria-labelledby"));
      if (t) return { text: norm(t), nodes: [g] };
    }
    let anc = first.parentElement;                         // smallest box holding all options
    while (anc && !inputs.every((i) => anc.contains(i))) anc = anc.parentElement;
    const optionTexts = new Set(inputs.map(optionText));
    for (let a = anc, depth = 0; a && depth < 4; a = a.parentElement, depth++) {
      // text inside the box before the first option
      const walker = a.ownerDocument.createTreeWalker(a, NodeFilter.SHOW_ELEMENT);
      for (let n = walker.currentNode; n; n = walker.nextNode()) {
        if (n.contains(first) || n === first) continue;
        if (n.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING) {
          if (!n.querySelector("input,select,textarea,button,[role=radio]") && n.children.length === 0) {
            const t = textOf(n);
            if (t && !optionTexts.has(t) && t.length <= 300 && t !== "*") return { text: t, nodes: [n, n.parentElement] };
          }
        }
      }
      let prev = a.previousElementSibling;                // or just before the box
      while (prev) {
        const t = textOf(prev);
        if (t && !prev.querySelector("input,select,textarea,button,[role=radio]") && t.length <= 300) return { text: t, nodes: [prev] };
        prev = prev.previousElementSibling;
      }
    }
    return { text: "", nodes: [] };
  }

  // ---------------------------------------------------------------- main-world helper
  let cidSeq = 0;
  function mainCall(action, payload, timeout) {
    const doc = root.document;
    return new Promise((resolve) => {
      const cid = "ab" + Date.now().toString(36) + (cidSeq++);
      let done = false;
      const onReply = (ev) => {
        let d;
        try { d = JSON.parse(ev.detail); } catch (e) { return; }
        if (d.cid !== cid) return;
        done = true;
        doc.removeEventListener("autobid-main-reply", onReply);
        resolve(d.result);
      };
      doc.addEventListener("autobid-main-reply", onReply);
      doc.dispatchEvent(new CustomEvent("autobid-main", { detail: JSON.stringify({ cid, action, ...payload }) }));
      setTimeout(() => { if (!done) { doc.removeEventListener("autobid-main-reply", onReply); resolve(null); } }, timeout || 1500);
    });
  }

  // ---------------------------------------------------------------- matching
  const US_STATES = { al: "alabama", ak: "alaska", az: "arizona", ar: "arkansas", ca: "california", co: "colorado",
    ct: "connecticut", de: "delaware", fl: "florida", ga: "georgia", hi: "hawaii", id: "idaho", il: "illinois",
    in: "indiana", ia: "iowa", ks: "kansas", ky: "kentucky", la: "louisiana", me: "maine", md: "maryland",
    ma: "massachusetts", mi: "michigan", mn: "minnesota", ms: "mississippi", mo: "missouri", mt: "montana",
    ne: "nebraska", nv: "nevada", nh: "new hampshire", nj: "new jersey", nm: "new mexico", ny: "new york",
    nc: "north carolina", nd: "north dakota", oh: "ohio", ok: "oklahoma", or: "oregon", pa: "pennsylvania",
    ri: "rhode island", sc: "south carolina", sd: "south dakota", tn: "tennessee", tx: "texas", ut: "utah",
    vt: "vermont", va: "virginia", wa: "washington", wv: "west virginia", wi: "wisconsin", wy: "wyoming",
    dc: "district of columbia", us: "united states", usa: "united states", uk: "united kingdom" };

  function wantedTokens(w) {
    // "Austin, TX" -> austin texas ; only UPPER-CASE 2-3 letter words are treated as abbreviations
    return norm(w).split(/[^A-Za-z0-9+$%]+/).filter(Boolean).flatMap((t) => {
      const full = /^[A-Z]{2,3}$/.test(t) && US_STATES[t.toLowerCase()];
      return (full || t.toLowerCase()).split(" ");
    });
  }

  function matchScore(option, wanted) {
    const o = key(option), w = key(wanted);
    if (!o || !w) return 0;
    if (o === w) return 100;
    const ot = o.split(" "), wt = wantedTokens(wanted);
    const startsWith = (a, b) => b.length <= a.length && b.every((t, i) => a[i] === t);
    if (startsWith(ot, wt)) return 85;                     // "Yes" -> "Yes, I am authorized"
    if (startsWith(wt, ot) && ot.length >= 2) return 75;
    const joined = " " + ot.join(" ") + " ";
    if (joined.includes(" " + wt.join(" ") + " ")) return 65;
    const common = wt.filter((t) => ot.includes(t)).length;
    if (!common) return 0;
    const cover = common / wt.length;
    if (cover < 0.5 || (wt.length > 1 && ot[0] !== wt[0] && cover < 0.75)) return 0;
    return 30 + 30 * cover - Math.min(10, Math.abs(ot.length - wt.length));
  }

  function bestText(options, wanted) {
    let best = null, score = 0;
    for (const o of options) {
      const s = matchScore(o, wanted);
      if (s > score) { best = o; score = s; }
    }
    return best;
  }

  function searchTerms(w) {
    const out = [norm(w)];
    const head = norm(String(w).split(/[,(/]/)[0]);
    if (head && head !== out[0]) out.push(head);
    const first = head.split(" ")[0];
    if (first && first.length >= 3 && !out.includes(first)) out.push(first);
    return out;
  }

  // ---------------------------------------------------------------- events
  function fireMouse(el) {
    const r = el.getBoundingClientRect();
    const o = { bubbles: true, cancelable: true, view: el.ownerDocument.defaultView,
                clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0, buttons: 1 };
    for (const t of ["pointerover", "mouseover", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      const E = t.startsWith("pointer") && typeof PointerEvent !== "undefined" ? PointerEvent : MouseEvent;
      el.dispatchEvent(new E(t, { ...o, pointerType: "mouse", isPrimary: true }));
    }
  }

  function key_(el, k) {
    const o = { key: k, code: k, bubbles: true, cancelable: true,
                keyCode: { ArrowDown: 40, Enter: 13, Escape: 27, Tab: 9 }[k] || 0 };
    o.which = o.keyCode;
    el.dispatchEvent(new KeyboardEvent("keydown", o));
    el.dispatchEvent(new KeyboardEvent("keyup", o));
  }

  function setNative(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype :
      el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    desc.set.call(el, value);                              // bypasses React's value tracker
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // type like a person: the browser's own insertText (trusted input events), else the value setter
  function typeInto(el, text) {
    text = String(text == null ? "" : text);
    const doc = el.ownerDocument;
    try { el.focus({ preventScroll: true }); } catch (e) { el.focus(); }
    if (doc.activeElement === el && el.tagName !== "SELECT") {
      try {
        if (typeof el.select === "function") el.select();
        const ok = text ? doc.execCommand("insertText", false, text) : doc.execCommand("delete");
        if (ok && el.value === text) return;
      } catch (e) { /* fall back */ }
    }
    setNative(el, text);
  }

  function blurOut(el) {
    el.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    el.dispatchEvent(new FocusEvent("blur"));
    try { el.blur(); } catch (e) { /* ignore */ }
  }

  // ---------------------------------------------------------------- dropdown kinds
  function isReactSelectDom(el) {
    return !!el.closest('.select__container, [class*="select__control"], [class*="-container"] [class*="-ValueContainer"]') ||
           /select__input|react-select/.test(el.className || "") || /^react-select/.test(el.id || "");
  }

  function comboKind(el) {
    if (el.matches('[data-uxi-widget-type="selectinput"]') || el.closest('[data-automation-id="multiselectInputContainer"]')) return "prompt";
    if (el.tagName === "BUTTON" && el.getAttribute("aria-haspopup") === "listbox") return "button";
    if (el.getAttribute("role") === "combobox") return "combo";
    return "";
  }

  function listboxOf(input) {
    const doc = input.ownerDocument;
    for (const a of ["aria-controls", "aria-owns"]) {
      const id = input.getAttribute(a);
      if (id) {
        const lb = doc.getElementById(id);
        if (lb) return lb;
      }
    }
    return null;
  }

  // options of the list that THIS control opened (other lists may still be on screen)
  let openedFrom = null, beforeOpen = new Set();
  function markBefore(input) {
    openedFrom = input;
    beforeOpen = new Set(visibleOptionsRaw(input));
  }
  function visibleOptions(input) {
    const all = visibleOptionsRaw(input);
    if (openedFrom !== input || !beforeOpen.size || listboxOf(input)) return all;
    const fresh = all.filter((o) => !beforeOpen.has(o));
    return fresh.length ? fresh : all;
  }

  function closeOutside(input) {                               // lists that close on an outside click
    const body = input.ownerDocument.body;
    for (const t of ["pointerdown", "mousedown", "mouseup", "click"]) {
      body.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, clientX: 1, clientY: 1 }));
    }
  }

  function visibleOptionsRaw(input) {
    const lb = listboxOf(input);
    let opts = lb ? Array.from(lb.querySelectorAll('[role="option"]')) : [];
    if (!opts.length) {
      const r = input.getBoundingClientRect();
      opts = Array.from(input.ownerDocument.querySelectorAll('[role="option"], [data-automation-id="promptOption"]')).filter((o) => {
        if (!visible(o) || o.closest("select")) return false;
        const q = o.getBoundingClientRect();
        return q.top > r.top - 700 && q.top < r.bottom + 800;
      });
    }
    return opts.filter((o) => visible(o) && !/^no (results|options|matches)/i.test(textOf(o)) && !/loading/i.test(textOf(o)));
  }

  // wait for the list THIS click opened: options that were already on screen before do not count
  // (pages redraw a moment after the click; reading too early returns the previous list)
  async function waitOptions(input, ms) {
    const end = Date.now() + ms;
    for (;;) {
      const raw = visibleOptionsRaw(input);
      const fresh = openedFrom === input && beforeOpen.size && !listboxOf(input) ? raw.filter((o) => !beforeOpen.has(o)) : raw;
      if (fresh.length) return fresh;
      if (Date.now() > end) return visibleOptions(input);
      await sleep(150);
    }
  }

  async function openCombo(input) {
    input.scrollIntoView({ block: "center" });
    markBefore(input);
    if (listboxOf(input) && visibleOptionsRaw(input).length) return;     // already open
    try { input.focus({ preventScroll: true }); } catch (e) { input.focus(); }
    const control = input.closest('[class*="control"], [class*="Control"]');
    fireMouse(control && control !== input ? control : input);
    await sleep(200);
    if (!visibleOptions(input).length) {
      if (control && control !== input) { fireMouse(input); await sleep(150); }
      if (!visibleOptions(input).length) { key_(input, "ArrowDown"); await sleep(250); }
    }
  }

  async function closeCombo(input, toggle) {
    key_(input, "Escape");
    await sleep(120);
    if (toggle && visibleOptions(input).length) { fireMouse(toggle === true ? input : toggle); await sleep(150); }
    if (visibleOptions(input).length) closeOutside(input);
    blurOut(input);
    openedFrom = null;
  }

  async function readListOptions(input) {
    const seen = [];
    let stable = 0;
    for (let i = 0; i < 60 && stable < 2; i++) {        // virtualised lists: scroll to the end
      const opts = visibleOptions(input);
      let added = 0;
      for (const o of opts) {
        const t = textOf(o);
        if (t && !seen.includes(t) && !PLACEHOLDER.test(t)) { seen.push(t); added++; }
      }
      stable = added ? 0 : stable + 1;
      const last = opts[opts.length - 1];
      const menu = last && scroller(last);
      if (menu && menu.scrollTop + menu.clientHeight < menu.scrollHeight - 2) menu.scrollTop += Math.max(40, menu.clientHeight - 20);
      else if (!added) break;
      await sleep(120);
    }
    return seen;
  }

  function promptSelected(el) {
    const box = fieldBox(el) || el.parentElement.parentElement;
    return Array.from(box.querySelectorAll('[data-automation-id="selectedItem"], [data-automation-id="selectedItemList"] [title]'))
      .map((s) => norm(s.getAttribute("title") || textOf(s))).filter(Boolean);
  }

  function comboValue(el, kind) {
    if (kind === "button") {
      const t = textOf(el);
      return PLACEHOLDER.test(t) ? "" : t;
    }
    if (kind === "prompt") return promptSelected(el).join(", ");
    for (const box of [el.closest('.select__container, [class*="select__control"]'), el.parentElement, el.parentElement && el.parentElement.parentElement]) {
      if (!box || box.querySelectorAll("input, select, textarea, button").length > 2) continue;
      const single = box.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value__label"]');
      if (single) return PLACEHOLDER.test(textOf(single)) ? "" : textOf(single);
    }
    const t = el.tagName === "INPUT" ? norm(el.value) : textOf(el);
    return PLACEHOLDER.test(t) ? "" : t;
  }

  // hidden native <select> with a visible widget on top (iCIMS, select2, chosen, ...)
  function widgetFor(sel) {
    const near = [sel.nextElementSibling, sel.previousElementSibling, sel.parentElement && sel.parentElement.nextElementSibling]
      .filter(Boolean);
    for (const n of near) {
      if (visible(n) && /select|dropdown|chosen|combo|picker|icims/i.test((n.className || "") + " " + (n.id || ""))) return n;
    }
    const p = sel.parentElement;
    if (p && visible(p) && /select|dropdown|chosen|combo|picker/i.test(p.className || "") && p.querySelectorAll("select").length === 1) return p;
    return null;
  }

  // 6-8 one-letter boxes in a row = one verification / security code
  function codeGroups(doc) {
    const one = Array.from(doc.querySelectorAll('input')).filter((i) =>
      /^(text|tel|number|)$/.test((i.getAttribute("type") || "").toLowerCase()) && i.maxLength === 1 && visible(i));
    const groups = new Map();
    for (const i of one) {
      const p = i.parentElement && i.parentElement.querySelectorAll("input").length > 1 ? i.parentElement
        : (i.parentElement && i.parentElement.parentElement) || i.parentElement;
      if (!groups.has(p)) groups.set(p, []);
      groups.get(p).push(i);
    }
    return Array.from(groups.values()).filter((g) => g.length >= 4 && g.length <= 10);
  }

  const DATE_PARTS = ["dateSectionMonth-input", "dateSectionDay-input", "dateSectionYear-input"];
  function dateGroups(doc) {
    const firsts = Array.from(doc.querySelectorAll('[data-automation-id="dateSectionMonth-input"], [data-automation-id="dateSectionYear-input"]'))
      .filter((m) => visible(m) || visible(m.parentElement));
    const seen = new Set(), out = [];
    for (const f of firsts) {
      let box = f.closest('[data-automation-id="dateInputWrapper"], [data-automation-id^="formField"]') || f.parentElement.parentElement;
      if (seen.has(box)) continue;
      seen.add(box);
      const parts = DATE_PARTS.map((p) => box.querySelector(`[data-automation-id="${p}"]`)).filter(Boolean);
      if (parts.length) out.push(parts);
    }
    return out;
  }

  function dateBits(v) {                                    // "11/27/2026" | "2026-11-27" -> {m, d, y}
    v = norm(v);
    let m = v.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
    if (m) return { y: m[1], m: m[2].padStart(2, "0"), d: m[3].padStart(2, "0") };
    m = v.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})/);
    if (m) return { m: m[1].padStart(2, "0"), d: m[2].padStart(2, "0"), y: m[3] };
    m = v.match(/^(\d{1,2})[\/.-](\d{4})$/);
    if (m) return { m: m[1].padStart(2, "0"), d: "", y: m[2] };
    return null;
  }

  // ---------------------------------------------------------------- scan
  function skipControl(el) {
    if (el.closest("header, nav, [role=search], [role=banner], footer")) return true;
    if (el.getAttribute("aria-hidden") === "true" || el.closest('[aria-hidden="true"]')) return true;
    const st = getComputedStyle(el);
    if (el.tabIndex === -1 && parseFloat(st.opacity) === 0 && el.tagName === "INPUT") return true;   // required-proxies
    return false;
  }

  AB.scanForm = async function (opts) {
    opts = opts || {};
    const doc = root.document;
    doc.querySelectorAll("[data-autobid-id]").forEach((e) => {
      delete e.dataset.autobidId; delete e.dataset.autobidGroup; delete e.dataset.autobidKind; delete e.dataset.autobidOpt;
    });
    doc.querySelectorAll('[data-autobid-box]').forEach((e) => delete e.dataset.autobidBox);
    const fields = [];
    const groups = new Map();
    let n = 0;
    const main = await mainCall("ping", {}, 800);          // page-world helper loaded?

    for (const members of dateGroups(doc)) {               // Workday dates: MM / DD / YYYY sections
      const id = String(n++);
      members.forEach((m) => { m.dataset.autobidId = id; m.dataset.autobidKind = "wddate"; m.dataset.autobidGroup = "1"; });
      const bl = boxLabel(members[0]) || { text: "Date", node: null };
      const vals = members.map((m) => norm(m.value || m.getAttribute("aria-valuetext") || "")).filter((v) => /\d/.test(v));
      fields.push({ id, kind: "text", input: "date", custom: "wd-date", question: cleanLabel(bl.text),
                    required: marksRequired(bl.node) || /\*/.test(bl.text) || members.some((m) => m.getAttribute("aria-required") === "true"),
                    value: vals.length === members.length ? vals.join("/") : "" });
    }

    for (const members of codeGroups(doc)) {               // security / verification code boxes
      const id = String(n++);
      members.forEach((m) => { m.dataset.autobidId = id; m.dataset.autobidKind = "code"; m.dataset.autobidGroup = "1"; });
      const li = labelInfo(members[0]);
      let q = boxLabel(members[0]);
      q = q ? q.text : (/code/i.test(li.text) ? li.text : "Security code");
      if (!/code|otp|pin/i.test(q)) q = "Security code (" + q + ")";
      fields.push({ id, kind: "text", input: "code", question: cleanLabel(q), required: true,
                    value: members.map((m) => m.value || "").join("") });
    }

    for (const { box, members } of choiceButtonGroups(doc)) {
      const gq = groupQuestion(members);
      if (!gq.text) continue;                               // a toolbar, not a question
      const id = String(n++);
      const options = members.map(optionText);
      box.dataset.autobidBox = "1";
      members.forEach((m, i) => { m.dataset.autobidId = id; m.dataset.autobidOpt = options[i]; m.dataset.autobidKind = "buttons"; });
      const on = members.filter(isOn).map((m) => m.dataset.autobidOpt);
      const multi = members.every((m) => m.getAttribute("role") === "checkbox");
      const fbox = fieldBox(members[0]);
      fields.push({ id, kind: multi ? "checkbox_group" : "radio", question: cleanLabel(gq.text), buttons: true,
                    required: /\*/.test(gq.text) || gq.nodes.some(marksRequired) ||
                              !!(fbox && Array.from(fbox.querySelectorAll(LABELISH)).some(marksRequired)) ||
                              members.some((m) => m.closest('[aria-required="true"]')),
                    options, value: multi ? on : (on[0] || "") });
    }

    const els = Array.from(doc.querySelectorAll('input, select, textarea, [role="combobox"], button[aria-haspopup="listbox"], ' +
                                                '[contenteditable="true"], [contenteditable=""], [role="textbox"]:not(input):not(textarea)'))
      .filter((el) => !(el.isContentEditable && el.parentElement && el.parentElement.closest('[contenteditable="true"]')))
      .filter((el) => !el.matches('[role="textbox"]:not(input):not(textarea)') || el.isContentEditable)
      .filter((el) => !el.closest('[data-autobid-box="1"]') && !el.dataset.autobidId);
    for (const el of els) {
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute("type") || (tag === "input" ? "text" : "")).toLowerCase();
      if (tag === "input" && /^(hidden|submit|button|image|reset|search|file)$/.test(type)) continue;
      if (el.disabled || (el.readOnly && !el.getAttribute("role") && tag !== "button")) continue;
      if (el.dataset.autobidGroup || el.dataset.autobidId) continue;
      if (tag !== "input" && tag !== "select" && tag !== "textarea" && tag !== "button" && el.querySelector("input")) continue;
      if (el.isContentEditable && tag !== "input" && tag !== "textarea") {   // rich-text answer boxes
        if (!visible(el) || skipControl(el)) continue;
        const li = labelInfo(el);
        if (!li.text) continue;
        const id = String(n++);
        el.dataset.autobidId = id;
        el.dataset.autobidKind = "rich";
        fields.push({ id, kind: "textarea", question: cleanLabel(li.text), required: isRequired(el, li), value: textOf(el) });
        continue;
      }
      if (el.matches('[role="listbox"] *')) continue;

      if (type === "radio" || type === "checkbox") {
        const name = el.name || "";
        const gkey = type + ":" + (name || ("_" + n));
        if (!groups.has(gkey)) {
          const members = name ? els.filter((x) => x.name === name && (x.type || "").toLowerCase() === type) : [el];
          groups.set(gkey, members);
          const anyVisible = members.some((m) => visible(m) || visible(m.closest("label")) ||
                                                 (m.labels && m.labels[0] && visible(m.labels[0])));
          if (!anyVisible || members.every((m) => m.closest("header, nav, footer"))) continue;
          const id = String(n++);
          const options = members.map(ownLabel);
          members.forEach((m, i) => { m.dataset.autobidId = id; m.dataset.autobidOpt = options[i]; m.dataset.autobidGroup = "1"; });
          const kind = type === "radio" ? "radio" : (members.length > 1 ? "checkbox_group" : "checkbox");
          let q = members.length > 1 || type === "radio" ? groupQuestion(members) : { text: options[0], nodes: members[0].labels ? Array.from(members[0].labels) : [] };
          let boxReq = false;
          if (kind === "checkbox") {
            const gq = groupQuestion(members);       // "Terms *" / "Privacy" (required) above a lone "I agree" box
            const fb = fieldBox(members[0]);
            boxReq = !!gq.text && (/\*/.test(gq.text) || gq.nodes.some(marksRequired) ||
                     !!(fb && Array.from(fb.querySelectorAll(LABELISH)).some((l) => !l.contains(members[0]) && marksRequired(l))));
            if (q.text.length <= 3 || (gq.text && gq.text.length < 200 && boxReq)) {
              q = gq.text ? { text: gq.text + (q.text && gq.text !== q.text ? " — " + q.text : ""), nodes: gq.nodes } : q;
            }
          }
          const text = q.text || options[0];
          const f = { id, kind, question: cleanLabel(text),
                      required: boxReq || members.some((m) => isRequired(m, { text, nodes: q.nodes })) };
          if (kind === "checkbox") f.value = !!members[0].checked;
          else {
            f.options = options;
            const on = members.filter((m) => m.checked).map((m) => m.dataset.autobidOpt);
            f.value = kind === "radio" ? (on[0] || "") : on;
          }
          fields.push(f);
        }
        continue;
      }

      let widget = null;
      if (tag === "select" && !visible(el)) {
        widget = widgetFor(el);
        if (!widget) continue;
      } else if (!visible(el) && !(isReactSelectDom(el) && visible(el.parentElement))) continue;
      if (skipControl(el)) continue;
      const info = labelInfo(el);
      if (!info.text) continue;
      const id = String(n++);
      el.dataset.autobidId = id;
      const f = { id, question: cleanLabel(info.text), required: isRequired(el, info) };
      const ck = comboKind(el);
      if (tag === "select") {
        f.kind = el.multiple ? "listbox" : "select";
        if (widget) f.custom = "hidden-select";
        f.options = Array.from(el.options).map((o) => norm(o.text)).filter((t) => t && !PLACEHOLDER.test(t));
        const cur = el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
        f.value = el.multiple ? Array.from(el.selectedOptions).map((o) => norm(o.text))
                              : (cur && !PLACEHOLDER.test(norm(cur.text)) && el.value !== "" ? norm(cur.text) : "");
      } else if (ck) {
        f.kind = "select";
        f.custom = ck;
        const rs = ck === "combo" && main ? await mainCall("info", { id }) : null;
        if (rs && rs.rs) {                                   // react-select (Greenhouse ...)
          f.custom = "react-select";
          f.options = rs.options.filter((t) => t && !PLACEHOLDER.test(t));
          f.value = rs.multi ? rs.value : (rs.value[0] || "");
          if (rs.multi) f.kind = "listbox";
          if (!f.options.length && opts.readDropdowns !== false) {
            f.options = await readComboDom(el, ck);          // options appear only once opened
          }
          if (!f.options.length) f.search = true;            // search-as-you-type (location ...)
        } else {
          f.value = comboValue(el, ck);
          f.options = opts.readDropdowns === false ? [] : await readComboDom(el, ck);
          if (!f.options.length) f.search = true;
        }
      } else {
        f.kind = tag === "textarea" ? "textarea" : "text";
        f.input = type;
        f.value = el.value || "";
      }
      fields.push(f);
    }
    const first = (id) => doc.querySelector(`[data-autobid-id="${id}"]`);
    for (const f of fields) {                               // red text / aria-invalid under the field
      const el = first(f.id);
      const err = fieldError(el);
      if (err) f.error = err;
      const sec = sectionOf(el);
      if (sec) f.section = sec;
    }
    fields.sort((a, b) => {                                 // page order, as you see the form
      const x = first(a.id), y = first(b.id);
      if (!x || !y || x === y) return 0;
      return x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
    return fields;
  };

  async function readComboDom(el, ck) {
    if (ck === "prompt") {                                  // Workday: top level of the prompt
      await openCombo(el);
      if (!visibleOptions(el).length) { key_(el, "Enter"); await sleep(400); }
      const out = await readListOptions(el);
      await closeCombo(el);
      await sleep(150);
      return out;
    }
    if (ck === "button") {
      el.scrollIntoView({ block: "center" });
      markBefore(el);
      fireMouse(el);
      await waitOptions(el, 1500);
      const out = await readListOptions(el);
      await closeCombo(el, true);                             // Escape, else click it shut
      return out;
    }
    await openCombo(el);
    const out = await readListOptions(el);
    await closeCombo(el, true);
    return out;
  }

  // the error a field shows (Workday: aria-invalid + red text under the field; others: role=alert etc.)
  const ERR_SEL = '[data-automation-id="errorMessage"], [data-automation-id*="error" i], [role="alert"], ' +
                  '.error-message, .field-error, .iCIMS_Error, [class*="errorMessage"], [class*="error-text" i], ' +
                  '[class*="ErrorMessage"], [id$="-error"], [id$="_error"]';
  function fieldError(el) {
    if (!el) return "";
    const doc = el.ownerDocument;
    const invalid = el.getAttribute("aria-invalid") === "true" || !!el.closest('[aria-invalid="true"]');
    let msg = "";
    for (const id of (el.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean)) {
      const n = doc.getElementById(id);
      const t = n && visible(n) ? textOf(n) : "";
      if (t && /error|required|invalid|must|please|enter|select|valid|format|cannot|not allowed/i.test(t)) msg = t;
    }
    if (!msg) {
      const box = fieldBox(el);
      if (box && box.querySelectorAll("input, select, textarea, [role=combobox], button[aria-haspopup]").length <= 12) {
        const e = Array.from(box.querySelectorAll(ERR_SEL)).find((n) => visible(n) && textOf(n) && textOf(n).length < 300 &&
                                                                       !n.querySelector("input, select, textarea"));
        if (e) msg = textOf(e);
      }
    }
    return msg || (invalid ? "invalid value" : "");
  }

  // the heading of the part of the form a field is in ("Education", "Employment", "Voluntary Self-ID" ...)
  function sectionOf(el) {
    const H = 'h1, h2, h3, h4, legend, [role="heading"], .section-header, [class*="section-title" i], [class*="SectionTitle"]';
    for (let a = el, depth = 0; a && depth < 10; a = a.parentElement, depth++) {
      for (let p = a.previousElementSibling; p; p = p.previousElementSibling) {
        const h = p.matches(H) ? p : Array.from(p.querySelectorAll(H)).pop();
        if (h && visible(h)) {
          const t = textOf(h);
          if (t && t.length <= 80) return t;
        }
      }
    }
    return "";
  }

  // page errors shown after a failed "Next" (Workday / iCIMS validation)
  function pageErrors(doc) {
    const nodes = doc.querySelectorAll('[role="alert"], [data-automation-id="errorMessage"], [data-automation-id="errorHeading"], ' +
                                       '[data-automation-id="errorBanner"], [data-automation-id*="errorWidget" i], ' +
                                       '.error-message, .field-error, .iCIMS_Error, [class*="errorMessage"], [aria-live="assertive"]');
    return Array.from(nodes).filter(visible).map(textOf).filter((t) => t && t.length < 300).slice(0, 8);
  }
  AB.pageErrors = () => pageErrors(root.document);

  // ---------------------------------------------------------------- fill
  function scroller(opt) {
    for (let a = opt && opt.parentElement; a && a !== document.body; a = a.parentElement) {
      if (a.scrollHeight > a.clientHeight + 2 && /(auto|scroll)/.test(getComputedStyle(a).overflowY)) return a;
    }
    return null;
  }

  async function chooseOption(input, wanted, maxScroll) {
    for (let i = 0; i < (maxScroll || 40); i++) {
      const opts = visibleOptions(input);
      const t = bestText(opts.map(textOf), wanted);
      if (t) {
        const o = opts.find((x) => textOf(x) === t);
        o.scrollIntoView({ block: "nearest" });
        fireMouse(o);
        await sleep(250);
        return t;
      }
      const last = opts[opts.length - 1];
      const menu = last && scroller(last);
      if (!menu) break;
      const before = menu.scrollTop;
      menu.scrollTop += Math.max(40, menu.clientHeight - 20);
      await sleep(180);
      if (menu.scrollTop === before) break;
    }
    return null;
  }

  async function fillReactSelect(id, el, rs, wanted) {
    const picked = [];
    for (const w of wanted) {
      let options = rs.options;
      let label = bestText(options, w);
      if (!label && rs.searchable) {
        for (const term of searchTerms(w)) {
          const r = await mainCall("search", { id, term, wait: 7000 }, 9000);
          if (r && r.options) { options = r.options; label = bestText(options, w); }
          if (label) break;
        }
      }
      if (!label) throw new Error(`no option like "${w}" (has: ${options.slice(0, 6).join(" | ")})`);
      const r = await mainCall("select", { id, label }, 4000);
      if (!r || !(r.value || []).includes(label)) throw new Error(`could not choose "${label}"`);
      picked.push(label);
      if (!rs.multi) break;
    }
    return `chose "${picked.join(", ")}"`;
  }

  const SOURCE_QUESTION = /how (did|do|have) you.{0,35}(hear|find|learn|discover|come across)|where (did|do|have) you.{0,35}(hear|find|see|learn|discover)|(?:job|referral|application|candidate|recruitment|recruiting|hiring) source|^source\b|how were you referred|how .{0,25}(heard of|found|became aware)|referral channel/i;

  async function fillPrompt(el, wanted, noType) {             // Workday "prompt" (search + folders)
    const chosen = [];
    for (const w of wanted) {
      if (promptSelected(el).some((s) => matchScore(s, w) >= 65)) { chosen.push(w); continue; }
      let got = null;
      for (const term of [w, ...searchTerms(w).slice(1)]) {
        el.scrollIntoView({ block: "center" });
        markBefore(el);
        fireMouse(el);
        typeInto(el, term);
        await sleep(350); // allow Workday's controlled input and search debounce to settle
        key_(el, "Enter");
        await sleep(350);
        const committed = promptSelected(el).find((v) => matchScore(v, w) >= 65);
        if (committed) { got = committed; break; }
        await waitOptions(el, 3000);
        got = await chooseOption(el, w, 20);
        if (got) break;
      }
      if (!got) {                                           // browse: open the list, match at the top level ...
        await closeCombo(el);
        const top = (await openPromptList(el)).map(textOf);
        got = await chooseOption(el, w, 20);
        if (!got) {                                         // ... or inside each folder (Social Media › LinkedIn)
          await closeCombo(el);
          for (const folder of top) {
            const opts = await openPromptList(el);
            const f = opts.find((o) => textOf(o) === folder);
            if (!f) continue;
            fireMouse(f);
            await sleep(700);
            if (promptSelected(el).some((s) => s === folder)) {   // it was a plain item, not a folder: undo
              const rm = (fieldBox(el) || el.parentElement).querySelector('[data-automation-id="DELETE_charm"], [aria-label*="delete" i], [aria-label*="remove" i]');
              if (rm) { fireMouse(rm); await sleep(300); }
              continue;
            }
            const sub = visibleOptions(el).filter((o) => !top.includes(textOf(o)));
            const t = bestText(sub.map(textOf), w);
            if (t) {
              fireMouse(sub.find((o) => textOf(o) === t));
              got = t;
              break;
            }
            await closeCombo(el);
          }
        }
      }
      for (let depth = 0; got && depth < 3 && !promptSelected(el).length; depth++) {
        await sleep(400);                                   // a folder opened: pick inside it
        const sub = visibleOptions(el);
        if (!sub.length) break;
        const t = bestText(sub.map(textOf), w) || textOf(sub[0]);
        const o = sub.find((x) => textOf(x) === t);
        fireMouse(o);
        got = t;
      }
      if (!got) {
        const committed = promptSelected(el).find((v) => matchScore(v, w) >= 65);
        if (committed) got = committed;
      }
      if (!got && noType) { await closeCombo(el); throw new Error(`"${w}" is not in the list`); }
      if (!got) {                                           // nothing in the list: type it in
        await closeCombo(el);
        el.scrollIntoView({ block: "center" });
        typeInto(el, w);
        blurOut(el);
        chosen.push(`typed ${w}`);
        continue;
      }
      chosen.push(got);
    }
    await closeCombo(el);
    return `chose "${chosen.join(", ")}"`;
  }

  async function openPromptList(el) {                         // the prompt's top level, freshly opened
    el.scrollIntoView({ block: "center" });
    typeInto(el, "");
    markBefore(el);
    fireMouse(el);
    let opts = await waitOptions(el, 2000);
    if (!opts.length) { key_(el, "Enter"); opts = await waitOptions(el, 1500); }
    return opts;
  }

  async function fillButtonList(el, wanted) {                  // Workday "Select One" buttons
    if (matchScore(textOf(el), wanted) >= 85) return `kept "${textOf(el)}"`;
    el.scrollIntoView({ block: "center" });
    markBefore(el);
    fireMouse(el);
    await waitOptions(el, 2500);
    const t = await chooseOption(el, wanted, 60);
    if (!t) {
      await closeCombo(el, true);
      throw new Error(`option "${wanted}" not in the list`);
    }
    await sleep(200);
    return `chose "${t}"`;
  }

  async function fillCombo(id, el, value, fopts) {
    fopts = fopts || {};
    const wanted = (Array.isArray(value) ? value : [value]).map((v) => norm(v)).filter(Boolean);
    if (!wanted.length) return "nothing to choose";
    const ck = comboKind(el) || "combo";
    const rs = ck === "combo" ? await mainCall("info", { id }) : null;
    if (rs && rs.rs) return fillReactSelect(id, el, rs, wanted);
    if (ck === "prompt") {
      if (SOURCE_QUESTION.test(labelFor(el))) {
        // Source fields must actually commit a choice, not leave a search query behind.
        for (const source of ["LinkedIn", "Other"]) {
          try {
            const result = await fillPrompt(el, [source], true);
            if (promptSelected(el).some((v) => matchScore(v, source) >= 65)) return result;
          } catch (e) { /* try the next source */ }
        }
        throw new Error('Could not select LinkedIn or Other in Workday source field');
      }
      return fillPrompt(el, wanted, fopts.noType);
    }
    if (ck === "button") return fillButtonList(el, wanted[0]);
    const w = wanted[0];
    await openCombo(el);
    let t = await chooseOption(el, w, 40);
    if (!t && el.tagName === "INPUT" && !el.readOnly) {      // searchable: type, wait for results
      for (const term of searchTerms(w)) {
        typeInto(el, term.slice(0, 60));
        await waitOptions(el, 3500);
        await sleep(300);
        t = await chooseOption(el, w, 10);
        if (t) break;
      }
    }
    if (t) { blurOut(el); openedFrom = null; return `chose "${t}"`; }
    if (fopts.noType) { await closeCombo(el, true); throw new Error(`no option like "${w}"`); }
    await closeCombo(el, true);
    if (el.tagName === "INPUT" && !el.readOnly && el.value) { typeInto(el, ""); blurOut(el); }   // no half-typed text
    throw new Error(`no option like "${w}"`);
  }

  AB.fillField = async function (id, value) {
    // "LinkedIn || Other": pick the first that is in the list; type the first only when none is
    if (typeof value === "string" && value.includes(" || ")) {
      const field = root.document.querySelector(`[data-autobid-id="${id}"]`);
      if (field && comboKind(field) === "prompt" && SOURCE_QUESTION.test(labelFor(field))) {
        return fillCombo(id, field, "LinkedIn", { noType: true });
      }
      const alts = value.split(" || ").map(norm).filter(Boolean);
      let lastErr = null;
      for (const a of alts) {
        try {
          const r = await AB.fillField(id, a, { noType: true });
          if (!/^chose "typed /.test(r)) return r;
        } catch (e) { lastErr = e; }
      }
      try { return await AB.fillField(id, alts[0]); } catch (e) { throw lastErr || e; }
    }
    const fopts = arguments[2] || {};
    const doc = root.document;
    const els = Array.from(doc.querySelectorAll(`[data-autobid-id="${id}"]`));
    if (!els.length) throw new Error("field not found (page changed?)");
    const el = els[0];
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (el.dataset.autobidKind === "rich") {
      const text = Array.isArray(value) ? value.join(", ") : String(value);
      el.scrollIntoView({ block: "center" });
      el.focus();
      try { doc.execCommand("selectAll"); doc.execCommand("insertText", false, text); } catch (e) { /* below */ }
      if (norm(el.innerText) !== norm(text)) {
        el.textContent = text;
        el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
      }
      blurOut(el);
      return "typed";
    }
    if (el.dataset.autobidKind === "wddate") {
      const b = dateBits(Array.isArray(value) ? value[0] : value);
      if (!b) throw new Error(`"${value}" is not a date`);
      const want = els.map((s) => /Month/.test(s.dataset.automationId) ? b.m : /Day/.test(s.dataset.automationId) ? b.d : b.y);
      for (let i = 0; i < els.length; i++) {
        els[i].scrollIntoView({ block: "center" });
        fireMouse(els[i]);
        typeInto(els[i], want[i]);
        await sleep(120);
      }
      blurOut(els[els.length - 1]);
      await sleep(250);
      const got = els.map((s) => (s.value || s.getAttribute("aria-valuetext") || "").replace(/\D/g, ""));
      if (got.every((g, i) => g && +g === +want[i])) return "typed date";
      // the date boxes only listen to real key presses: Autobid types it with the keyboard
      els[0].scrollIntoView({ block: "center" });
      const r = els[0].getBoundingClientRect();
      return "KEYBOARD|" + JSON.stringify({ rect: { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth,
                                                  vh: window.innerHeight, dpr: window.devicePixelRatio || 1 },
                                          text: want.join("") });
    }
    if (el.dataset.autobidKind === "code") {
      const code = norm(value).replace(/\s+/g, "");
      els[0].scrollIntoView({ block: "center" });
      for (let i = 0; i < els.length; i++) {
        typeInto(els[i], code[i] || "");
        await sleep(60);
      }
      blurOut(els[els.length - 1]);
      return "typed code";
    }
    if (el.dataset.autobidKind === "buttons") {
      const wanted = Array.isArray(value) ? value : [value];
      const picks = wanted.map((w) => {
        const t = bestText(els.map((e) => e.dataset.autobidOpt), w);
        return t && els.find((e) => e.dataset.autobidOpt === t);
      }).filter(Boolean);
      if (!picks.length) throw new Error(`option "${wanted[0]}" not found`);
      for (const b of picks) {
        if (isOn(b)) continue;                                  // Ashby: clicking a chosen pill un-chooses it
        b.scrollIntoView({ block: "center" });
        fireMouse(b);
        for (let i = 0; i < 4 && !isOn(b); i++) await sleep(150);
        if (!isOn(b)) { b.click(); await sleep(300); }
      }
      return `clicked "${picks.map((b) => b.dataset.autobidOpt).join(", ")}"`;
    }
    if (type === "radio") {
      const t = bestText(els.map((e) => e.dataset.autobidOpt), value);
      const target = t && els.find((e) => e.dataset.autobidOpt === t);
      if (!target) throw new Error(`option "${value}" not found`);
      target.scrollIntoView({ block: "center" });
      if (!target.checked) (target.labels && target.labels[0] && !visible(target) ? target.labels[0] : target).click();
      for (let i = 0; i < 4 && !target.checked; i++) await sleep(120);      // React updates a moment later
      if (!target.checked) fireMouse(target.labels && target.labels[0] ? target.labels[0] : target);
      return `selected "${target.dataset.autobidOpt}"`;
    }
    if (type === "checkbox") {
      const flip = (e) => {
        const lab = e.labels && e.labels[0];
        (!visible(e) && lab ? lab : e).click();
      };
      if (els.length === 1 && !Array.isArray(value)) {
        const want = value === true || /^(true|yes|y|1|checked|agree|i agree)$/i.test(String(value));
        if (el.checked !== want) flip(el);
        return want ? "checked" : "unchecked";
      }
      const wanted = Array.isArray(value) ? value : [value];
      const on = new Set(wanted.map((w) => bestText(els.map((e) => e.dataset.autobidOpt), w)).filter(Boolean));
      for (const e of els) {
        if (e.checked !== on.has(e.dataset.autobidOpt)) flip(e);
      }
      return "checked " + Array.from(on).join(", ");
    }
    if (el.tagName === "SELECT") {
      const texts = Array.from(el.options).map((o) => norm(o.text));
      const wanted = Array.isArray(value) ? value : [value];
      if (el.multiple) {
        const picks = new Set(wanted.map((w) => bestText(texts, w)).filter(Boolean));
        Array.from(el.options).forEach((o) => { o.selected = picks.has(norm(o.text)); });
        el.dispatchEvent(new Event("change", { bubbles: true }));
        return "selected " + Array.from(picks).join(", ");
      }
      const t = bestText(texts.filter((x) => !PLACEHOLDER.test(x)), wanted[0]);
      if (!t) throw new Error(`option "${wanted[0]}" not in the list`);
      const opt = Array.from(el.options).find((o) => norm(o.text) === t);
      try { el.focus({ preventScroll: true }); } catch (e) { /* hidden */ }
      setNative(el, opt.value);
      opt.selected = true;
      blurOut(el);
      return `selected "${t}"`;
    }
    if (comboKind(el)) return fillCombo(id, el, value, fopts);
    if (el.tagName === "INPUT" && SOURCE_QUESTION.test(labelFor(el)) &&
        (/workday/i.test(location.hostname) || (root.AutobidSite && root.AutobidSite.site() === "workday") || el.closest('[data-automation-id^="formField"]'))) {
      typeInto(el, /other/i.test(String(value)) && !/linkedin/i.test(String(value)) ? "Other" : "LinkedIn");
      await sleep(350);
      key_(el, "Enter");
      await sleep(350);
      blurOut(el);
      return "typed and pressed Enter";
    }
    // text / textarea / email / tel / url / number / date
    if (type === "date") {
      const b = dateBits(value);
      if (b && b.d) value = `${b.y}-${b.m}-${b.d}`;
    }
    el.scrollIntoView({ block: "center" });
    typeInto(el, Array.isArray(value) ? value.join(", ") : value);
    blurOut(el);
    return "typed";
  };

  // ---------------------------------------------------------------- multi-page forms
  const NEXT_RX = /^(save (and|&) continue|save and next|next|next step|next page|continue|continue to next step|proceed)( ?[›>→])?$/i;
  const SUBMIT_RX = /\b(submit|apply|send application|finish|complete application)\b/i;

  function buttonText(b) {
    return norm(b.tagName === "INPUT" ? b.value : (textOf(b) || b.getAttribute("aria-label") || b.getAttribute("title") || ""));
  }

  AB.nextButton = function () {
    const doc = root.document;
    const btns = Array.from(doc.querySelectorAll('button, input[type="submit"], input[type="button"], a[role="button"], ' +
      '[data-automation-id="pageFooterNextButton"], [data-automation-id="bottom-navigation-next-button"]'))
      .filter((b) => visible(b) && !b.disabled && b.getAttribute("aria-disabled") !== "true");
    const next = btns.find((b) => /pageFooterNextButton|bottom-navigation-next-button/.test(b.getAttribute("data-automation-id") || "") &&
                                  !SUBMIT_RX.test(buttonText(b))) ||
                 btns.find((b) => NEXT_RX.test(buttonText(b)) && !SUBMIT_RX.test(buttonText(b)));
    const submit = btns.find((b) => SUBMIT_RX.test(buttonText(b)) && !NEXT_RX.test(buttonText(b)));
    return { next, submit };
  };

  AB.nextPage = async function () {
    const { next, submit } = AB.nextButton();
    if (!next) return { clicked: "", final: !!submit, submit: submit ? buttonText(submit) : "" };
    const label = buttonText(next);
    // Workday lays a transparent "click_filter" over its buttons: that is what takes the click
    const cf = next.parentElement && next.parentElement.querySelector('[data-automation-id="click_filter"]');
    const target = cf && visible(cf) ? cf : next;
    target.scrollIntoView({ block: "center" });
    fireMouse(target);                                        // the page may navigate right away
    return { clicked: label, final: false };
  };

  // Submit / Submit application / Submit Application → / Send application / Apply ... (Workday's footer button
  // says "Submit" on Review). Footers count too: many forms keep their Submit button in a <footer>.
  const SUBMIT_EXACT = /^(submit|submit (my |your |the |this |job )?application|submit (now|form|and finish|& finish)|apply|apply now|submit and apply|send|send( my| the)? application|finish( and submit| & submit)?|complete( my)?( application)?|review (and|&) submit|confirm (and|&) submit|submit (my )?(candidacy|profile)|i'?m done)$/i;
  const NOT_SUBMIT = /with (linkedin|indeed|google|seek|resume|cv)|linkedin|indeed|sign ?in|log ?in|save (as )?draft|feedback|newsletter|subscribe|search|filter|cookie|similar jobs|alert/i;
  function bareText(b) {                                       // "Submit Application →" -> "submit application"
    return buttonText(b).replace(/^[^a-z0-9]+|[^a-z0-9)]+$/gi, "").replace(/\s+/g, " ").trim();
  }
  AB.submitButton = function () {
    const doc = root.document;
    const btns = Array.from(doc.querySelectorAll('button, input[type="submit"], input[type="button"], a, ' +
      '[role="button"], [data-automation-id="pageFooterNextButton"]'))
      .filter((b) => visible(b) && !b.disabled && b.getAttribute("aria-disabled") !== "true" &&
                     !b.closest("header, nav, [role=navigation], [role=banner]"));
    const t = (b) => bareText(b);
    const ok = (b) => !NOT_SUBMIT.test(t(b));
    const inForm = (b) => !!(b.closest("form") || (b.getAttribute("type") || "").toLowerCase() === "submit");
    const last = (list) => list.length ? list[list.length - 1] : null;   // the final button sits at the end
    const exact = btns.filter((b) => SUBMIT_EXACT.test(t(b)) && ok(b) &&
                                     !(b.tagName === "A" && /^apply( now)?$/i.test(t(b)) && !inForm(b)));
    const strong = exact.filter((b) => /submit/i.test(t(b)));
    return last(strong.filter(inForm)) || last(strong) || last(exact.filter(inForm)) || last(exact) ||
           last(btns.filter((b) => /\bsubmit\b/i.test(t(b)) && t(b).length < 40 && ok(b) && !b.closest("footer:not([data-automation-id])"))) ||
           last(btns.filter((b) => (b.getAttribute("type") || "").toLowerCase() === "submit" && b.closest("form") &&
                                   /apply|send|submit|finish|complete/i.test(t(b)) && ok(b))) || null;
  };

  AB.submitPage = async function () {
    const b = AB.submitButton();
    if (!b) return { clicked: "" };
    const label = buttonText(b);
    const cf = b.parentElement && b.parentElement.querySelector('[data-automation-id="click_filter"]');
    const target = cf && visible(cf) ? cf : b;
    target.scrollIntoView({ block: "center" });
    const r = target.getBoundingClientRect();
    const rect = { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth, vh: window.innerHeight,
                   dpr: window.devicePixelRatio || 1 };
    fireMouse(target);
    return { clicked: label, rect };
  };

  const DONE_RX = /(thank(s| you) for (applying|apply|your application|your interest|submitting|your submission)|thank you[.!]? your application|application (is )?complete|you have (successfully )?completed (the|your) application|your submission (has been|was) received|application (has been |was |is )?(successfully )?(submitted|received|sent|complete)|we('ve| have) received your application|successfully (submitted|applied)|you('ve| have) (successfully )?applied|your application (is|has been) (in|submitted|received)|congratulations.{0,40}(submitted|applied|application))/i;
  AB.submitted = function () {
    const t = norm(root.document.body ? root.document.body.innerText : "").slice(0, 30000);
    return DONE_RX.test(t);
  };

  // ---------------------------------------------------------------- resume
  // Detect a visible Attach control even when the file input is not yet in the DOM.
  AB.findAttachButton = function () {
    const candidates = Array.from(root.document.querySelectorAll('button, [role="button"], input[type="button"], label, a'))
      .filter((b) => visible(b) && !b.disabled && b.getAttribute("aria-disabled") !== "true" &&
        /^(attach(?: files?)?|attach (?:your )?(?:resume|cv)|upload (?:your )?(?:resume|cv))$/i.test(buttonText(b)));
    const ranked = candidates.map((b) => {
      const own = buttonText(b);
      if (RESUME.test(own)) return { b, score: 3 };
      for (let a = b.parentElement, d = 0; a && a !== root.document.body && d < 4; a = a.parentElement, d++) {
        const t = textOf(a);
        if (COVER.test(t)) return { b, score: -1 };
        if (RESUME.test(t)) return { b, score: 2 };
      }
      return { b, score: 1 };
    }).filter((x) => x.score > 0).sort((a, b) => b.score - a.score);
    if (!ranked.length || (ranked[1] && ranked[1].score === ranked[0].score)) return null;
    if (ranked[0].score === 1 && COVER.test(textOf(root.document.body))) return null;
    return ranked[0].b;
  };

  AB.findResumeInput = function () {
    const inputs = Array.from(root.document.querySelectorAll('input[type="file"]'));
    const scored = inputs.map((i) => {
      const own = [labelFor(i), i.name, i.id, i.getAttribute("aria-label") || "", i.getAttribute("data-automation-id") || ""].join(" ");
      let ctx = own;
      for (let a = i.parentElement, d = 0; a && d < 4; a = a.parentElement, d++) ctx += " " + textOf(a).slice(0, 200);
      if (COVER.test(own) || (!RESUME.test(own) && COVER.test(ctx) && !RESUME.test(ctx))) return { i, score: -1 };
      let score = (RESUME.test(own) ? 3 : 0) + (RESUME.test(ctx) ? 2 : 0) + (/pdf/i.test(i.accept || "") ? 0.5 : 0);
      // Ashby / Lever "Autofill from resume" boxes only parse the file - not the application's resume
      if (i.closest('[class*="autofill" i]') || /autofill|parse your|import from/i.test(own)) score -= 5;
      if (/file-upload-input-ref|resume|\bcv\b/i.test([i.id, i.name, i.getAttribute("data-automation-id") || ""].join(" "))) score += 1;
      return { i, score };
    }).filter((x) => x.score >= 0).sort((a, b) => b.score - a.score);
    if (scored.length && (scored[0].score >= 2 || scored.length === 1)) return scored[0].i;
    return null;
  };

  AB.attachResume = async function (b64, name, mime) {
    const input = AB.findResumeInput();
    if (!input) throw new Error("no resume / CV file field on this page");
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const file = new File([bytes], name, { type: mime || "application/pdf" });
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    for (let i = 0; i < 24; i++) {                         // wait until the page shows the file name
      await sleep(250);
      const stem = name.replace(/\.[^.]+$/, "").toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 12);
      const page = (root.document.body.innerText || "").toLowerCase().replace(/[^a-z0-9]/g, "");
      if (stem && page.includes(stem)) return { attached: true, shown: true };
    }
    return { attached: input.files.length > 0, shown: false };
  };

  AB._test = { matchScore, bestText, wantedTokens };
  AB.fire = fireMouse;
  AB.type = typeInto;
  AB.visible = visible;
  AB.labelFor = labelFor;
  root.AutobidForm = AB;
})(typeof window !== "undefined" ? window : globalThis);
