// Autobid Fill - ChatGPT (chatgpt.com / chat.openai.com): write the prompt into the message box, press Send,
// tell whether ChatGPT is still writing, and read the LATEST answer - no mouse, no clipboard, no screenshots.
(function () {
  "use strict";
  const isGpt = () => /(^|\.)(chatgpt\.com|chat\.openai\.com)$/i.test(location.hostname);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const vis = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function composer() {
    const c = ["#prompt-textarea", 'div[contenteditable="true"].ProseMirror', 'textarea[name="prompt-textarea"]',
               'form div[contenteditable="true"]', "form textarea"];
    for (const s of c) { const el = $$(s).find(vis); if (el) return el; }
    return null;
  }
  const composerText = (el) => !el ? "" : (el.tagName === "TEXTAREA" ? el.value : el.innerText || "").trim();
  function sendButton() {
    return $$('[data-testid="send-button"], #composer-submit-button, button[aria-label*="Send" i]')
      .find((b) => vis(b) && !/stop/i.test(b.getAttribute("aria-label") || "")) || null;
  }
  function stopButton() {
    return $$('[data-testid="stop-button"], button[aria-label*="Stop" i], [data-testid*="stop" i]').find(vis) || null;
  }
  const streaming = () => !!document.querySelector(".result-streaming, [data-is-streaming=true], .streaming-animation");
  const roleNodes = (role) => {
    const selectors = [`[data-message-author-role="${role}"]`, `[data-author-role="${role}"]`,
      `[data-message-role="${role}"]`, `[data-turn="${role}"]`, `[data-role="${role}"]`];
    for (const selector of selectors) {
      const nodes = $$(selector).filter(vis);
      if (nodes.length) return nodes.filter(n => !nodes.some(other => other !== n && other.contains(n)));
    }
    return [];
  };
  const answers = () => roleNodes("assistant");
  const userTurns = () => roleNodes("user");
  // On newer interfaces role attributes may be absent. Snapshot answer-like blocks BEFORE
  // sending, then accept only new content, never the prompt or earlier code blocks.
  let baseline = null, submittedPrompt = "", requestActive = false;
  const readText = el => (el.innerText || el.textContent || "").trim();
  const normalize = t => t.replace(/\s+/g, " ").trim();
  function candidates() {
    const box = composer();
    const selectors = 'pre, [data-language="json" i], [data-testid*="code-block" i], .markdown, .prose, [class*="markdown" i]';
    return $$(selectors).filter(el => vis(el) && !el.closest('form, nav, aside, header, footer, [contenteditable="true"], [data-message-author-role="user"], [data-turn="user"], [data-role="user"]') && !(box && (box.contains(el) || el.contains(box))))
      .map(el => ({el, text: readText(el.querySelector('pre code, code') || el)}))
      .filter(x => x.text && /[\[{]/.test(x.text));
  }
  function markRequest() {
    submittedPrompt = normalize(composerText(composer()));
    const items = candidates();
    baseline = new Set(items.map(x => normalize(x.text)));
    requestActive = true;
  }
  function fallbackAnswer() {
    if (!requestActive || !baseline) return null;
    const items = candidates().filter(x => {
      const t = normalize(x.text);
      return !baseline.has(t) && !(submittedPrompt && (submittedPrompt.includes(t) || t.includes(submittedPrompt.slice(0, 100))));
    });
    if (!items.length) return null;
    // Prefer actual code blocks over wrapper markdown; newest candidate wins.
    const code = items.filter(x => x.el.matches('pre, [data-language="json" i]') || x.el.querySelector('pre, code'));
    const chosen = (code.length ? code : items).at(-1);
    return {text: chosen.text, code: [chosen.text], count: items.length, afterUser: false,
      lastId: "fallback", users: userTurns().length, freshFallback: true, detection: "new-content"};
  }

  const after = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);   // b after a
  // the answer to OUR message: the assistant text after the LAST user message (long chats drop old messages
  // from the page, so counting messages is not reliable)
  function lastAnswer() {
    const all = answers();
    const users = userTurns();
    const u = users[users.length - 1];
    const mine = u ? all.filter((a) => after(u, a)) : all;
    const el = mine[mine.length - 1] || null;
    const last = all[all.length - 1];
    const id = last ? (last.getAttribute("data-message-id") || (last.closest("[data-message-id]") || {}).getAttribute?.("data-message-id") || "") : "";
    if (!el || !u) { const fallback = fallbackAnswer(); if (fallback) return fallback; }
    if (!el) return { count: all.length, text: "", code: [], afterUser: false, lastId: id, users: users.length };
    const code = $$("pre", el).map((p) => (p.querySelector("code") || p).innerText || "").filter((t) => t.trim());
    const text = mine.map((m) => (m.innerText || "").trim()).join("\n").trim();
    return { count: all.length, text, code, afterUser: !!u, lastId: id, users: users.length, detection: "role" };
  }

  function state() {
    const box = composer();
    const send = sendButton();
    const a = lastAnswer();
    const userText = (() => { const us = userTurns(); const u = us[us.length - 1]; return u ? (u.innerText || "").trim() : ""; })();
    const err = $$('[role="alert"], .text-token-text-error, [class*="error" i]').filter(vis)
      .map((e) => (e.innerText || "").trim()).find((t) => /something went wrong|error|network|too many requests|limit/i.test(t)) || "";
    return { ok: true, ready: !!box, typed: composerText(box).length, canSend: !!(send && !send.disabled),
             generating: !!stopButton() || streaming(), answers: a.count, users: userTurns().length, answerChars: a.text.length,
             afterUser: a.afterUser, freshFallback: !!a.freshFallback, detection: a.detection || "none", lastId: a.lastId, lastUser: userText.slice(0, 60), lastUserChars: userText.length,
             error: err.slice(0, 200), signedOut: !box && /log in|sign up/i.test(document.body.innerText.slice(0, 3000)) };
  }

  // write the whole prompt into the message box (it is emptied first)
  async function put(text) {
    const box = composer();
    if (!box) throw new Error("no ChatGPT message box on this page (signed in? a chat open?)");
    box.focus();
    if (box.tagName === "TEXTAREA") {
      const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      set.call(box, text);
      box.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      // a paste, like Ctrl+V (ChatGPT's editor turns it into proper lines); typed text if the editor ignores it
      document.execCommand("selectAll", false, null);
      document.execCommand("delete", false, null);
      const dt = new DataTransfer();
      dt.setData("text/plain", text);
      box.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      await sleep(400);
      if (composerText(box).length < Math.min(text.trim().length, 200) * 0.9) {
        document.execCommand("selectAll", false, null);
        document.execCommand("delete", false, null);
        document.execCommand("insertText", false, text);
      }
    }
    for (let i = 0; i < 25; i++) {                   // wait until it shows (long prompts take a moment)
      await sleep(200);
      if (composerText(box).length >= Math.min(text.trim().length, 200) * 0.9) break;
    }
    return { typed: composerText(box).length, want: text.length };
  }

  // press Send (waits until it is enabled); returns once ChatGPT took the message
  async function send() {
    const before = userTurns().length;
    markRequest();
    for (let i = 0; i < 100; i++) {                  // up to 20 s: big prompts are uploaded first
      const b = sendButton();
      if (b && !b.disabled && b.getAttribute("aria-disabled") !== "true") {
        b.click();
        for (let k = 0; k < 25; k++) {
          await sleep(200);
          if (userTurns().length > before || stopButton() || !composerText(composer())) {
            return { sent: true, users: userTurns().length };
          }
        }
      }
      await sleep(200);
    }
    // the button never worked: Enter in the message box sends too
    const box = composer();
    if (box) {
      box.focus();
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      await sleep(1500);
      if (userTurns().length > before || stopButton()) return { sent: true, users: userTurns().length };
    }
    return { sent: false, error: "the Send button did not send the message" };
  }

  window.AutobidGPT = { isGpt, state, put, send, answer: lastAnswer };
})();
