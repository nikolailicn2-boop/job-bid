// Autobid Fill - reads Outlook on the web (outlook.live.com / outlook.office.com) for verification codes.
// Runs only in the top frame of an Outlook tab, only when the Autobid app asks ("mail" command).
(function () {
  "use strict";
  const OUTLOOK_HOST = /^outlook\.(live|office|office365)\.com$/i;
  const KEYWORD = /(verif|security code|confirmation code|one[- ]?time|passcode|\botp\b|\bpin\b|\bcode\b|confirm|activat|validat|candidate account|create (your )?account|account (created|registration)|complete your registration|welcome to|sign[- ]?in link|log[- ]?in link|magic link|email address)/i;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => String(s || "").replace(/\s+/g, " ").trim();

  function visible(el) {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function fireMouse(el) {
    const r = el.getBoundingClientRect();
    const o = { bubbles: true, cancelable: true, view: window, clientX: r.left + 5, clientY: r.top + r.height / 2, button: 0 };
    for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      el.dispatchEvent(t.startsWith("pointer") ? new PointerEvent(t, { ...o, pointerType: "mouse", isPrimary: true })
                                               : new MouseEvent(t, o));
    }
  }

  async function waitFor(fn, ms) {
    const end = Date.now() + ms;
    for (;;) {
      const v = fn();
      if (v) return v;
      if (Date.now() > end) return null;
      await sleep(150);
    }
  }

  // ------------------------------------------------------------------ folders
  const FOLDER_RX = { inbox: /^inbox\b/i, junkemail: /^(junk( e-?mail)?|spam)\b/i };

  function folderNode(folder) {
    const rx = FOLDER_RX[folder];
    const items = Array.from(document.querySelectorAll('[role="treeitem"]')).filter(visible);
    return items.find((el) => rx.test(norm(el.getAttribute("title") || "")) ||
                              rx.test(norm(el.getAttribute("data-folder-name") || "")) ||
                              rx.test(norm(el.textContent)));
  }

  function currentFolder() {
    const sel = Array.from(document.querySelectorAll('[role="treeitem"][aria-selected="true"]')).filter(visible)[0];
    const t = sel ? norm(sel.getAttribute("title") || sel.textContent) : "";
    if (FOLDER_RX.junkemail.test(t) || /\/junkemail/i.test(location.pathname)) return "junkemail";
    if (FOLDER_RX.inbox.test(t) || /\/inbox/i.test(location.pathname)) return "inbox";
    return "";
  }

  function rows() {
    const box = Array.from(document.querySelectorAll('[role="listbox"]')).filter(visible)
      .sort((a, b) => b.querySelectorAll('[role="option"]').length - a.querySelectorAll('[role="option"]').length)[0];
    return box ? Array.from(box.querySelectorAll('[role="option"]')).filter(visible) : [];
  }

  function signature() {
    return rows().slice(0, 3).map((r) => norm(r.getAttribute("aria-label") || r.textContent).slice(0, 60)).join("|");
  }

  async function openFolder(folder) {
    if (currentFolder() === folder && rows().length) return true;
    const node = folderNode(folder);
    if (!node) return false;
    const before = signature();
    node.scrollIntoView({ block: "center" });
    fireMouse(node);
    await waitFor(() => currentFolder() === folder || signature() !== before, 6000);
    await sleep(800);
    return true;
  }

  // ------------------------------------------------------------------ dates
  function parseWhen(row) {
    for (const el of [row, ...row.querySelectorAll("[title], time, [datetime]")]) {
      for (const v of [el.getAttribute("datetime"), el.getAttribute("title")]) {
        if (v && /\d{1,4}[\/.-]\d{1,2}[\/.-]\d{1,4}.*\d{1,2}:\d{2}/.test(v)) {
          const d = new Date(v.replace(/^[A-Za-z]{2,4},?\s+/, ""));
          if (!isNaN(d)) return d;
        }
      }
    }
    // the row's time cell: "7:24 AM" / "07:24" (today), "Tue 3:12 PM" / "Yesterday" / "11/20/2026" (older)
    const leaves = Array.from(row.querySelectorAll("*")).filter((e) => !e.children.length);
    for (const e of leaves) {
      const t = norm(e.textContent);
      const m = t.match(/^(\d{1,2}):(\d{2})(?:\s*([AP]M))?$/i);
      if (!m) continue;
      let h = +m[1];
      if (m[3]) h = (h % 12) + (/pm/i.test(m[3]) ? 12 : 0);
      const d = new Date();
      d.setHours(h, +m[2], 0, 0);
      if (d - Date.now() > 5 * 60 * 1000) d.setDate(d.getDate() - 1);
      return d;
    }
    return null;                                             // older than today: unknown
  }

  // ------------------------------------------------------------------ reading
  function bodyEl() {
    const c = document.querySelectorAll('[aria-label="Message body"], [aria-label="Message Body"], ' +
                                        '[role="document"][aria-label*="essage"], #UniqueMessageBody, .rps_body');
    return Array.from(c).filter(visible).pop() || null;
  }

  function subjectOf(row) {
    const s = row.querySelector('[title][class*="ubject"], span[id*="subject"], [data-testid*="ubject"]');
    return s ? norm(s.getAttribute("title") || s.textContent) : "";
  }

  // Inbox of personal Outlook: "Focused" and "Other" tabs - verification mails often land in "Other"
  function pivot(rx) {
    return Array.from(document.querySelectorAll('[role="tab"], button[name], [role="tablist"] button')).filter(visible)
      .find((b) => rx.test(norm(b.getAttribute("name") || b.textContent)));
  }
  async function showPivot(rx) {
    const b = pivot(rx);
    if (!b) return false;
    if (b.getAttribute("aria-selected") === "true") return true;
    const before = signature();
    fireMouse(b);
    await waitFor(() => signature() !== before || b.getAttribute("aria-selected") === "true", 4000);
    await sleep(600);
    return true;
  }

  // reading pane off: the mail opens instead of the list - go back to the list
  async function backToList() {
    if (rows().length) return;
    const back = Array.from(document.querySelectorAll('button[aria-label], [role="button"][aria-label]')).filter(visible)
      .find((b) => /^(back|close|go back)\b/i.test(b.getAttribute("aria-label")));
    if (back) fireMouse(back); else history.back();
    await waitFor(() => rows().length > 0, 5000);
    await sleep(400);
  }

  async function readFolder(folder, max, openMax, since) {
    if (!(await openFolder(folder))) return { folder, error: `folder "${folder}" not found` };
    if (folder === "inbox" && pivot(/^other$/i)) {           // Focused + Other
      await showPivot(/^focused$/i);
      const a = await readRows(folder, max, openMax, since);
      await showPivot(/^other$/i);
      const b = await readRows(folder, max, openMax, since);
      await showPivot(/^focused$/i);
      return { folder, mails: a.concat(b) };
    }
    return { folder, mails: await readRows(folder, max, openMax, since) };
  }

  async function readRows(folder, max, openMax, since) {
    const out = [];
    let opened = 0;
    // newest first, whatever order the list shows (sorting, pinned mails, conversations)
    const list = rows().slice(0, max).map((r, n) => {
      const w = parseWhen(r);
      return { key: norm(r.getAttribute("aria-label") || r.textContent).slice(0, 200), n, t: w ? w.getTime() : 0 };
    }).sort((a, b) => b.t - a.t || a.n - b.n);
    for (let n = 0; n < list.length; n++) {
      const row = rows().find((r) => norm(r.getAttribute("aria-label") || r.textContent).slice(0, 200) === list[n].key) || rows()[list[n].n];
      if (!row) break;
      const label = norm(row.getAttribute("aria-label") || "");
      const text = norm(row.innerText || row.textContent);
      const when = parseWhen(row);
      const mail = { folder: folder === "junkemail" ? "Junk" : "Inbox", subject: subjectOf(row),
                     preview: (label || text).slice(0, 400), body: "", received: when ? when.toISOString() : "",
                     today: !!when };
      // open recent mails that look like verification emails to read the whole text
      const fresh = when && (since ? when - since > -2 * 60 * 1000 : Date.now() - when < 6 * 3600 * 1000);
      if (opened < openMax && fresh && KEYWORD.test(label + " " + text)) {
        const before = bodyEl();
        const beforeText = before ? before.innerText : "";
        const selected = row.getAttribute("aria-selected") === "true";
        let b = null;
        if (selected && before) b = before;              // already open: clicking it again changes nothing
        else {
          row.scrollIntoView({ block: "center" });
          fireMouse(row);
          b = await waitFor(() => { const e = bodyEl(); return e && e.innerText !== beforeText ? e : null; }, 6000);
        }
        if (b) {
          const links = Array.from(b.querySelectorAll("a[href]")).map((x) => x.href).filter((h) => /^https?:/i.test(h));
          mail.body = b.innerText.slice(0, 8000) + (links.length ? "\n\nLinks:\n" + links.slice(0, 30).join("\n") : "");
          opened += 1;
        }
        await sleep(300);
        await backToList();
      }
      out.push(mail);
    }
    return out;
  }

  async function readMail(cmd) {
    if (!OUTLOOK_HOST.test(location.hostname) || window !== window.top) return null;
    if (!rows().length && !folderNode("inbox")) return { error: "Outlook is not signed in or still loading" };
    const result = { account: document.title, folders: [] };
    for (const f of cmd.folders || ["inbox", "junkemail"]) {
      const since = cmd.since ? new Date(cmd.since) : null;
      result.folders.push(await readFolder(f, cmd.max || 15, cmd.open || 6, since && !isNaN(since) ? since : null));
    }
    if ((cmd.folders || []).length !== 1) await openFolder("inbox");   // leave Outlook on the Inbox
    return result;
  }

  window.AutobidMail = { readMail, parseWhen, isOutlook: () => OUTLOOK_HOST.test(location.hostname) };
})();
