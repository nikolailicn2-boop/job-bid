// Autobid Fill - relays between the page scripts and the Autobid desktop app (127.0.0.1:47821),
// and opens / closes / switches tabs for the Jobright job hunt.
const BASE = "http://127.0.0.1:47821";

function tabInfo(sender) {
  const tab = sender.tab || {};
  return { tab_title: tab.title || "", tab_active: !!tab.active, frame_id: sender.frameId || 0,
           tab_id: tab.id == null ? "" : String(tab.id), window_id: tab.windowId == null ? "" : String(tab.windowId),
           opener_id: tab.openerTabId == null ? "" : String(tab.openerTabId) };
}

async function tabOp(msg, sender) {
  const me = sender.tab || {};
  const id = msg.tab_id ? Number(msg.tab_id) : me.id;
  if (msg.op === "open") {                 // a new tab in the same window as the asking tab
    const t = await chrome.tabs.create({ windowId: me.windowId, url: msg.url, active: msg.active !== false });
    return { tab_id: String(t.id), window_id: String(t.windowId) };
  }
  if (msg.op === "close") {                // answer first, close a moment later (the answer must get out)
    setTimeout(() => chrome.tabs.remove(id).catch(() => {}), 400);
    return { closing: String(id) };
  }
  if (msg.op === "activate") { await chrome.tabs.update(id, { active: true }); return { active: String(id) }; }
  if (msg.op === "reload") { await chrome.tabs.reload(id); return { reloaded: String(id) }; }
  if (msg.op === "go") { await chrome.tabs.update(id, { url: msg.url, active: true }); return { went: String(id) }; }
  if (msg.op === "exists") {
    try { const t = await chrome.tabs.get(id); return { exists: true, window_id: String(t.windowId), active: !!t.active }; }
    catch (e) { return { exists: false }; }
  }
  return { error: "unknown tab op " + msg.op };
}

// ---- real input through Chrome's debugger: the page gets genuine clicks / key presses, the pointer does not move
const attached = new Map();                       // tabId -> detach timer
chrome.debugger.onDetach.addListener((src) => { if (src.tabId != null) attached.delete(src.tabId); });
async function attach(tabId) {
  if (!attached.has(tabId)) {
    try { await chrome.debugger.attach({ tabId }, "1.3"); }
    catch (e) { if (!/already attached/i.test(String(e && e.message))) throw e; }
  }
  clearTimeout(attached.get(tabId));
  attached.set(tabId, setTimeout(() => { chrome.debugger.detach({ tabId }).catch(() => {}); attached.delete(tabId); }, 20000));
}
const cdp = (tabId, method, params) => chrome.debugger.sendCommand({ tabId }, method, params || {});
const KEYS = { Enter: 13, Tab: 9, Backspace: 8, Escape: 27, Delete: 46, ArrowDown: 40, ArrowUp: 38, ArrowLeft: 37,
               ArrowRight: 39, Home: 36, End: 35 };
async function realInput(tabId, msg) {
  await attach(tabId);
  const pause = (ms) => new Promise((r) => setTimeout(r, ms));
  if (msg.click) {
    const p = { x: Math.round(msg.x), y: Math.round(msg.y), button: "left", clickCount: 1 };
    await cdp(tabId, "Input.dispatchMouseEvent", { type: "mouseMoved", x: p.x, y: p.y });
    await cdp(tabId, "Input.dispatchMouseEvent", { ...p, type: "mousePressed" });
    await cdp(tabId, "Input.dispatchMouseEvent", { ...p, type: "mouseReleased" });
    await pause(250);
  }
  for (const ch of String(msg.text || "")) {         // one key at a time, like typing
    const digit = /\d/.test(ch);
    const code = digit ? "Digit" + ch : /[a-z]/i.test(ch) ? "Key" + ch.toUpperCase() : "";
    const vk = digit ? ch.charCodeAt(0) : /[a-z]/i.test(ch) ? ch.toUpperCase().charCodeAt(0) : 0;
    await cdp(tabId, "Input.dispatchKeyEvent", { type: "keyDown", key: ch, code, text: ch, unmodifiedText: ch,
                                                 windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
    await cdp(tabId, "Input.dispatchKeyEvent", { type: "keyUp", key: ch, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
    await pause(70);
  }
  for (const k of msg.keys || []) {
    const vk = KEYS[k] || 0;
    await cdp(tabId, "Input.dispatchKeyEvent", { type: "rawKeyDown", key: k, code: k, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
    if (k === "Enter") await cdp(tabId, "Input.dispatchKeyEvent", { type: "char", key: k, text: "\r", windowsVirtualKeyCode: 13 });
    await cdp(tabId, "Input.dispatchKeyEvent", { type: "keyUp", key: k, code: k, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
    await pause(80);
  }
  return { ok: true };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const info = tabInfo(sender);
  if (msg.type === "poll") {
    const q = new URLSearchParams({ token: msg.token, url: msg.url || "", ...info, tab_active: info.tab_active ? "1" : "0",
                                    v: msg.v || "" });
    fetch(`${BASE}/command?${q}`).then((r) => r.json()).then(sendResponse).catch(() => sendResponse(null));
    return true;
  }
  if (msg.type === "post") {
    fetch(BASE + msg.path, { method: "POST", headers: { "Content-Type": "application/json" },
                             body: JSON.stringify({ ...msg.body, ...info, tab_active: info.tab_active }) })
      .then((r) => r.json()).then(sendResponse).catch(() => sendResponse(null));
    return true;
  }
  if (msg.type === "real") {
    if (!sender.tab) { sendResponse({ error: "no tab" }); return false; }
    realInput(sender.tab.id, msg).then(sendResponse).catch((e) => sendResponse({ error: String(e && e.message || e) }));
    return true;
  }
  if (msg.type === "tab") {
    tabOp(msg, sender).then(sendResponse).catch((e) => sendResponse({ error: String(e && e.message || e) }));
    return true;
  }
  return false;
});
