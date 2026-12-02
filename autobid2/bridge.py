"""Local link between Autobid and the "Autobid Fill" Chrome extension (http://127.0.0.1:47821).

The extension's page scripts poll  GET /command  about once a second (through the extension's
background worker, which adds the tab title / active flag). Autobid puts one command at a time
here (scan / fill / attach); the page scripts run it and POST /result. Only frames of the ACTIVE
tab of the targeted Chrome window receive a command, so other tabs and windows are never touched.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

PORT = 47821


def _norm_title(t: str) -> str:
    t = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", t or "")        # zero-width characters
    return re.sub(r"\s+", " ", t).strip().lower()


def title_matches(window_title: str, tab_title: str) -> bool:
    """Is this tab the one the window shows? Chrome's window title is "<tab title> - Google Chrome"
    (or "- Profile 1 - Google Chrome", "- Microsoft Edge" ...); spacing and invisible characters vary."""
    w, t = _norm_title(window_title), _norm_title(tab_title)
    if not t or not w:
        return False
    if w.startswith(t):
        return True
    return len(t) >= 12 and (t[:60] in w or w.split(" - ")[0][:60] == t[:60])


class Bridge:
    def __init__(self, port: int = PORT):
        self.port = port
        self.cv = threading.Condition()
        self.cmd: Optional[dict] = None
        self.cmd_filter: dict = {}
        self.results: dict[str, list[dict]] = {}
        self.last_poll = 0.0
        self.frames: dict[str, dict] = {}          # token -> latest poll info
        self.server: Optional[ThreadingHTTPServer] = None
        self.error = ""
        self.send_lock = threading.Lock()           # one command at a time (Email tab vs. a run)

    # ------------------------------------------------------------------ server
    def start(self) -> bool:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):            # keep the console quiet
                pass

            def _send(self, obj, code=200):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()

            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path == "/ping":
                    return self._send({"ok": True, "app": "autobid"})
                if u.path == "/command":
                    return self._send(bridge._on_poll(q))
                self._send({"error": "not found"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._send({"error": "bad json"}, 400)
                if urlparse(self.path).path == "/result":
                    bridge._on_result(data)
                    return self._send({"ok": True})
                self._send({"error": "not found"}, 404)

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError as e:
            self.error = f"port {self.port} is busy ({e}) - is Autobid already running?"
            return False
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()

    # ---------------------------------------------------------------- handlers
    def _matches(self, q: dict) -> bool:
        f = self.cmd_filter
        if f.get("url_re") and not re.search(f["url_re"], q.get("url") or "", re.I):
            return False
        if f.get("target"):
            return q.get("token") == f["target"]
        title = f.get("window_title") or ""
        if title:
            return q.get("tab_active") == "1" and title_matches(title, q.get("tab_title") or "")
        return True

    def _on_poll(self, q: dict) -> dict:
        with self.cv:
            self.last_poll = time.time()
            if q.get("token"):
                self.frames[q["token"]] = {**q, "seen": self.last_poll}
            cmd = self.cmd
            if cmd and time.time() < cmd["_expires"] and self._matches(q):
                return {k: v for k, v in cmd.items() if not k.startswith("_")}
            return {}

    def _on_result(self, data: dict):
        with self.cv:
            self.last_poll = time.time()                # an answer is a sign of life too (long commands)
            self.results.setdefault(data.get("cmd_id", ""), []).append(data)
            self.cv.notify_all()

    # ------------------------------------------------------------------ public
    def connected(self, within: float = 5.0) -> bool:
        return time.time() - self.last_poll < within

    def live_frames(self, within: float = 8.0) -> list[dict]:
        """Frames that polled lately: token, url, tab_id, window_id, opener_id, tab_active, frame_id."""
        now = time.time()
        with self.cv:
            return [dict(f) for f in self.frames.values() if now - f.get("seen", 0) < within]

    def send(self, action: str, window_title: str = "", target: str = "", timeout: float = 30.0,
             settle: float = 2.0, expect: int = 1, check=None, url_re: str = "", **payload) -> list[dict]:
        """Send one command and collect the replies (one per frame that answered).

        Returns when `expect` replies arrived (targeted commands) or, for broadcast commands,
        `settle` seconds after the first reply; or at `timeout`."""
        cid = uuid.uuid4().hex
        with self.send_lock, self.cv:
            self.cmd = {"id": cid, "action": action, "target": target or None, **payload,
                        "_expires": time.time() + timeout}
            self.cmd_filter = {"target": target, "window_title": window_title, "url_re": url_re}
            end = time.time() + timeout
            first = None
            try:
                while True:
                    if check:
                        check()                        # lets the caller abort (Stop button)
                    got = self.results.get(cid, [])
                    now = time.time()
                    if got and first is None:
                        first = now
                    if target and len(got) >= expect:
                        break
                    if not target and first is not None and now - first >= settle:
                        break
                    if now >= end:
                        break
                    self.cv.wait(timeout=0.2)
            finally:
                self.cmd = None                        # withdrawn: no frame may run it later
            return list(self.results.pop(cid, []))
