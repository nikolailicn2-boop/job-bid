"""The run: job description -> ChatGPT chat box -> Alt+Q (Blake). Runs in a worker thread.

emit(kind, **data):
    step   key, status (running|done|failed|skipped), detail, elapsed
    log    msg, level (info|ok|warn|error)
    jd     text, info           - the extracted job description
    prompt text, profile        - what was pasted into ChatGPT
    done   result (dict)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
import traceback
import uuid
from dataclasses import replace
from typing import Callable, Optional

import numpy as np  # noqa: F811
import pyautogui
import pyperclip
from PIL import Image, ImageDraw, ImageGrab

from . import ocr, uia
from . import winapi as W
from .attach_logic import find_attach_button, find_attach_on_screen, shows_attached
from .blake_bridge import BlakeBridge, BlakeError
from .config import Settings
from .detect import button_state_at, find_copy_buttons, find_scroll_down, resolve
from .jd_extract import JobDescription, extract_job_description
from .json_extract import complete_json, extract_json, format_json, json_key
from . import form_uia, form_vision
from .form_logic import (DECLINE, Answer, Field, ack_answer, answer_matches, best_option, fixed_answer,
                         fixed_preferences, hispanic_answer)
from .form_logic import (SKIP_EMPTY, answer_by_rules, best_option, chatgpt_prompt, is_profile_question,
                         national_number, needs_chatgpt, needs_filling, parse_chatgpt_answers, robotic)

OPEN_Q = re.compile(r"^(why|what|how|describe|tell|explain|share|please)\b|\?\s*$", re.I)
LAST_RESUME = Path(os.environ.get("AUTOBID_LAST_RESUME") or Path(__file__).resolve().parent.parent / "last_resume.json")
COPIED: set = set()      # every JSON copied from ChatGPT in this session: copying one again = an EARLIER answer
HUMANIZE_AGAIN = ("\n\nIMPORTANT: your previous answers to these questions sounded like a machine (they talked about "
                  "missing profile information or not being able to verify something). Answer AGAIN as the candidate "
                  "in natural first person, with a concrete answer - never mention the profile or missing details.")
from .profile import Profile

pyautogui.FAILSAFE = True          # slam the mouse into a screen corner to abort
pyautogui.PAUSE = 0.05

STEPS = [
    ("jd_front", "Bring job description browser to front"),
    ("jd_copy", "Copy the page (Ctrl+A, Ctrl+C)"),
    ("jd_extract", "Extract the job description"),
    ("gpt_front", "Bring ChatGPT browser to front"),
    ("gpt_click", "Click into the chat box"),
    ("alt_q", "Alt+Q: paste prompt + job description"),
    ("confirm", "Confirm the paste is in the chat box"),
    ("wait_ready", "Wait until the send button is enabled"),
    ("send", "Click the send button, confirm sent"),
    ("wait_done", "Wait until the answer is finished"),
    ("find_copy", "Go to the bottom, find the Copy code button"),
    ("copy_json", "Copy the JSON (Copy code button, or select the text)"),
    ("alt_1", "Alt+1: create resume + cover letter PDFs"),
    ("jd_back", "Back to the job description browser"),
    ("site_flow", "Apply on the job site (Apply button, account / sign-in when asked)"),
    ("find_attach", "Find the resume / CV attach button"),
    ("upload", "Choose the PDF in the file window → Open"),
    ("verify", "Check the resume is attached"),
    ("form_read", "Read all form fields"),
    ("form_decide", "Decide the answers (profile + ChatGPT)"),
    ("form_fill", "Fill the form"),
]


class StopRequested(Exception):
    pass


class StepError(Exception):
    pass


class AppSubmitted(Exception):
    """The site shows its "thank you / submitted" message: the application is done."""


class DryRunDone(Exception):
    """Diagnose page: the search finished (nothing is clicked)."""


def parse_keys(text: str) -> list[str]:
    return [k.strip().lower() for k in text.split("+") if k.strip()]


def region_changed(a: Image.Image, b: Image.Image, threshold: int = 150) -> bool:
    if a.size != b.size:
        return True
    d = np.abs(np.asarray(a.convert("L"), dtype=int) - np.asarray(b.convert("L"), dtype=int))
    return int((d > 24).sum()) > threshold


class Runner:
    def __init__(self, settings: Settings, jd: W.WindowInfo, gpt: W.WindowInfo,
                 templates: dict[str, Image.Image], emit: Callable[..., None], stop: threading.Event,
                 locks: Optional[dict] = None, copy_tpl: Optional[Image.Image] = None,
                 start_at: Optional[str] = None, upload_file: Optional[str] = None,
                 dry_run: Optional[bool] = None, debug_root: Optional[str] = None,
                 profile: Optional[Profile] = None, bridge=None, mailbox=None, history=None):
        self.s = replace(settings)
        self.jd, self.gpt = jd, gpt
        self.templates = templates
        self.emit = emit
        self.stop = stop
        self.locks = dict(locks or {})          # kind -> anchored rect (locked when targeting)
        self.copy_tpl = copy_tpl
        self.copy_xy: Optional[tuple[int, int]] = None
        self.json_text = ""
        self.output_dir = ""
        self.files: list[str] = []
        self.resume_name = ""
        self.upload_path: Optional[str] = None
        self.attach_xy: Optional[tuple[int, int]] = None
        self.attached = False
        self.start_at = start_at
        self.upload_file = upload_file           # "Attach resume only": a PDF chosen by you
        # detect + outline only (never click) unless clicking is switched on
        self.dry_run = (not self.s.bid_attach) if dry_run is None else dry_run
        self.debug_dir: Optional[Path] = None
        if debug_root:
            self.debug_dir = Path(debug_root) / time.strftime("%Y%m%d_%H%M%S")
        self.screen_no = 0
        self.found_button = False
        self.candidate = profile                 # profile.txt (facts for autofill)
        self.bridge = bridge                     # link to the "Autobid Fill" Chrome extension
        self.mailbox = mailbox                   # Outlook (Inbox + Junk) for verification codes
        self.history = history                   # past applications + learned answers (mistake history)
        self.page_fixed: dict = {}               # label -> (kind, answer) chosen after a mistake on this page
        self.started_utc = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        self.ext_token = ""                      # the page frame holding the form
        self.ext_attach_token = ""
        self.flow_attached = False               # resume already uploaded on Workday's "Autofill with Resume"
        self.attach_later = False                # multi-page forms: the resume field is on a later page
        self.page_no = 1                         # page of a multi-page application (Workday, iCIMS)
        self.done_rows: list[dict] = []          # form rows of the pages already filled
        self.ext_info: dict = {}
        self.fields = []
        self.answers = {}
        self.tried: dict = {}                    # label -> values the page already rejected
        self.form_rows = []
        self.ocr_error_logged = False
        self.blake = BlakeBridge(self.s.blake_dir, self.s.blake_output_root) if self.s.blake_mode else None
        self.page_text = ""
        self.job: Optional[JobDescription] = None
        self.chat_box = None
        self.before_paste: Optional[Image.Image] = None
        self.prompt = ""
        self.profile = ""
        self.send_xy: Optional[tuple[int, int]] = None

    # ---------------------------------------------------------------- helpers
    def log(self, msg, level="info"):
        self.emit("log", msg=msg, level=level)

    def _check(self):
        if self.stop.is_set():
            raise StopRequested()

    def _sleep(self, secs):
        end = time.time() + secs
        while time.time() < end:
            self._check()
            time.sleep(min(0.05, max(0.0, end - time.time())))

    def _clip_set(self, text):
        for _ in range(10):
            try:
                pyperclip.copy(text)
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        raise StepError("Could not write to the clipboard")

    def _clip_get(self):
        for _ in range(10):
            try:
                return pyperclip.paste() or ""
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        return ""

    def _copy(self, keys) -> Optional[str]:
        sentinel = f"<<autobid-{uuid.uuid4().hex}>>"
        self._clip_set(sentinel)
        pyautogui.hotkey(*keys)
        end = time.time() + self.s.copy_timeout
        while time.time() < end:
            self._check()
            txt = self._clip_get()
            if txt and txt != sentinel:
                return txt
            time.sleep(0.08)
        return None

    def _front(self, win: W.WindowInfo, name: str):
        if not W.is_window(win.hwnd):
            raise StepError(f"The {name} browser was closed - target it again")
        if not W.activate(win.hwnd):
            raise StepError(f"Could not bring the {name} browser to the front")
        self._sleep(self.s.action_delay)

    def _gpt_shot(self):
        rect = W.visible_rect(self.gpt.hwnd)
        return ImageGrab.grab(bbox=rect, all_screens=True), rect

    def _locked(self, kind: str, win_rect) -> tuple[int, int, int, int]:
        """Locked chat box / send button for the window's current size (relative to the window)."""
        if kind not in self.locks:
            raise StepError(f"The {kind.replace('_', ' ')} is not locked - target the ChatGPT browser again")
        return resolve(self.locks[kind], win_rect[2] - win_rect[0], win_rect[3] - win_rect[1])

    def _button_state(self) -> str:
        img, rect = self._gpt_shot()
        return button_state_at(img, self._locked("send_button", rect), self.templates)

    # ------------------------------------------------------------------ steps
    def step_jd_front(self):
        self._front(self.jd, "job description")
        return self.jd.title[:70]

    @staticmethod
    def _bad_copy(text: Optional[str], min_chars: int) -> Optional[str]:
        if not text:
            return "nothing was copied"
        t = text.strip()
        if "\n" not in t and (t.startswith(("http://", "https://", "www.")) or " " not in t):
            return "only the address bar was copied"
        if len(t) < min_chars:
            return f"only {len(t)} characters were copied"
        return None

    # ================================================================ no-mouse helpers (Chrome extension)
    GPT_URL = r"^https://([^/]*\.)?(chatgpt\.com|chat\.openai\.com)/"

    def _gpt_title(self) -> str:
        try:
            info = W.window_info(self.gpt.hwnd)
        except Exception:  # noqa: BLE001
            info = None
        return info.title if info else (self.gpt.title if self.gpt else "")

    def _gpt(self, op: str, timeout: float = 20.0, **kw) -> dict:
        """One command to the ChatGPT tab (the active tab of the targeted ChatGPT window)."""
        res = self.bridge.send("gpt", window_title=self._gpt_title(), url_re=self.GPT_URL, timeout=timeout,
                               settle=0.3, check=self._check, op=op, **kw)
        r = (res[0].get("result") or {}) if res else {}
        if res and r.get("error"):
            raise StepError(f"ChatGPT: {r['error']}")
        return r

    def _use_gpt_ext(self) -> bool:
        """ChatGPT through the extension (no mouse, no clipboard, no screenshots)?"""
        if getattr(self, "gpt_ext", None) is not None:
            return self.gpt_ext
        self.gpt_ext = False
        if not (self.s.chatgpt_via_extension and self.blake and self.gpt and self.bridge is not None):
            return False
        end = time.time() + 15
        while not self._ext() and time.time() < end:
            self._check()
            self._sleep(0.5)
        st = self._gpt("state", timeout=6) if self._ext() else {}
        if st.get("ok"):
            self.gpt_ext = True
            return True
        if self.s.real_mouse_fallback:
            self.log("The ChatGPT tab does not answer the extension - using the screen and mouse instead.", "warn")
            return False
        raise StepError("The ChatGPT tab does not answer the Autobid Fill extension. In the targeted ChatGPT window "
                        "show chatgpt.com (signed in), press F5 there once, and run again.")

    def _real_click(self, rect: dict, token: str = "", text: str = "", what: str = "") -> str:
        """A genuine click (and key presses) on the job page, sent by the extension through Chrome's debugger:
        the page takes it like a person's click and the real mouse pointer does not move."""
        why = "the extension is not connected"
        if self.bridge is not None:
            kw = {"target": token} if token else {"window_title": self._jd_title()}
            res = self.bridge.send("real", timeout=25, settle=0.3, check=self._check, rect=rect, text=text, **kw)
            r = (res[0].get("result") or {}) if res else {}
            if r.get("ok"):
                return "clicked by the extension" + (f" and typed {text}" if text else "")
            why = r.get("error") or "no answer"
        if not self.s.real_mouse_fallback:
            self.log(f"Could not click {what or 'it'} through the extension ({why}).", "warn")
            return f"FAILED: {why}"
        x, y = self._page_point(rect)
        self._front(self.jd, "job description")
        pyautogui.click(x, y)
        if text:
            self._sleep(0.3)
            pyautogui.write(str(text), interval=0.08)
        return f"clicked with the mouse at ({x}, {y})"

    def step_jd_copy(self):
        if self.s.jd_text_via_extension and self._ext():
            res = self.bridge.send("pagetext", window_title=self._jd_title(), timeout=8, settle=0.3, check=self._check)
            text = ((res[0].get("result") or {}).get("text") or "") if res else ""
            if text and not self._bad_copy(text, self.s.min_jd_chars):
                self.page_text = text
                return f"{len(text):,} characters read from the page (extension)"
            self.log("The job page did not give its text through the extension - copying it with Ctrl+A, Ctrl+C.", "warn")
        if self.s.jd_click and self.s.real_mouse_fallback:
            l, t, r, b = W.visible_rect(self.jd.hwnd)
            pyautogui.click(int(l + (r - l) * self.s.jd_click[0]), int(t + (b - t) * self.s.jd_click[1]))
            self._sleep(self.s.action_delay)
        pyautogui.hotkey("ctrl", "a")
        self._sleep(0.15)
        text = self._copy(["ctrl", "c"])
        problem = self._bad_copy(text, self.s.min_jd_chars)
        if problem:
            raise StepError(f"{problem} - click once on an empty part of the job page, or use "
                            "'Set safe click spot', then run again")
        self.page_text = text
        return f"{len(text):,} characters copied"

    def step_jd_extract(self):
        self.job = extract_job_description(self.page_text, trim=self.s.trim_jd)
        self.emit("jd", text=self.job.text, info=self.job)
        if not self.job.looks_like_jd:
            self.log("The copied page does not look much like a job description - check the "
                     "'Job description' tab.", "warn")
        cut = f", cut at “{self.job.cut_at}”" if self.job.cut_at else ""
        return f"{len(self.job.text):,} of {self.job.original_chars:,} characters kept{cut}"

    def step_gpt_front(self):
        if not self._use_gpt_ext():
            self._front(self.gpt, "ChatGPT")
        if self.blake:
            try:
                prof = self.blake.active_profile()
            except BlakeError as e:
                raise StepError(str(e)) from e
            self.profile = prof["name"]
        how = " · ChatGPT through the extension (no mouse)" if self.gpt_ext else ""
        return self.gpt.title[:50] + (f" · Blake profile: {self.profile}" if self.profile else "") + how

    def step_gpt_click(self):
        if self._use_gpt_ext():
            return "not needed - the extension writes into the message box"
        return self._click_chat_box()

    def _click_chat_box(self):
        img, rect = self._gpt_shot()
        box = self._locked("chat_box", rect)
        self.chat_box = box
        x, y, w, h = box
        # the text line sits in the upper part of the box; the bottom row holds + / model / mic / send
        cx, cy = rect[0] + x + int(w * 0.35), rect[1] + y + max(14, min(int(h * 0.30), 34))
        self.before_paste = img.crop((x, y, x + w, y + h))
        pyautogui.click(cx, cy)
        self._sleep(self.s.action_delay)
        return f"clicked ({cx}, {cy}) in the locked chat box"

    def step_alt_q(self):
        if self.blake:
            # Exactly what Blake's Alt+Q does: profile prompt + JOB_DESCRIPTION + text -> Ctrl+V
            try:
                prof, text = self.blake.build_prompt(self.job.text)
            except BlakeError as e:
                raise StepError(str(e)) from e
            self.prompt = text
            self.emit("prompt", text=text, profile=prof["name"])
            if self._use_gpt_ext():
                st = self._gpt("state")
                self.gpt_answers_before = int(st.get("answers") or 0)
                self.gpt_users_before = int(st.get("users") or 0)
                self.gpt_prompt = text
                r = self._gpt("put", text=text, timeout=40)
                return (f"Blake ({prof['name']}): prompt + job description written into ChatGPT by the extension, "
                        f"{len(text):,} chars")
            self._clip_set(text)
            pyautogui.hotkey("ctrl", "v")
            return f"Blake ({prof['name']}): prompt + job description pasted, {len(text):,} chars"
        self._clip_set(self.job.text)
        self.prompt = self.job.text
        self.emit("prompt", text=self.job.text, profile="")
        pyautogui.hotkey(*parse_keys(self.s.alt_q_keys))
        return f"{self.s.alt_q_keys.upper()} sent with the job description on the clipboard"

    def step_confirm(self):
        if self._use_gpt_ext():
            end = time.time() + self.s.paste_confirm_timeout
            while True:
                st = self._gpt("state")
                if int(st.get("typed") or 0) > 0:
                    return f"the prompt is in the message box ({st['typed']:,} chars)"
                if time.time() > end:
                    raise StepError("Nothing appeared in ChatGPT's message box")
                self._sleep(0.5)
        x, y, w, h = self.chat_box
        end = time.time() + self.s.paste_confirm_timeout
        while time.time() < end:
            self._sleep(0.4)
            img, rect = self._gpt_shot()
            state = button_state_at(img, self._locked("send_button", rect), self.templates)
            changed = region_changed(self.before_paste, img.crop((x, y, x + w, y + h)))
            if state != "idle" or changed:
                why = "send button changed" if state != "idle" else "chat box content changed"
                return f"paste is in the chat box ({why})"
        raise StepError("Nothing appeared in the chat box after pasting - is Blake's profile prompt "
                        "readable and the chat box locked in the right place?")

    def _mouse_away(self):
        """Park the mouse on ChatGPT's left edge: hovering changes the send button's colour."""
        l, t, r, b = W.visible_rect(self.gpt.hwnd)
        pyautogui.moveTo(l + 12, t + (b - t) // 2)

    def _wait_send_ready(self, timeout: float, step_key: str) -> float:
        """Wait until the LOCKED send button shows the enabled picture (blue up-arrow)."""
        s = self.s
        start = time.time()
        self._mouse_away()
        in_row, last_note = 0, 0.0
        while True:
            self._check()
            now = time.time()
            if now - start > timeout:
                raise StepError(f"The send button did not become enabled within {timeout:.0f}s "
                                "(the paste may still be uploading, or ChatGPT shows an error)")
            img, rect = self._gpt_shot()
            bx, by, bw, bh = self._locked("send_button", rect)
            state = button_state_at(img, (bx, by, bw, bh), self.templates)
            if state == "ready":
                in_row += 1
                if in_row >= s.send_ready_checks:
                    self.send_xy = (rect[0] + bx + bw // 2, rect[1] + by + bh // 2)
                    return time.time() - start
            else:
                in_row = 0
            if now - last_note > 1.0:
                label = {"idle": "basic (voice) button", "other": "not enabled yet (uploading?)"}.get(state, state)
                self.emit("step", key=step_key, status="running", detail=f"{now - start:.0f}s - {label}", elapsed=None)
                last_note = now
            self._sleep(s.poll_interval)

    def step_wait_ready(self):
        if self._use_gpt_ext():
            start = time.time()
            while True:
                self._check()
                st = self._gpt("state")
                if st.get("canSend"):
                    return f"Send is enabled after {time.time() - start:.1f}s"
                if time.time() - start > self.s.send_ready_timeout:
                    raise StepError("ChatGPT's Send button did not become enabled" +
                                    (f" ({st['error']})" if st.get("error") else ""))
                self._sleep(0.5)
        waited = self._wait_send_ready(self.s.send_ready_timeout, "wait_ready")
        return f"enabled after {waited:.1f}s (blue arrow at {self.send_xy[0]}, {self.send_xy[1]})"

    def step_send(self):
        if self._use_gpt_ext():
            r = self._gpt("send", timeout=40)
            if not r.get("sent"):
                raise StepError(f"ChatGPT did not send the message: {r.get('error') or 'no answer'}")
            return "Send pressed by the extension - message sent"
        s = self.s
        for attempt in range(1, max(1, s.send_attempts) + 1):
            pyautogui.click(*self.send_xy)
            self._mouse_away()
            end = time.time() + s.send_confirm_secs
            gone = 0
            while time.time() < end:
                self._sleep(s.poll_interval)
                if self._button_state() != "ready":
                    gone += 1
                    if gone >= 2:                     # the blue arrow is gone: the message was sent
                        extra = f" (attempt {attempt})" if attempt > 1 else ""
                        return f"send button clicked - message sent{extra}"
                else:
                    gone = 0
            self.log(f"Click #{attempt} on the send button was not accepted yet - waiting and retrying", "warn")
            self.emit("step", key="send", status="running", detail=f"retrying ({attempt}/{s.send_attempts})",
                      elapsed=None)
            self._wait_send_ready(30, "send")
        raise StepError(f"ChatGPT did not send the message after {s.send_attempts} clicks")

    @staticmethod
    def _squash(t: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", (t or "").lower())

    def _gpt_wait_answer(self, step_key: str) -> dict:
        """Through the extension: the answer to OUR message exists (after our message on the page), ChatGPT
        stopped writing and the text stopped changing. Backup: the text has not changed for a while and
        already holds valid JSON."""
        start, last, same, quiet_since = time.time(), None, 0, None
        head = self._squash(getattr(self, "gpt_prompt", ""))[:40]
        users_before = int(getattr(self, "gpt_users_before", 0) or 0)
        while True:
            self._check()
            now = time.time()
            if now - start > self.s.answer_timeout:
                raise StepError(f"ChatGPT did not finish within {self.s.answer_timeout:.0f}s")
            st = self._gpt("answer")
            if st.get("error") and not st.get("generating") and now - start > 5:
                raise StepError(f"ChatGPT shows an error: {st['error']}")
            ours = bool(st.get("afterUser")) and (
                (head and self._squash(st.get("lastUser", "")).startswith(head[:min(len(head), 30)])) or
                int(st.get("users") or 0) > users_before or not head)
            has = int(st.get("answerChars") or 0) > 0
            sig = (st.get("lastId"), st.get("text"), tuple(st.get("code") or []))
            if has and not st.get("generating"):
                same = same + 1 if sig == last else 0
                quiet_since = quiet_since or now
                if ours and same >= 2:
                    return st
                if st.get("freshFallback") and same >= 3 and any(
                        complete_json(t) for t in (st.get("code") or []) + [st.get("text") or ""]):
                    self.log("ChatGPT: detected new JSON using fallback DOM selectors.", "info")
                    return st
                # backup: nothing changes any more and the text already is a complete JSON
                if ours and same >= 5 and now - quiet_since > 6 and complete_json(
                        "\n".join(st.get("code") or []) or st.get("text") or ""):
                    self.log("ChatGPT's answer has stopped changing and holds valid JSON - taking it.", "info")
                    return st
            else:
                same, quiet_since = 0, None
            last = sig
            if int(now - start) // 30 != int(getattr(self, "_gpt_note", -1)):
                self._gpt_note = int(now - start) // 30
                if now - start > 25:
                    self.log(f"ChatGPT page: writing={bool(st.get('generating'))}, answer after our message="
                             f"{bool(ours)}, answer chars={st.get('answerChars', 0)}, messages={st.get('answers')}, detection={st.get('detection', 'unknown')}", "info")
            self.emit("step", key=step_key, status="running",
                      detail=f"{now - start:.0f}s - " + ("writing …" if st.get("generating") else
                                                         f"reading the answer ({st.get('answerChars', 0):,} chars) …"
                                                         if has else "waiting for the answer …"), elapsed=None)
            self._sleep(1.0)

    def step_wait_done(self):
        """While ChatGPT writes, the send button is a STOP button. Finished = it is the basic
        (voice) button again, on several checks in a row."""
        if self._use_gpt_ext():
            start = time.time()
            self.gpt_last = self._gpt_wait_answer("wait_done")
            return f"answer finished after {time.time() - start:.1f}s ({self.gpt_last.get('answerChars', 0):,} chars)"
        s = self.s
        start = time.time()
        self._mouse_away()
        saw_stop, basic_row, last_note = False, 0, 0.0
        stop_img, other_since, other_img = None, None, None
        while True:
            self._check()
            now = time.time()
            if now - start > s.answer_timeout:
                raise StepError(f"ChatGPT did not finish within {s.answer_timeout:.0f}s")
            img, rect = self._gpt_shot()
            btn = self._locked("send_button", rect)
            state = button_state_at(img, btn, self.templates)
            x, y, w, h = btn
            crop = img.crop((x, y, x + w, y + h))
            if state == "idle":
                basic_row += 1
                other_since = None
                if basic_row >= s.done_checks and (saw_stop or now - start > 5):
                    return f"answer finished after {now - start:.1f}s (button back to basic)"
            else:
                basic_row = 0
                if state == "other":
                    if stop_img is None:
                        stop_img, saw_stop = crop, True
                    elif region_changed(stop_img, crop, threshold=60):
                        # neither stop nor a known picture: accept if it stays like this for a while
                        if other_img is None or region_changed(other_img, crop, threshold=20):
                            other_img, other_since = crop, now
                        elif now - other_since >= 3:
                            return f"answer finished after {now - start:.1f}s (stop button gone)"
            if now - last_note > 1.0:
                label = "generating (stop button)" if state == "other" else \
                    "basic button" if state == "idle" else "send button enabled"
                self.emit("step", key="wait_done", status="running", detail=f"{now - start:.0f}s - {label}",
                          elapsed=None)
                last_note = now
            self._sleep(s.poll_interval)

    SCROLL_TPL = Path(__file__).resolve().parent.parent / "templates" / "scroll_down.png"

    def _gpt_to_bottom(self) -> str:
        """ChatGPT finished: go to the bottom of the conversation - click the round ↓ button just above the
        chat box (when it shows), then scroll down with the wheel over the conversation to be sure."""
        img, rect = self._gpt_shot()
        box = self._locked("chat_box", rect)
        how = []
        try:
            tpl = Image.open(self.SCROLL_TPL) if self.SCROLL_TPL.is_file() else None
        except OSError:
            tpl = None
        hit = find_scroll_down(img, tpl, box) if tpl is not None else None
        if hit:
            x, y, w, h = hit
            pyautogui.click(rect[0] + x + w // 2, rect[1] + y + h // 2)
            how.append("clicked the ↓ button")
            self._sleep(0.8)
        cx = rect[0] + box[0] + box[2] // 2
        cy = max(rect[1] + 40, rect[1] + box[1] - 200)      # over the conversation, not the chat box
        pyautogui.moveTo(cx, cy)
        for _ in range(3):
            pyautogui.scroll(-15 * 120)
            self._sleep(0.15)
        how.append("scrolled to the bottom")
        self._sleep(0.5)
        self._mouse_away()
        return " + ".join(how)

    def step_find_copy(self):
        if self._use_gpt_ext():
            return "not needed - the extension reads the latest answer from the page"
        self._front(self.gpt, "ChatGPT")
        bottom = self._gpt_to_bottom()
        self.log(f"ChatGPT: {bottom}.", "ok")
        if self.copy_tpl is None:
            return "no Copy code picture - the answer will be selected with the mouse"
        self._mouse_away()
        self._sleep(0.2)
        img, rect = self._gpt_shot()
        box = self._locked("chat_box", rect)
        hits = find_copy_buttons(img, self.copy_tpl, max_y=box[1], threshold=self.s.copy_threshold)
        if not hits:
            self.log("No Copy code button: ChatGPT wrote the JSON as text - selecting it with the mouse.", "warn")
            return "no Copy code button (JSON written as text) - will select the answer with the mouse"
        x, y, w, h = max(hits, key=lambda r: r[1])          # the lowest one = the newest code block
        self.copy_xy = (rect[0] + x + w // 2, rect[1] + y + h // 2)
        self.emit("copy_button", rect=(x, y, w, h))
        return f"found at ({self.copy_xy[0]}, {self.copy_xy[1]})" + (f" - newest of {len(hits)}" if len(hits) > 1 else "")

    def step_copy_json(self):
        if self._use_gpt_ext():                         # the LATEST answer, read from the page
            for attempt in range(6):
                self._check()
                st = self._gpt("answer")
                if not st.get("generating") and (st.get("afterUser") or st.get("freshFallback")):
                    for candidate in list(reversed(st.get("code") or [])) + [st.get("text") or ""]:
                        hit = complete_json(candidate)
                        if hit:
                            return self._got_json(hit, "read from ChatGPT's latest answer")
                self._sleep(1.0)
            raise StepError("ChatGPT's latest answer holds no complete JSON - see the ChatGPT window")
        self._load_copied()
        tries = []
        if self.copy_xy:
            tries.append(("Copy code button", lambda: pyautogui.click(*self.copy_xy)))
        tries.append(("select the newest answer with the mouse", None))
        tries.append(("ChatGPT shortcut Ctrl+Shift+;", lambda: pyautogui.hotkey("ctrl", "shift", ";")))
        for name, action in tries:
            if action is None:                  # JSON written as text: select it with the mouse, then Ctrl+C
                hit = self._copy_by_drag()
                if hit:
                    return self._got_json(hit, "selected with the mouse")
                continue
            sentinel = f"<<autobid-{uuid.uuid4().hex}>>"
            self._clip_set(sentinel)
            action()
            self._mouse_away()
            end = time.time() + self.s.copy_timeout
            text = None
            while time.time() < end:
                self._check()
                t = self._clip_get()
                if t and t != sentinel:
                    text = t
                    break
                time.sleep(0.08)
            hit = extract_json(text)
            if hit and self._is_old(hit):
                self.log(f"{name}: that JSON is from an EARLIER answer - copying the newest one instead.", "warn")
                continue
            if hit:
                return self._got_json(hit, name)
            self.log(f"{name}: no valid JSON copied", "warn")
        raise StepError("Could not copy a valid JSON from ChatGPT")

    def _load_copied(self) -> None:
        """The previous run's JSON counts as an earlier answer too (same ChatGPT chat, new job)."""
        try:
            if LAST_RESUME.is_file():
                old = extract_json(LAST_RESUME.read_text(encoding="utf-8", errors="replace"))
                if old:
                    COPIED.add(json_key(old.obj))
        except OSError:
            pass

    @staticmethod
    def _is_old(hit) -> bool:
        return json_key(hit.obj) in COPIED

    def _got_json(self, hit, name: str) -> str:
        COPIED.add(json_key(hit.obj))
        self.json_text = hit.raw.strip()
        if not getattr(self, "_asking", False):
            try:                                # for "Autofill form" runs later (Workday work history)
                LAST_RESUME.write_text(self.json_text, encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
        self._clip_set(self.json_text)           # leave exactly the JSON on the clipboard
        self.emit("json", pretty=format_json(hit, "pretty"), summary=hit.summary())
        return f"{name}: valid JSON ({hit.summary()}, {len(self.json_text):,} chars) on the clipboard"

    def _answer_end(self, img, rect, box) -> tuple[int, int]:
        """Screen point just after the last character of ChatGPT's answer (the drag starts there)."""
        bx, by, bw, bh = box
        if ocr.available():
            top = max(0, by - 420)
            try:
                lines = ocr.recognize(img.crop((bx, top, bx + bw, by)))
            except Exception:  # noqa: BLE001
                lines = []
            # the lowest line of text above the chat box (not the row of small icons under the answer)
            text_lines = [ln for ln in lines if len(ln.text.strip()) >= 1 and ln.rect[3] + top < by - 12
                          and re.search(r"[A-Za-z0-9\]}\"]", ln.text)]
            if text_lines:
                ln = max(text_lines, key=lambda l: l.rect[3])
                l, t, r, b = ln.rect
                return rect[0] + bx + min(r + 4, bw - 4), rect[1] + top + (t + b) // 2
        return rect[0] + bx + bw - 12, rect[1] + by - 90

    def _copy_by_drag(self):
        """ChatGPT wrote the JSON as plain text (no Copy code button): press the mouse just after the end of
        the answer, drag up to the top of the window and hold there (the page scrolls up while selecting),
        release, Ctrl+C. Longer holds until the whole JSON is in the selection."""
        for hold in self.s.drag_hold_secs:
            self._check()
            self._front(self.gpt, "ChatGPT")
            self._gpt_to_bottom()
            img, rect = self._gpt_shot()
            box = self._locked("chat_box", rect)
            sx, sy = self._answer_end(img, rect, box)
            tx, ty = rect[0] + box[0] + 6, rect[1] + 6          # above the page: Chrome scrolls up while held
            sentinel = f"<<autobid-{uuid.uuid4().hex}>>"
            self._clip_set(sentinel)
            pyautogui.moveTo(sx, sy)
            pyautogui.mouseDown()
            try:
                pyautogui.moveTo(sx, max(ty + 40, sy - 120), duration=0.25)
                pyautogui.moveTo(tx, ty, duration=0.35)
                end = time.time() + hold
                k = 0
                while time.time() < end:
                    self._check()
                    k += 1
                    pyautogui.moveTo(tx + (2 if k % 2 else 0), ty, duration=0.05)   # keep the auto-scroll going
                    time.sleep(0.25)
            finally:
                pyautogui.mouseUp()
            self._sleep(0.3)
            pyautogui.hotkey("ctrl", "c")
            text, end = None, time.time() + self.s.copy_timeout
            while time.time() < end:
                t = self._clip_get()
                if t and t != sentinel:
                    text = t
                    break
                time.sleep(0.08)
            pyautogui.click(rect[0] + box[0] + box[2] // 2, rect[1] + box[1] + box[3] // 2)  # clear the selection
            hit = complete_json(text)
            if hit and self._is_old(hit):
                # the newest answer was not reached yet (or it is not finished): this JSON is an older answer
                self.log("The selection's last JSON is from an earlier answer - trying again.", "warn")
                hit = None
            if hit:
                self.log(f"Selected the answer with the mouse (held {hold:g}s at the top) - the whole JSON is in it.", "ok")
                return hit
            self.log(f"Selection held {hold:g}s did not hold the whole JSON yet" +
                     (" (nothing copied)" if not text or text == sentinel else "") + " - holding longer.", "warn")
        return None

    def step_alt_1(self):
        if not self.blake:
            pyautogui.hotkey(*parse_keys(self.s.alt_1_keys))
            return f"{self.s.alt_1_keys.upper()} sent with the JSON on the clipboard"
        # Exactly what Blake's Alt+1 does: JSON -> resume.pdf (+ cover_letter.pdf) with Blake's exporter
        try:
            _data, company, role, name = self.blake.check_json(self.json_text)
        except BlakeError as e:
            raise StepError(f"Blake cannot use this JSON: {e}") from e
        try:
            prof, out_dir, files = self.blake.export(self.json_text)
        except BlakeError as e:
            raise StepError(str(e)) from e
        except Exception as e:  # noqa: BLE001 - exporter errors (wkhtmltopdf, template ...)
            raise StepError(f"PDF export failed: {e}") from e
        self.output_dir, self.files = str(out_dir), [str(f) for f in files]
        self.resume_name = name
        self.emit("files", folder=self.output_dir, files=self.files, profile=prof["name"])
        if len(files) == 1:
            self.log("No cover_letter object in the JSON - only the resume was created.", "warn")
        return f"{' + '.join(f.name for f in files)} → {out_dir}"

    # ------------------------------------------------------------------- bid
    def _upload_file(self) -> Optional[str]:
        if self.upload_file:
            return self.upload_file
        if not self.files:
            return None
        resume = Path(self.files[0])
        if not self.s.rename_upload or not self.resume_name:
            return str(resume)
        nice = re.sub(r"[^A-Za-z0-9]+", "_", self.resume_name).strip("_") + "_Resume.pdf"
        target = resume.with_name(nice)
        shutil.copyfile(resume, target)
        return str(target)

    def _rel_jd(self, rect):
        l, t, _r, _b = W.visible_rect(self.jd.hwnd)
        return (rect[0] - l, rect[1] - t, rect[2] - rect[0], rect[3] - rect[1])

    def _page(self, budget: float = 12.0):
        nodes = uia.page_nodes(self.jd.hwnd, budget)
        if len(nodes) < 15:                       # Chrome builds its accessibility tree on first use
            self._sleep(1.5)
            nodes = uia.page_nodes(self.jd.hwnd, budget)
        return nodes

    def step_jd_back(self):
        self.upload_path = self._upload_file()
        if self.dry_run:                          # detect + outline only: no PDF needed
            self._front(self.jd, "job description")
            return "looking for the resume / CV button (detect + outline only, no click)"
        if not self.upload_path:
            return "skipped - no resume PDF (Blake mode is off)"
        self._front(self.jd, "job description")
        return f"will attach {Path(self.upload_path).name}"

    def _content_rect(self):
        """Screen rect of the web page itself (no tab strip / address bar)."""
        wl, wt, wr, wb = W.visible_rect(self.jd.hwnd)
        try:
            r = uia.document_rect(self.jd.hwnd)
            if r and r[2] - r[0] > 200 and r[3] - r[1] > 200:
                return (max(wl, r[0]), max(wt, r[1]), min(wr, r[2]), min(wb, r[3]))
        except Exception:  # noqa: BLE001
            pass
        return (wl, wt + self.s.browser_top_px, wr, wb)

    def _page_shot(self, content):
        return ImageGrab.grab(bbox=content, all_screens=True)

    def _save_debug(self, img, lines, hit_rect, source):
        """Keep what was seen: screen_NN.png (OCR words boxed, chosen button orange) + screen_NN.txt."""
        self.screen_no += 1
        text = "\n".join(ln.text for ln in lines) if lines else "(no text read)"
        self.emit("ocr_text", screen=self.screen_no, source=source, text=text, found=bool(hit_rect))
        if not self.debug_dir:
            return
        try:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            pic = img.convert("RGB")
            d = ImageDraw.Draw(pic)
            for ln in lines or []:
                for w in ln.words:
                    d.rectangle(w.rect, outline=(0, 120, 255))
            if hit_rect:
                d.rectangle(hit_rect, outline=(255, 149, 0), width=4)
            pic.save(self.debug_dir / f"screen_{self.screen_no:02d}.png")
            (self.debug_dir / f"screen_{self.screen_no:02d}.txt").write_text(f"[{source}]\n{text}\n", encoding="utf-8")
        except OSError:
            pass

    def _find_on_screen(self, img, content):
        """Look for the resume upload button on the visible part of the page."""
        if ocr.available():
            try:
                lines = ocr.recognize(img)
            except Exception as e:  # noqa: BLE001
                lines = None
                if not self.ocr_error_logged:
                    self.log(f"Windows OCR is not working: {e}", "error")
                    self.ocr_error_logged = True
            if lines is not None:
                hit = find_attach_on_screen(lines)
                self._save_debug(img, lines, hit.rect if hit else None, "Windows OCR")
                if hit:
                    l, t, r, b = hit.rect
                    return (l + content[0], t + content[1], r + content[0], b + content[1]), hit.reason
                return None
        elif not self.ocr_error_logged:
            self.log("Windows OCR is not installed - run install.bat (falling back to page names).", "error")
            self.ocr_error_logged = True
        if not uia.available():
            self._save_debug(img, [], None, "nothing to read with")
            return None
        # fallback: the page's accessibility names, only for elements visible right now
        nodes = [n for n in uia.page_nodes(self.jd.hwnd, 6.0)
                 if content[0] <= (n.rect[0] + n.rect[2]) // 2 < content[2]
                 and content[1] <= (n.rect[1] + n.rect[3]) // 2 < content[3]]
        cand = find_attach_button([(n.type, n.name) for n in nodes])
        fake = [ocr.Line([ocr.Word(f"[{n.type[:-7]}] {n.name}",
                                   (n.rect[0] - content[0], n.rect[1] - content[1],
                                    n.rect[2] - content[0], n.rect[3] - content[1]))]) for n in nodes]
        self._save_debug(img, fake, None, "UI Automation names")
        return (nodes[cand.index].rect, cand.reason) if cand else None

    def _scroll(self, notches: int, content):
        cx, cy = (content[0] + content[2]) // 2, (content[1] + content[3]) // 2
        pyautogui.moveTo(cx, cy)                  # the wheel scrolls whatever is under the mouse
        pyautogui.scroll(notches * 120)

    # ------------------------------------------------------------------ job-site account (Workday)
    STAGE_RANK = {"create_account": 9, "sign_in": 9, "sign_in_options": 9, "email_entry": 8, "start_dialog": 8,
                  "autofill_resume": 7, "review": 6, "job": 5, "form": 4, "loading": 2, "unknown": 1}

    def _site(self, do: str, timeout: float = 20.0, sub_first: bool = False, **kw) -> dict:
        """One step on the job site. "state" asks every frame of the tab (iCIMS keeps the page in a frame)
        and picks the frame that holds the page; the other steps go to that frame."""
        if do == "state":
            res = self.bridge.send("site", window_title=self._jd_title(), timeout=timeout, settle=1.0,
                                   check=self._check, do="state")
            best, score = None, -1.0
            for x in res or []:
                r = x.get("result") or {}
                if r.get("error") or not r.get("stage"):
                    continue
                sc = self.STAGE_RANK.get(r["stage"], 0) + (0.5 if not r.get("top") else 0) + min(r.get("inputs", 0), 30) / 100
                if sub_first and not r.get("top") and r.get("site"):
                    sc += 20                            # iCIMS: the content frame wins over the wrapper page
                if sc > score:
                    best, score = {**r, "_token": x.get("token", "")}, sc
            if best is None and res:
                best = {**(res[0].get("result") or {}), "_token": res[0].get("token", "")}
            self.site_token = (best or {}).get("_token", "")
            return best or {}
        target = getattr(self, "site_token", "")
        res = self.bridge.send("site", target=target, window_title="" if target else self._jd_title(),
                               timeout=timeout, settle=0.5, check=self._check, **{"do": do, **kw})
        if not res and target:                          # that frame is gone (it navigated): ask the tab
            res = self.bridge.send("site", window_title=self._jd_title(), timeout=timeout, settle=0.5,
                                   check=self._check, **{"do": do, **kw})
        if not res:
            return {}
        r = res[0].get("result") or {}
        r["_token"] = res[0].get("token", "")
        return r

    def _page_point(self, rect: dict) -> tuple[int, int]:
        """Screen point of an element, from its place in the page (CSS px) and the page's place on screen."""
        dpr = float(rect.get("dpr") or 1.0)
        cx, cy = rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2
        try:
            r = uia.document_rect(self.jd.hwnd)
        except Exception:  # noqa: BLE001
            r = None
        if r and r[2] - r[0] > 200 and r[3] - r[1] > 200:
            sx = (r[2] - r[0]) / max(1.0, rect.get("vw") or (r[2] - r[0]) / dpr)
            if abs(sx - dpr) > 0.2:
                sx = dpr
            return int(r[0] + cx * sx), int(r[1] + cy * sx)
        wl, wt, wr, wb = W.visible_rect(self.jd.hwnd)          # the page ends at the window's bottom edge
        vh = float(rect.get("vh") or 0)
        top = wb - vh * dpr if vh else wt + self.s.browser_top_px
        return int(wl + cx * dpr), int(top + cy * dpr)

    def _site_press(self, do: str, stage: str, wait: float = 8.0, **kw) -> dict:
        """One click on the job site; if the page ignores the simulated click, click it with the mouse."""
        r = self._site(do, **kw)
        if not r or r.get("error"):
            return r
        st = self._site_wait(stage, wait)
        if st.get("stage") == stage and not st.get("errors") and r.get("rect"):
            how = self._real_click(r["rect"], what=f"“{r.get('clicked') or do}”")
            self.log(f"The page ignored the click on “{r.get('clicked') or do}” - real click: {how}.", "warn")
            st = self._site_wait(stage, wait)
        r["_state"] = st
        return r

    def _site_answering(self) -> dict:
        """State of the job tab; reloads the tab once if its Autobid Fill copy is missing or out of date."""
        st = self._site("state")
        if st and not st.get("error") and st.get("stage"):
            return st
        title = self._jd_title()
        old = sorted({f.get("v") or "?" for f in list(getattr(self.bridge, "frames", {}).values())
                      if time.time() - f.get("seen", 0) < 10 and f.get("tab_title") and title.startswith(f["tab_title"])})
        self.log("The job tab did not answer Autobid Fill" + (f" (version {', '.join(old)})" if old else "") +
                 " - reloading the tab (F5) so the current extension runs in it.", "warn")
        self._front(self.jd, "job description")
        pyautogui.press("f5")
        self._sleep(7.0)
        st = self._site("state", timeout=30)
        if st and not st.get("error") and st.get("stage"):
            return st
        raise StepError("The job tab does not answer the Autobid Fill extension. In Chrome open chrome://extensions, "
                        "click Reload on “Autobid Fill” (version 1.4), then refresh the job tab and run again.")

    def _site_wait(self, old_stage: str, secs: float = 15.0) -> dict:
        """Poll the page until its stage changes (or time runs out); returns the latest state."""
        end, st = time.time() + secs, {}
        while time.time() < end:
            self._sleep(1.5)
            st = self._site("state", timeout=8)
            if st and st.get("stage") != old_stage:
                return st
        return st

    def _account(self, need_password: bool = True) -> tuple[str, str]:
        email = (self.s.site_email or (self.candidate.get("email") if self.candidate else "") or "").strip()
        if not email or (need_password and not self.s.site_password):
            raise StepError("Enter the job-site account email and password on the Profile tab "
                            "(used to create the account / sign in on Workday)")
        return email, self.s.site_password

    def _verify_by_email(self, url: str) -> None:
        """Open the verification link the site emailed (Inbox or Junk) in the same tab."""
        import datetime as _dt
        from urllib.parse import urlparse
        from .mail import USED, recent_mails, verification_link
        if self.mailbox is None:
            raise StepError("The site sent a verification email - connect Outlook on the Email tab, "
                            "then click Run again")
        host = urlparse(url).hostname or ""
        since = self.flow_started - _dt.timedelta(minutes=2)
        if hasattr(self.mailbox, "since"):
            self.mailbox.since = since
        end = time.time() + self.s.code_wait
        while True:
            self._check()
            try:
                found = verification_link(recent_mails(self.mailbox, 15), since, host)
            except Exception as e:  # noqa: BLE001
                raise StepError(f"Outlook: {e}") from e
            if found:
                self.log(f"Verification link from “{found.mail.subject}” ({found.mail.folder}): {found.value[:90]}", "ok")
                USED.add(found.value)
                self._site("goto", url=found.value)
                self._sleep(6.0)
                return
            if time.time() > end:
                raise StepError("No verification email arrived (Inbox + Junk) - check Outlook")
            self.emit("step", key="site_flow", status="running",
                      detail=f"waiting for the verification email … {int(end - time.time())}s", elapsed=None)
            self._sleep(6.0)

    def step_site_flow(self):
        if self.dry_run or not self._ext():
            return "skipped"
        import datetime as _dt
        self.flow_started = _dt.datetime.now(_dt.timezone.utc)
        st = self._site_answering()
        if st.get("site") == "icims":
            return self._icims_flow()
        if st.get("site") == "workday":
            return self._workday_flow(st)
        return self._generic_flow(st)

    # ------------------------------------------------------------------ any other site
    def _form_on_page(self) -> bool:
        frames = [f for f in self._ext_scan(read_dropdowns=False, timeout=12) if f.get("result")]
        return any(len(f["result"].get("fields") or []) >= 3 for f in frames)

    def _fill_signup_form(self) -> str:
        """A sign-up page: fill it like a form (names, email, phone, passwords, terms) - no Next / Submit."""
        self.step_form_read()
        self.step_form_decide()
        email, _ = self._account()
        for f in self.fields:                           # the account email (Profile tab) - signing in uses it too
            if f.kind == "text" and re.search(r"e-?mail|user ?name|login", f.label, re.I) and not re.search(r"confirm|verify|re-?enter", f.label, re.I):
                self.answers[f.id] = Answer(email, "profile", "job-site account email")
            elif f.kind == "text" and re.search(r"(confirm|verify|re-?enter|repeat).{0,10}e-?mail", f.label, re.I):
                self.answers[f.id] = Answer(email, "profile", "job-site account email")
        d = self.step_form_fill()
        return d

    def _generic_flow(self, st: dict) -> str:
        """Other job sites: Apply / Apply Now -> (Sign up / Create account -> Log in) -> application form.
        If the form is already on the page (Greenhouse, Ashby, many career sites), go straight on."""
        tries: dict[str, int] = {}
        end = time.time() + self.s.site_flow_timeout
        created = signed = verified = False
        form_seen, waited = 0.0, None
        while time.time() < end:
            self._check()
            stage = st.get("stage", "unknown")
            errs = " · ".join(st.get("errors") or [])
            self.emit("step", key="site_flow", status="running", detail=f"job site: {stage.replace('_', ' ')}", elapsed=None)
            if stage == "verify_code":
                st = self._enter_emailed_code(st, lambda: self._site("state"))
                continue
            if stage in ("form", "review", "autofill_resume"):
                if not form_seen:
                    form_seen = time.time()
                elif time.time() - form_seen >= 2.0:
                    return ("signed in, " if signed else "") + "application form open"
            elif stage == "job":
                form_seen = 0.0
                if self._form_on_page():
                    return "the application form is on this page"
                tries["job"] = tries.get("job", 0) + 1
                if tries["job"] > 3:
                    return "no reaction to “Apply” - going on with this page"
                r = self._site_press("click_apply", "job", wait=10)
                if r.get("error"):
                    return f"no Apply button ({r['error']}) - going on with this page"
                self.log(f"Clicked “{r.get('clicked') or 'Apply'}”.", "ok")
                st = r.get("_state") or self._site("state") or {"stage": "unknown"}
                continue
            elif stage == "sign_in_options":
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 4:
                    raise StepError("The site did not react to “Sign in with email”")
                r = self._site_press("use_email", "sign_in_options")
                self.log(f"Clicked “{r.get('clicked') or 'Sign in with email'}”.", "ok")
                st = r.get("_state") or {"stage": "unknown"}
                continue
            elif stage == "email_entry":
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 3:
                    raise StepError("The site did not accept the email" + (f": {errs}" if errs else ""))
                email, _ = self._account(need_password=False)
                r = self._site_press("email_next", "email_entry", wait=12, email=email)
                if r.get("error"):
                    raise StepError(r["error"])
                self.log(f"Typed {email} and clicked “{r.get('clicked') or 'Next'}”.", "ok")
                st = r.get("_state") or {"stage": "unknown"}
                continue
            elif stage == "create_account":
                if re.search(r"already|exists|in use|registered|taken", errs, re.I) or (created and st.get("signInLink")
                                                                                       and not errs):
                    self.log("This email already has an account - signing in instead.", "ok")
                    self._site_press("go_sign_in", "create_account")
                    created = True
                    st = self._site("state") or {"stage": "unknown"}
                    continue
                if created and errs:
                    raise StepError(f"The site did not create the account: {errs}")
                self._account()                                  # email + password must be set
                self.log("Sign-up page: filling it from your profile …", "ok")
                self.log(f"Sign-up form: {self._fill_signup_form()}", "ok")
                r = self._site_press("press_create", "create_account", wait=12)
                if r.get("error"):
                    raise StepError(f"Create account: {r['error']}")
                created = True
                self.log(f"Clicked “{r.get('clicked') or 'Create Account'}”.", "ok")
                st = r.get("_state") or self._site("state") or {"stage": "unknown"}
                continue
            elif stage == "sign_in":
                if (st.get("verifyMsg") or re.search(r"verif|activat|confirm your", errs, re.I)) and not verified:
                    self._verify_by_email(st.get("url", ""))
                    verified = True
                elif not created and not signed and st.get("createLink") and not st.get("verifyMsg"):
                    r = self._site_press("go_create_account", "sign_in")
                    self.log(f"Clicked “{r.get('clicked') or 'Create Account'}”.", "ok")
                    st = r.get("_state") or {"stage": "unknown"}
                    if st.get("stage") == "sign_in":            # no sign-up page appeared: just sign in
                        created = True
                    else:
                        created = False
                    continue
                elif signed and errs:
                    if not created and st.get("createLink"):
                        self._site_press("go_create_account", "sign_in")
                        signed = False
                        st = self._site("state") or {"stage": "unknown"}
                        continue
                    raise StepError(f"The site did not accept the sign-in: {errs}")
                else:
                    email, pw = self._account()
                    r = self._site("sign_in", email=email, password=pw)
                    if r.get("error"):
                        raise StepError(f"Sign in: {r['error']}")
                    signed = True
                    self.log(f"Signed in as {email}.", "ok")
                    st = self._site_wait("sign_in", 15)
                    continue
            else:                                                # loading / unknown
                form_seen = 0.0
                if st.get("verifyMsg") and created and not verified:
                    self._verify_by_email(st.get("url", ""))
                    verified = True
                else:
                    waited = waited or time.time()
                    if time.time() - waited > 30:
                        return "going on with this page"
            self._sleep(1.5)
            st = self._site("state") or {"stage": "unknown"}
        raise StepError("Apply / sign-up on the job site did not finish in time")

    # ------------------------------------------------------------------ iCIMS: Apply -> Email -> Next
    def _icims_state(self) -> dict:
        """iCIMS keeps the job page and the application in a frame: read the frame, not the wrapper page."""
        st = self._site("state", sub_first=True)
        return st or {"stage": "unknown"}

    def _icims_flow(self) -> str:
        """iCIMS has no account / sign-in page: Apply (or Apply for this job online) -> the Email page ->
        Next -> the application form (in the iCIMS frame)."""
        st = self._icims_state()
        tries: dict[str, int] = {}
        end = time.time() + self.s.icims_flow_timeout
        form_seen, waited_since = 0.0, None
        emailed = False
        while time.time() < end:
            self._check()
            stage = st.get("stage", "unknown")
            errs = " · ".join(st.get("errors") or [])
            self.emit("step", key="site_flow", status="running", detail=f"iCIMS: {stage.replace('_', ' ')}", elapsed=None)
            if stage == "verify_code":
                st = self._enter_emailed_code(st, self._icims_state)
                continue
            if stage == "job":
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 3:
                    raise StepError("iCIMS did not react to “Apply”")
                r = self._site_press("click_apply", "job", wait=10)
                if r.get("error"):
                    raise StepError(f"Apply: {r['error']}")
                self.log(f"Clicked “{r.get('clicked') or 'Apply'}”.", "ok")
                st = self._icims_state()
                form_seen = 0.0
                continue
            if stage == "email_entry":
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 3:
                    raise StepError("iCIMS did not accept the email" + (f": {errs}" if errs else ""))
                email, _ = self._account(need_password=False)
                r = self._site_press("email_next", "email_entry", wait=12, email=email)
                if r.get("error"):
                    raise StepError(r["error"])
                emailed = True
                self.log(f"Typed {email} and clicked “{r.get('clicked') or 'Next'}”.", "ok")
                st = self._icims_state()
                form_seen = 0.0
                continue
            if stage in ("form", "review", "autofill_resume") and (st.get("inputs", 0) >= 2 or st.get("hasResumeInput")
                                                                  or st.get("hasSubmit")):
                if not form_seen:                       # the frame must be settled on the form
                    form_seen = time.time()
                elif time.time() - form_seen >= 2.5:
                    return ("email entered, " if emailed else "") + \
                        f"application form open{' (' + st.get('heading') + ')' if st.get('heading') else ''}"
            else:
                form_seen = 0.0
                waited_since = waited_since or time.time()
                if time.time() - waited_since > 40:
                    raise StepError(f"iCIMS: unexpected page “{st.get('heading') or st.get('url', '')}”" +
                                    (f": {errs}" if errs else ""))
            self._sleep(1.5)
            st = self._icims_state()
        raise StepError("iCIMS: the application form did not open in time")

    # ------------------------------------------------------------------ Workday: account + sign in
    def _workday_flow(self, st: dict) -> str:
        site = "Workday"
        tries: dict[str, int] = {}
        end = time.time() + self.s.site_flow_timeout
        created = signed = verified = False
        unknown_since = None
        form_seen = 0.0                               # the form must stay on screen before we go on
        while time.time() < end:
            self._check()
            stage = st.get("stage", "unknown")
            errs = " · ".join(st.get("errors") or [])
            self.emit("step", key="site_flow", status="running", detail=f"{site}: {stage.replace('_', ' ')}", elapsed=None)
            if stage == "verify_code":
                st = self._enter_emailed_code(st, lambda: self._site("state"))
                continue
            if stage in ("job", "start_dialog"):
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 3:
                    raise StepError(f"{site} did not react to “Apply”" if stage == "job" else
                                    f"{site} did not react to “Autofill with Resume”")
                if stage == "job":
                    r = self._site_press("click_apply", "job")
                    if r.get("error"):
                        raise StepError(f"Apply: {r['error']}")
                    self.log(f"Clicked “{r.get('clicked') or 'Apply'}”.", "ok")
                else:
                    which = "autofill" if self.upload_path else "manual"
                    r = self._site_press("choose", "start_dialog", which=which)
                    if r.get("error"):
                        raise StepError(r["error"])
                    self.log("Chose “Autofill with Resume”." if which == "autofill" else "Chose “Apply Manually”.", "ok")
                st = r.get("_state") or {"stage": "unknown"}
                continue
            elif stage == "create_account":
                if created or re.search(r"already|exists|in use|registered", errs, re.I):
                    self.log("This email already has an account - signing in instead.", "ok")
                    self._site("go_sign_in")
                else:
                    email, pw = self._account()
                    r = self._site("create_account", email=email, password=pw)
                    if r.get("error"):
                        raise StepError(f"Create Account: {r['error']}")
                    created = True
                    self.log(f"Create Account as {email}.", "ok")
                    st = self._site_wait("create_account", 12)
                    errs = " · ".join(st.get("errors") or [])
                    if st.get("stage") == "create_account" and errs and not re.search(r"already|exists|in use|registered", errs, re.I):
                        raise StepError(f"{site} did not create the account: {errs}")
                    continue
            elif stage == "sign_in_options":
                tries[stage] = tries.get(stage, 0) + 1
                if tries[stage] > 4:
                    raise StepError(f"{site} did not react to “Sign in with email”")
                r = self._site_press("use_email", "sign_in_options")
                if r.get("error"):
                    raise StepError(r["error"])
                self.log(f"Clicked “{r.get('clicked') or 'Sign in with email'}”.", "ok")
                st = r.get("_state") or {"stage": "unknown"}
                continue
            elif stage == "sign_in" and not created and not signed and st.get("createLink") and not st.get("verifyMsg"):
                # a sign-in form with "Create Account" under it: make the account first (if it already
                # exists, Workday says so and Autobid signs in)
                r = self._site_press("go_create_account", "sign_in")
                if r.get("error"):
                    raise StepError(r["error"])
                self.log("Clicked “Create Account”.", "ok")
                st = r.get("_state") or {"stage": "unknown"}
                if st.get("stage") == "sign_in":
                    created = True                          # no create page appeared: just sign in
                continue
            elif stage == "sign_in":
                if st.get("verifyMsg") and not verified or (re.search(r"verif|activat", errs, re.I) and not verified):
                    self._verify_by_email(st.get("url", ""))
                    verified = True
                elif signed and errs and not re.search(r"verif|activat", errs, re.I):
                    if not created and st.get("createLink"):   # no account yet on this Workday site
                        self.log("Sign-in refused - creating the account first.", "warn")
                        self._site_press("go_create_account", "sign_in")
                        signed = False
                        st = self._site("state") or {"stage": "unknown"}
                        continue
                    raise StepError(f"{site} did not accept the sign-in: {errs}")
                else:
                    if signed and not errs:                  # still here: give it time
                        st = self._site_wait("sign_in", 10)
                        if st.get("stage") != "sign_in":
                            continue
                    email, pw = self._account()
                    r = self._site("sign_in", email=email, password=pw)
                    if r.get("error"):
                        raise StepError(f"Sign In: {r['error']}")
                    signed = True
                    self.log(f"Signed in as {email}.", "ok")
                    st = self._site_wait("sign_in", 12)
                    continue
            elif stage == "autofill_resume":
                if self.upload_path and not self.flow_attached:
                    self.ext_attach_token = st.get("_token", "")
                    for key in ("upload", "verify"):
                        d = getattr(self, f"step_{key}")()
                        self.log(f"{dict(STEPS)[key]}: {d}", "ok")
                    self.flow_attached = True
                    self._sleep(3.0)                              # Workday reads the resume
                r = self._site_press("next", "autofill_resume", wait=15)
                self.log(f"Clicked “{r.get('clicked') or 'Continue'}”.", "ok")
                st = r.get("_state") or self._site_wait("autofill_resume", 10)
                if st.get("stage") == "autofill_resume":
                    raise StepError("The Autofill with Resume page did not move on" + (f": {errs}" if errs else ""))
                continue
            elif stage in ("form", "review"):
                # Workday builds the Create Account / Sign In page inside the apply page: only call it the
                # form when it is still the form a few seconds later and has no password field
                if not form_seen:
                    form_seen = time.time()
                elif time.time() - form_seen >= self.s.site_form_settle and not st.get("passwords"):
                    how = "resume uploaded, " if self.flow_attached else ""
                    return f"{how}application open at “{st.get('step') or st.get('heading') or 'the form'}”"
                self._sleep(1.5)
                st = self._site("state", timeout=8) or {"stage": "unknown"}
                if st.get("stage") not in ("form", "review"):
                    form_seen = 0.0
                continue
            elif stage == "loading":
                pass
            else:
                if st.get("verifyMsg") and not verified:
                    self._verify_by_email(st.get("url", ""))
                    verified = True
                else:
                    unknown_since = unknown_since or time.time()
                    if time.time() - unknown_since > 30:
                        raise StepError(f"Unknown Workday page: “{st.get('heading') or st.get('url', '')}”")
            st = self._site_wait(stage, 12)
            if not st:
                st = {"stage": "unknown"}
        raise StepError("Workday: apply / sign-in did not finish in time")

    def step_find_attach(self):
        if not self.upload_path and not self.dry_run:
            return "skipped"
        if self.flow_attached:
            return "already attached on Workday's Autofill with Resume page"
        if self.s.form_ext_only and not self.dry_run:
            self._need_ext()
        if self._ext():
            scanned = self._ext_scan(read_dropdowns=False, timeout=30)
            frames = [f for f in scanned if f["result"].get("hasResumeInput")]
            if not frames and not self.dry_run and not any(f["result"].get("hasAttachButton") for f in scanned):
                pages = [f for f in scanned if f["result"].get("fields") and f["result"].get("hasNext")]
                if pages and self.s.form_next_pages:          # Workday / iCIMS: resume on a later page
                    self.attach_later = True
                    return "no resume field on this page - it will be attached on the page that has one"
            if frames:
                self.ext_attach_token = frames[0]["token"]
                if self.dry_run:
                    self.found_button = True
                    raise DryRunDone("found the resume / CV file field on the page (not attached)")
                return "found the resume / CV file field on the page (Autobid Fill extension)"
            self.log("The Autobid Fill extension found no resume file field - looking on the screen.", "warn")
        if not ocr.available() and not uia.available():
            raise StepError("Neither Windows OCR nor UI Automation is installed - run install.bat")
        s = self.s
        if not self.dry_run:
            self._front(self.jd, "job description")
        # file windows already open now are not ours (you may click the button yourself meanwhile)
        self.dialogs_before = set(W.all_dialogs())
        content = self._content_rect()
        # 1. scroll to the top of the page
        for _ in range(s.max_scrolls):
            before = self._page_shot(content)
            self._scroll(+10, content)
            self._sleep(0.3)
            if not region_changed(before, self._page_shot(content), threshold=40):
                break
        # 2. read each screen, scroll down until the button shows up or the page ends
        for step in range(s.max_scrolls):
            self._check()
            img = self._page_shot(content)
            self.emit("step", key="find_attach", status="running",
                      detail=f"reading screen {step + 1} of the page …", elapsed=None)
            found = self._find_on_screen(img, content)
            if found:
                (l, t, r, b), reason = found
                self.attach_xy = ((l + r) // 2, (t + b) // 2)
                where = "at the top of the page" if step == 0 else f"after scrolling down {step}x"
                if self.dry_run:
                    self.found_button = True
                    raise DryRunDone(f"found {reason} {where} (not clicked)")
                return f"found {reason} {where}"
            self._scroll(-s.scroll_notches, content)
            self._sleep(0.45)
            if not region_changed(img, self._page_shot(content), threshold=40):
                break                                  # the page did not move: bottom reached
        self.attach_xy = None
        if self.dry_run:
            raise StepError(f"No resume / CV button found on {self.screen_no} screen(s) of the page - "
                            "see the 'Page text' tab for what was read")
        self.log(f"Resume upload button not found on the page - click it yourself in the job page; "
                 f"Autobid waits {s.manual_attach_timeout:.0f}s and does the rest.", "warn")
        self.emit("need_user", msg="Click the RESUME / CV upload button on the job page")
        return "not found on the page - waiting for you to click it"

    def step_upload(self):
        if not self.upload_path:
            return "skipped"
        if self.flow_attached and getattr(self, "ext_attach_result", None) is not None and self.attached:
            return "already attached"
        if self.attach_later:
            return "later (multi-page form)"
        if self.ext_attach_token:                       # put the PDF straight into the file field
            import base64
            data = base64.b64encode(Path(self.upload_path).read_bytes()).decode("ascii")
            res = self.bridge.send("attach", target=self.ext_attach_token, timeout=40, check=self._check,
                                   b64=data, name=Path(self.upload_path).name, mime="application/pdf")
            if not res:
                raise StepError("The page did not answer the attach command")
            r = res[0]["result"]
            if r.get("error"):
                raise StepError(f"Could not attach the resume: {r['error']}")
            self.ext_attach_result = r
            if self.json_text:
                self._clip_set(self.json_text)
            return f"{Path(self.upload_path).name} put into the resume field (no file window needed)"
        before = getattr(self, "dialogs_before", None)
        if before is None or self.attach_xy:
            before = set(W.all_dialogs())
        if self.attach_xy:
            pyautogui.click(*self.attach_xy)
            timeout = self.s.dialog_timeout
        else:
            timeout = self.s.manual_attach_timeout
        start, dlg, last_note = time.time(), None, 0.0
        while time.time() - start < timeout:
            self._check()
            new = [h for h in W.all_dialogs() if h not in before]
            if new:
                dlg = W.pick_file_dialog(new, self.jd.hwnd)
                self.log(f"File window found: {W.describe(dlg)}")
                break
            if time.time() - last_note > 1.0:
                who = "after the click" if self.attach_xy else "- click the resume upload button"
                self.emit("step", key="upload", status="running",
                          detail=f"{time.time() - start:.0f}s waiting for the file window {who}", elapsed=None)
                last_note = time.time()
            self._sleep(0.25)
        if not dlg:
            raise StepError(f"No file window was detected within {timeout:.0f}s "
                            f"(window in front: {W.describe(W.foreground())}) - "
                            "if a file window IS open, send this message so it can be fixed")
        W.activate(dlg)
        self._sleep(0.5)
        how = self._choose_in_dialog(dlg)
        end = time.time() + 8
        while time.time() < end and W.dialog_open(dlg):
            self._sleep(0.2)
        if W.dialog_open(dlg):
            raise StepError("The file window did not accept the PDF - it is still open")
        if self.json_text:
            self._clip_set(self.json_text)        # put the generated JSON back on the clipboard
        return f"{Path(self.upload_path).name} chosen, {how}, file window closed"

    def _screen_shows(self, name, content) -> bool:
        if ocr.available():                             # what is visible on the screen
            lines = ocr.recognize(self._page_shot(content))
            hit = next((ln for ln in lines if shows_attached([ln.text], name)), None)
            if hit:
                return True
        if uia.available():                             # the page's text, also off-screen
            try:
                nodes = uia.page_nodes(self.jd.hwnd, 6.0)
            except Exception:  # noqa: BLE001
                nodes = []
            hit = next((n for n in nodes if shows_attached([n.name], name)), None)
            if hit:
                return True
        return False

    def _click_open(self, dlg) -> str:
        r = W.dialog_open_button_rect(dlg)
        if r and r[2] - r[0] > 4:
            pyautogui.click((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)       # click the Open button
            return "Open clicked"
        if W.dialog_press_open(dlg):
            return "Open pressed"
        pyautogui.press("enter")
        return "Enter pressed"

    def _choose_in_dialog(self, dlg) -> str:
        """Browse to the resume's folder, select the file, click Open."""
        path = Path(self.upload_path)
        if W.dialog_set_filename(dlg, str(path.parent)):
            self._click_open(dlg)                       # a folder + Open = go into that folder
            self._sleep(0.8)
            if not W.dialog_open(dlg):
                raise StepError("The file window closed while opening the resume folder")
            W.dialog_set_filename(dlg, path.name)
            self._sleep(0.2)
            typed = W.dialog_get_filename(dlg)
            if typed != path.name:                      # the folder did not open: use the full path
                W.dialog_set_filename(dlg, str(path))
            return f"browsed to {path.parent.name}, " + self._click_open(dlg)
        # this file window has no classic File name box: type the full path instead
        self._clip_set(str(path))
        pyautogui.hotkey("alt", "n")
        self._sleep(0.2)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.hotkey("ctrl", "v")
        self._sleep(0.3)
        return "path typed, " + self._click_open(dlg)

    def step_verify(self):
        if not self.upload_path:
            return "skipped"
        if self.flow_attached and self.attached:
            return "already attached"
        if self.attach_later:
            return "later (multi-page form)"
        r = getattr(self, "ext_attach_result", None)
        if r is not None:
            if r.get("shown"):
                self.attached = True
                return f"the job page shows {Path(self.upload_path).name}"
            if r.get("attached"):
                self.attached = True
                return "the file is in the resume field (the page does not show its name)"
            raise StepError("The resume field is still empty after attaching")
        name = Path(self.upload_path).name
        end = time.time() + self.s.verify_timeout
        self._sleep(1.0)
        content = self._content_rect()
        while time.time() < end:
            # the file name usually appears right where the button was: look there first ...
            for _ in range(3):
                if self._screen_shows(name, content):
                    self.attached = True
                    return f"the job page shows {name}"
                self._sleep(0.7)
            # ... then read the whole page once, top to bottom
            for _ in range(self.s.max_scrolls):
                before = self._page_shot(content)
                self._scroll(+10, content)
                self._sleep(0.3)
                if not region_changed(before, self._page_shot(content), threshold=40):
                    break
            for _ in range(self.s.max_scrolls):
                self._check()
                if self._screen_shows(name, content):
                    self.attached = True
                    return f"the job page shows {name}"
                before = self._page_shot(content)
                self._scroll(-self.s.scroll_notches, content)
                self._sleep(0.45)
                if not region_changed(before, self._page_shot(content), threshold=40) or time.time() > end:
                    break
        raise StepError(f"Could not see {name} on the job page after {self.s.verify_timeout:.0f}s - "
                        "check the page yourself")

    # ------------------------------------------------- the "Autobid Fill" Chrome extension
    def _ext(self):
        b = self.bridge
        return b if b is not None and b.connected() else None

    EXT_HELP = ("The Autobid Fill Chrome extension does not answer from the job tab, and forms are only read and "
                "filled through it. In Chrome: chrome://extensions → Autobid Fill is ON, Details → Site access: "
                "“On all sites”; it must be in the same Chrome profile as the job description browser; then press "
                "F5 on the job tab and run again.")

    def _ping_jd(self, wait: float = 4.0) -> bool:
        if not self._ext():
            return False
        return bool(self.bridge.send("ping", window_title=self._jd_title(), timeout=wait, settle=0.3, check=self._check))

    def _need_ext(self) -> None:
        """Forms are read and filled ONLY through the Chrome extension: make sure the job tab answers it
        (wait for the link, reload the tab once if its copy of the extension is missing) - or stop clearly."""
        if self.bridge is None:
            raise StepError(self.EXT_HELP)
        end = time.time() + 20
        while not self._ext() and time.time() < end:
            self._check()
            self.emit("step", key="form_read", status="running", detail="waiting for the Chrome extension …", elapsed=None)
            self._sleep(1.0)
        if self._ping_jd():
            return
        self.log("The job tab does not answer the Autobid Fill extension - reloading the tab (F5) so it runs there.", "warn")
        self._front(self.jd, "job description")
        pyautogui.press("f5")
        self._sleep(6.0)
        end = time.time() + 20
        while time.time() < end:
            self._check()
            if self._ping_jd(3.0):
                self.log("The job tab answers the extension now.", "ok")
                self._sleep(2.0)
                return
            self._sleep(1.0)
        raise StepError(self.EXT_HELP)

    def _jd_title(self) -> str:
        try:
            info = W.window_info(self.jd.hwnd)
        except Exception:  # noqa: BLE001
            info = None
        return info.title if info else self.jd.title

    def _ext_scan(self, read_dropdowns=True, timeout=120.0) -> list[dict]:
        """Every frame of the job page that has a form or a file field answers with what it holds."""
        return self.bridge.send("scan", window_title=self._jd_title(), timeout=timeout, settle=2.5,
                                check=self._check, readDropdowns=read_dropdowns)

    def _ext_fields(self, frame) -> list:
        out = []
        for f in frame["result"].get("fields", []):
            out.append(Field(int(f["id"]), f["kind"], f.get("question", ""), list(f.get("options") or []),
                             bool(f.get("required")), f.get("value", ""),
                             {"mode": "ext", "fid": f["id"], "custom": f.get("custom", ""), "search": bool(f.get("search")),
                              "error": f.get("error", ""), "input": f.get("input", ""), "section": f.get("section", "")}))
        return out

    # ------------------------------------------------------------------ form
    def _emit_form(self):
        rows = []
        for f in self.fields:
            a = self.answers.get(f.id)
            val = a.value if a else ""
            if isinstance(val, list):
                val = ", ".join(val)
            if isinstance(f.refs, dict) and f.refs.get("input") == "password" and val:
                val = "•" * 8                            # never show the password
            refs = f.refs if isinstance(f.refs, dict) else {}
            rows.append({"id": f.id, "question": f.label, "type": f.kind, "required": f.required,
                         "answer": str(val), "source": a.source if a else "",
                         "status": getattr(f, "status", ""), "options": list(f.options or [])[:60],
                         "error": refs.get("error", ""), "page": self.page_no, "section": refs.get("section", "")})
        self.form_rows = self.done_rows + rows
        self.emit("form", rows=self.form_rows)

    def step_form_read(self):
        if self.candidate is None:
            self.form_skip = True
            return "skipped - no profile imported (tab 4)"
        self._front(self.jd, "job description")
        only_ext = self.s.form_ext_only
        if only_ext:
            self._need_ext()
        if self._ext() and self._submit_state()["done_page"]:   # already sent (a confirmation page)
            self.submitted = True
            raise AppSubmitted("the site confirmed the application")
        if self._ext() and only_ext:                    # the form may still be loading: look again for a while
            end = time.time() + self.s.form_wait
            while True:
                quick = [f for f in self._ext_scan(read_dropdowns=False, timeout=15) if f["result"].get("fields")]
                if quick or time.time() > end:
                    break
                self.emit("step", key="form_read", status="running",
                          detail=f"waiting for the form to appear … {int(end - time.time())}s", elapsed=None)
                if self._submit_state()["done_page"]:
                    self.submitted = True
                    raise AppSubmitted("the site confirmed the application")
                self._sleep(2.0)
        if self._ext():                                 # read the page's HTML through the extension
            frames = [f for f in self._ext_scan() if f["result"].get("fields")]
            if frames:
                best = max(frames, key=self._frame_score)
                if best["result"].get("site") == "workday" and not self._exp_done and not best["result"].get("workExp") \
                        and re.search(r"experience", best["result"].get("pageKey", ""), re.I) \
                        and getattr(self, "_exp_waits", 0) < 4:
                    self._exp_waits = getattr(self, "_exp_waits", 0) + 1   # My Experience: its Work Experience
                    self._sleep(2.5)                                        # section may still be loading
                    return self.step_form_read()
                if best["result"].get("workExp") and best["result"].get("site") == "workday" and not self._exp_done:
                    self._exp_done = True                   # Workday "My Experience": your jobs, one by one
                    self._workday_experience(best["token"])
                    return self.step_form_read()
                if best["result"].get("site") == "icims" and self.attached and not self._parse_waited:
                    self._parse_waited = True               # iCIMS fills fields from the resume by itself
                    self._wait_for_resume_parse()
                    return self.step_form_read()
                self.ext_top = bool(best.get("top"))
                if best["result"].get("hasPassword") and best["result"].get("site") == "workday" \
                        and not getattr(self, "_in_sign_in", False) \
                        and getattr(self, "_sign_in_rounds", 0) < 2:
                    self._sign_in_rounds = getattr(self, "_sign_in_rounds", 0) + 1
                    # a Create Account / Sign In page, not the application: sign in first, then read again
                    self.log("This is a Create Account / Sign In page - signing in before filling the form.", "warn")
                    self._in_sign_in = True
                    try:
                        self.log(f"{dict(STEPS)['site_flow']}: {self.step_site_flow()}", "ok")
                    finally:
                        self._in_sign_in = False
                    return self.step_form_read()
                self.ext_token, self.form_mode = best["token"], "ext"
                self.ext_info = best["result"]
                self.answers = {}
                self.fields = self._ext_fields(best)
                self._emit_form()
                kinds = {}
                for f in self.fields:
                    kinds[f.kind] = kinds.get(f.kind, 0) + 1
                where = "" if best.get("top") else " (inside an embedded frame)"
                return (f"{len(self.fields)} fields from the page{where} ("
                        f"{', '.join(f'{v} {k}' for k, v in kinds.items())}), "
                        f"{sum(f.required for f in self.fields)} required")
            if only_ext:
                if self._submit_state()["done_page"]:
                    self.submitted = True
                    raise AppSubmitted("the site confirmed the application")
                raise StepError("The Autobid Fill extension sees no form fields on the job page - open the "
                                "application form (or press Apply) and run Autofill form again")
            self.log("The Autobid Fill extension found no form on this page - trying the other ways.", "warn")
        self.form_mode = "uia"
        problem = ""
        try:
            self.fields = form_uia.read_form(self.jd.hwnd)
            if not self.fields:                         # Chrome sometimes builds its tree a moment later
                self._sleep(2.0)
                self.fields = form_uia.read_form(self.jd.hwnd)
        except Exception as e:  # noqa: BLE001
            self.fields, problem = [], str(e)
        if not self.fields and ocr.available():
            self.log("Chrome does not expose the form fields" + (f" ({problem})" if problem else "") +
                     " - reading the form from the screen instead.", "warn")
            self.form_mode = "screen"
            self.fields = self._read_form_screen()
        if not self.fields and self._ext() and self._submit_state()["done_page"]:
            self.submitted = True
            raise AppSubmitted("the site confirmed the application")
        if not self.fields:
            raise StepError("No form fields found on the job page - open the application form first"
                            + ("" if ocr.available() else " (Windows OCR is not installed)"))
        self._emit_form()
        kinds = {}
        for f in self.fields:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
        req = sum(f.required for f in self.fields)
        how = "from the screen" if self.form_mode == "screen" else "via UI Automation"
        return f"{len(self.fields)} fields {how} ({', '.join(f'{v} {k}' for k, v in kinds.items())}), {req} required"

    # ---- the form read from the screen (OCR + picture analysis) ---------------------------------
    def _screens(self, content):
        """Scroll to the top, then yield (screen number, screenshot, OCR lines) down to the bottom."""
        for _ in range(self.s.max_scrolls):
            before = self._page_shot(content)
            self._scroll(+10, content)
            self._sleep(0.3)
            if not region_changed(before, self._page_shot(content), threshold=40):
                break
        for n in range(self.s.max_scrolls):
            self._check()
            img = self._page_shot(content)
            lines = ocr.recognize(img)
            yield n, img, lines
            self._scroll(-self.s.scroll_notches, content)
            self._sleep(0.45)
            if not region_changed(img, self._page_shot(content), threshold=40):
                return

    # ---- dropdowns on the screen: open, read the whole list, choose ---------------------------
    PLACEHOLDER = re.compile(r"^(select|choose|please select|--|no options|loading)\b", re.I)

    def _open_dropdown(self, sf, content):
        """Click a dropdown; return (screenshot after, popup rect relative to the page area) or None."""
        before = self._page_shot(content)
        l, t, r, b = sf.rect
        pyautogui.click(content[0] + (l + r) // 2, content[1] + (t + b) // 2)
        self._sleep(0.7)
        after = self._page_shot(content)
        a = np.asarray(before.convert("L"), dtype=int)
        c = np.asarray(after.convert("L"), dtype=int)
        if a.shape != c.shape:
            return None
        diff = np.abs(a - c) > 25
        diff[max(0, t - 6):b + 6, max(0, l - 6):r + 6] = False           # ignore the box itself
        ys, xs = np.where(diff)
        if len(xs) < 150:
            return None
        return after, (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)

    def _popup_lines(self, img, popup):
        crop = img.crop(popup)
        out = []
        for ln in ocr.recognize(crop):
            text = re.sub(r"\s+", " ", ln.text).strip()
            if text and len(text) <= 90 and not self.PLACEHOLDER.match(text):
                x0, y0, x1, y1 = ln.rect
                out.append((text, (x0 + popup[0], y0 + popup[1], x1 + popup[0], y1 + popup[1])))
        return out

    def _read_dropdown_screen(self, sf, content) -> list[str]:
        """Click the dropdown, read ALL of its options (scrolling inside the list), close it."""
        opened = self._open_dropdown(sf, content)
        if not opened:
            pyautogui.press("esc")
            return []
        img, popup = opened
        options: list[str] = []
        same = 0
        for _ in range(self.s.dropdown_max_scrolls):
            new = [t for t, _r in self._popup_lines(img, popup) if t not in options]
            options += new
            same = 0 if new else same + 1
            if same >= 2:
                break
            pyautogui.moveTo(content[0] + (popup[0] + popup[2]) // 2, content[1] + (popup[1] + popup[3]) // 2)
            pyautogui.scroll(-3 * 120)
            self._sleep(0.35)
            img = self._page_shot(content)
        pyautogui.press("esc")
        self._sleep(0.3)
        return options

    def _choose_dropdown_screen(self, sf, value, content) -> str:
        """Open the dropdown, narrow it by typing, find the option in the list and click it."""
        value = str(value)
        opened = self._open_dropdown(sf, content)
        if opened:
            pyautogui.write(value[:40], interval=0.02)                 # searchable lists filter, native ones jump
            self._sleep(0.8)
            for _ in range(self.s.dropdown_max_scrolls):
                img = self._page_shot(content)
                lines = self._popup_lines(img, opened[1])
                pick = best_option([t for t, _ in lines], value)
                if pick:
                    x0, y0, x1, y1 = dict(lines)[pick]
                    pyautogui.click(content[0] + (x0 + x1) // 2, content[1] + (y0 + y1) // 2)
                    self._sleep(0.4)
                    return f"chose {pick!r} from the list"
                if not lines:
                    break
                p = opened[1]
                pyautogui.moveTo(content[0] + (p[0] + p[2]) // 2, content[1] + (p[1] + p[3]) // 2)
                pyautogui.scroll(-3 * 120)
                self._sleep(0.35)
        pyautogui.press("enter")                                         # last resort: the highlighted one
        return f"typed {value!r} + Enter"

    def _read_form_screen(self):
        content = self._content_rect()
        fields, seen = [], set()
        for n, img, lines in self._screens(content):
            self.emit("step", key="form_read", status="running", detail=f"reading screen {n + 1} of the form …",
                      elapsed=None)
            found = form_vision.read_screen(img, lines)
            self._save_debug(img, lines, None, f"form screen {n + 1}: {len(found)} fields")
            for sf in found:
                if sf.key in seen:                      # screens overlap: same field seen twice
                    continue
                seen.add(sf.key)
                options = list(sf.options)
                if sf.kind == "select":                 # click it and read the whole list
                    self.emit("step", key="form_read", status="running",
                              detail=f"reading the “{sf.label}” dropdown …", elapsed=None)
                    options = self._read_dropdown_screen(sf, content)
                    self.log(f"Dropdown “{sf.label}”: {len(options)} options read")
                fields.append(Field(len(fields), sf.kind, sf.label, options,
                                    sf.required, sf.value, {"mode": "screen", "key": sf.key}))
        return fields

    def _fill_form_screen(self):
        content = self._content_rect()
        by_key = {f.refs["key"]: f for f in self.fields}
        pending = {f.refs["key"] for f in self.fields if f.id in self.answers}
        done = failed = 0
        for n, img, lines in self._screens(content):
            for sf in form_vision.read_screen(img, lines):
                f = by_key.get(sf.key)
                if f is None or sf.key not in pending:
                    continue
                pending.discard(sf.key)
                try:
                    if sf.kind == "select":
                        f.status = self._choose_dropdown_screen(sf, self.answers[f.id].value, content)
                    else:
                        f.status = form_vision.fill(sf, self.answers[f.id].value, content[:2], pyautogui, self._paste)
                    done += 1
                except Exception as e:  # noqa: BLE001
                    f.status = f"FAILED: {e}"
                    failed += 1
                self.emit("step", key="form_fill", status="running",
                          detail=f"{done + failed} of {len(self.answers)} (screen {n + 1})", elapsed=None)
                self._sleep(self.s.form_field_delay)
            if not pending:
                break
        for k in pending:
            by_key[k].status = "FAILED: not found again on the page"
            failed += 1
        return done, failed

    def _check_form_screen(self):
        content = self._content_rect()
        seen = {}
        for _n, img, lines in self._screens(content):
            for sf in form_vision.read_screen(img, lines):
                seen.setdefault(sf.key, sf)
        return seen

    def _paste(self, text: str):
        self._clip_set(text)
        pyautogui.hotkey("ctrl", "v")

    def _ask_chatgpt(self, prompt: str) -> dict:
        """One question round in the ChatGPT window; returns the JSON object it answered with."""
        saved = self.json_text
        self._asking = True                              # these answers are not the resume: keep last_resume.json
        if self._use_gpt_ext():
            try:
                st0 = self._gpt("state")
                self.gpt_answers_before = int(st0.get("answers") or 0)
                self.gpt_users_before = int(st0.get("users") or 0)
                self.gpt_prompt = prompt
                self._gpt("put", text=prompt, timeout=40)
                self.step_confirm()
                self.step_wait_ready()
                self.step_send()
                self.gpt_last = self._gpt_wait_answer("form_decide")
                self.step_copy_json()
                return json.loads(self.json_text)
            finally:
                self.json_text = saved
                self._asking = False
                self.gpt_last = None
        self._front(self.gpt, "ChatGPT")
        self._click_chat_box()
        self._clip_set(prompt)
        pyautogui.hotkey("ctrl", "v")
        self.step_confirm()
        self._wait_send_ready(self.s.send_ready_timeout, "form_decide")
        self.step_send()
        self.step_wait_done()
        self.step_find_copy()
        self.step_copy_json()
        try:
            obj = json.loads(self.json_text)
        finally:
            self.json_text = saved
            self._asking = False
        return obj

    CODE_Q = re.compile(r"verification code|security code|one[- ]?time|\botp\b|confirmation code|"
                        r"code (we )?sent|enter (the )?code|passcode|access code|email code", re.I)

    def _code_from_email(self, since=None, step: str = "form_decide", resend=None) -> Optional[str]:
        """Wait for the verification email (Inbox, Other, Junk) and return its code: the newest one that
        arrived after the run started (or after `since`) and was never typed before."""
        import datetime as _dt
        from .mail import USED, best_code, recent_mails
        if since is None:
            since = self.started_utc - _dt.timedelta(minutes=self.s.code_lookback_min)
        if hasattr(self.mailbox, "since"):
            self.mailbox.since = since
        hint = (self.job.text.splitlines()[0] if self.job and self.job.text else "")[:40]
        start = time.time()
        end = start + self.s.code_wait
        errors, resent, last_seen = 0, False, ""
        while True:
            self._check()
            try:
                mails = recent_mails(self.mailbox, 15)
            except Exception as e:  # noqa: BLE001
                errors += 1
                self.log(f"Outlook: {e}", "error" if errors >= 3 else "warn")
                if errors >= 3:
                    return None
                self._sleep(5)
                continue
            newest = max(mails, key=lambda m: m.received, default=None)
            if newest is not None:                      # say which mail is the newest one right now
                tag = f"{newest.subject[:60]} ({newest.folder}, {newest.received.astimezone().strftime('%H:%M')})"
                if tag != last_seen:
                    last_seen = tag
                    self.log(f"Outlook - newest mail: “{tag}”", "info")
            f = best_code(mails, since, hint)
            if f:
                USED.add(f.value)
                self.log(f"Verification code {f.value} from “{f.mail.subject}” ({f.mail.folder}, "
                         f"{f.mail.received.astimezone().strftime('%H:%M')})", "ok")
                return f.value
            if time.time() > end:
                return None
            if resend and not resent and time.time() - start > self.s.code_resend_after:
                resent = True                           # still nothing: ask the site to send it again
                try:
                    if resend():
                        self.log("No code yet - pressed “Resend code”; still checking the newest mail.", "warn")
                except Exception:  # noqa: BLE001
                    pass
            self.emit("step", key=step, status="running",
                      detail=f"checking the newest mail for the code … {int(end - time.time())}s", elapsed=None)
            self._sleep(5)

    def _enter_emailed_code(self, st: dict, refresh) -> dict:
        """A page that asks for the code the site emailed: (Send code) -> code from Outlook -> type it -> Verify."""
        import datetime as _dt
        n = getattr(self, "_code_pages", 0) + 1
        self._code_pages = n
        if n > 3:
            raise StepError("The site keeps asking for the emailed code - check the code in Outlook and enter it yourself")
        if self.mailbox is None:
            raise StepError("The site asks for the code it emailed you - connect Outlook on the Email tab, then run again")
        asked = _dt.datetime.now(_dt.timezone.utc)
        if st.get("sendCode") and not st.get("codeSent"):
            r = self._site("send_code")
            if r and not r.get("error"):
                self.log(f"Clicked “{r.get('clicked')}” - the site emails a code.", "ok")
                self._sleep(3)
        self.log("The site asks for the code it emailed - reading Outlook (Inbox, Other, Junk) …", "info")
        since = min(asked, getattr(self, "flow_started", asked)) - _dt.timedelta(minutes=2)
        def resend():
            r = self._site("send_code")
            return bool(r and not r.get("error"))
        code = self._code_from_email(since=since, step="site_flow", resend=resend)
        if not code:
            raise StepError("No verification code arrived in Outlook (Inbox, Other, Junk) - check the mailbox")
        r = self._site("enter_code", code=code)
        if not r or r.get("error"):
            raise StepError(f"Could not type the code: {(r or {}).get('error', 'no answer')}")
        self.log(f"Entered the code" + (f" and clicked “{r['clicked']}”" if r.get("clicked") else "") + ".", "ok")
        self._sleep(4)
        st2 = refresh() or {}
        if st2.get("stage") == "verify_code" and r.get("rect") and not st2.get("errors"):
            self._real_click(r["rect"], what="Verify")         # the page ignored the click: a real click
            self._sleep(4)
            st2 = refresh() or {}
        if st2.get("stage") == "verify_code" and st2.get("errors"):
            self.log("The site did not take the code: " + " · ".join(st2["errors"][:3]), "warn")
        return st2

    def step_form_decide(self):
        if getattr(self, "form_skip", False):
            return "skipped"
        p = self.candidate
        workday = self.ext_info.get("site") == "workday" or self._site_key() == "workday" or any(
            re.search(r"country phone code|phone country|country code|dialing code", f.label, re.I) for f in self.fields)
        phone_rx = re.compile(r"^(?!.*(extension|device|type|code)).*\b(phone|mobile|cell)", re.I)
        def wrong_fixed(f):                             # pre-filled, but not LinkedIn / Yes / ticked
            fa = fixed_answer(f, p) if p else None
            return fa is not None and not answer_matches(f.value, fa.value)
        todo = [f for f in self.fields if needs_filling(f) or self.s.form_overwrite or f.error or wrong_fixed(f) or
                (workday and f.kind == "text" and phone_rx.search(f.label) and isinstance(f.value, str)
                 and re.match(r"^\s*(\+|00|1[\s.\-(])", f.value))]   # "+1 (417) …" filled by Workday: fix it
        code_ids = set()
        for f in todo:                                  # verification / security codes come from the email
            if f.kind in ("text", "textarea") and self.CODE_Q.search(f.label):
                if self.mailbox is None:
                    self.log(f"“{f.label}” needs the emailed code - connect Outlook on the Email tab.", "warn")
                    code_ids.add(f.id)
                    continue
                code = self._code_from_email()
                if code:
                    self.answers[f.id] = Answer(code, "email")
                else:
                    self.log(f"No verification email arrived for “{f.label}”.", "warn")
                code_ids.add(f.id)
        todo = [f for f in todo if f.id not in code_ids]
        # "I currently work here" is set per job by the Work Experience routine - unticked means "past job"
        todo = [f for f in todo if f.error or not (f.kind == "checkbox" and re.search(
            r"currently (work|employed) here|current (job|role|position|employer)\s*$", f.label, re.I))]
        site = self._site_key()
        learned: dict = {}
        for f in todo:
            h = self.history.lookup(site, f.kind, f.label) if self.history else None
            if h and fixed_answer(f, p) is not None:
                h = None                                # fixed answers (LinkedIn / Other, Yes, ticked) never change
            if f.error and self.history:                # the page rejected what it shows now: remember that
                rejected = f.value if f.value not in ("", None, [], False) else (self.tried.get(f.label) or [""])[-1]
                if rejected not in ("", None):
                    self.history.bad(site, f.kind, f.label, rejected, f.error)
            if not h:
                continue
            learned[f.id] = h
            for b in h["bad"]:                          # never repeat an answer a site rejected before
                self.tried.setdefault(f.label, []).append(b.strip().lower() if not b.startswith(("[", "{")) else b)
            good = h.get("good")
            if good not in (None, "") and not f.error:
                if f.options and f.kind in ("select", "radio", "listbox", "checkbox_group"):
                    vals = good if isinstance(good, list) else [good]
                    picked = [best_option(f.options, str(v)) for v in vals]
                    if all(picked):
                        good = picked if isinstance(good, list) else picked[0]
                    else:
                        continue
                self.answers[f.id] = Answer(good, "learned", "worked after a past mistake")
        for f in todo:
            if f.id in self.answers:
                continue
            if isinstance(f.refs, dict) and f.refs.get("input") == "password":
                if self.s.site_password:                # Password / Password (re-type): the Profile-tab password
                    self.answers[f.id] = Answer(self.s.site_password, "profile", "job-site password")
                else:
                    self.log(f"“{f.label}” needs a password - enter it on the Profile tab (Job-site account).", "warn")
                continue
            a = answer_by_rules(f, p, eeo_decline=self.s.eeo_decline)
            if a:
                if workday and f.kind == "text" and isinstance(a.value, str) and phone_rx.search(f.label):
                    a = Answer(national_number(a.value), a.source, "without the country code")
                self.answers[f.id] = a
        for f in todo:                                  # a past application rejected this very answer
            h = learned.get(f.id)
            a = self.answers.get(f.id)
            if h and a is not None and a.source != "learned" and not f.error and \
                    self._key(a.value) in [x.strip().lower() if not x.startswith(("[", "{")) else x for x in h["bad"]]:
                f.refs = {**(f.refs if isinstance(f.refs, dict) else {}), "error": "earlier rejected: " + (h["errors"] or ["?"])[-1]}
        for f in todo:                                  # the page rejected a value: try another one
            if f.error:
                alt = self._fix_answer(f, self.answers.get(f.id))
                if alt is None:
                    self.answers.pop(f.id, None)        # -> ChatGPT (it sees the error), else the fallback
                else:
                    self.answers[f.id] = alt
        for f in todo:
            if f.id in self.answers:
                self.tried.setdefault(f.label, []).append(self._key(self.answers[f.id].value))
                if f.error:                             # remember the fix: learned when the page accepts it
                    self.page_fixed[f.label] = (f.kind, self.answers[f.id].value)
        rest = [f for f in todo if f.id not in self.answers and needs_chatgpt(f)]
        skipped = [f for f in todo if f.id not in self.answers and not needs_chatgpt(f)]
        if skipped:
            prof = [f.label for f in skipped if is_profile_question(f.label) and f.required]
            if prof:
                self.log("Not in profile.txt (ChatGPT is not asked about your own details): " + "; ".join(prof[:8]) +
                         " - add them to profile.txt", "warn")
        asked = ""
        if rest and self.s.form_use_chatgpt:
            if not (self.gpt and (("chat_box" in self.locks and "send_button" in self.locks) or
                                  (self.s.chatgpt_via_extension and self.blake))):
                self.log("ChatGPT is not targeted/locked - questions the profile cannot answer stay empty.", "warn")
            else:
                job = self.job.text if self.job else ""
                self.emit("step", key="form_decide", status="running",
                          detail=f"asking ChatGPT {len(rest)} question(s) …", elapsed=None)
                obj = self._ask_chatgpt(chatgpt_prompt(p, rest, job))
                got = parse_chatgpt_answers(obj, rest)
                bad = [f for f in rest if f.id in got and robotic(got[f.id].value)]
                if bad:                                 # "not provided in the profile", "I can't verify" …
                    self.log("ChatGPT gave robotic answers for: " + "; ".join(f.label for f in bad[:5]) +
                             " - asking again for natural ones.", "warn")
                    for f in bad:
                        got.pop(f.id, None)
                    obj = self._ask_chatgpt(chatgpt_prompt(p, bad, job) + HUMANIZE_AGAIN +
                                            "".join(f"\n- id {f.id}: rejected answer: {json.dumps(str(got.get(f.id) or ''))}" for f in bad))
                    again = parse_chatgpt_answers(obj, bad)
                    got.update({k: v for k, v in again.items() if not robotic(v.value)})
                self.answers.update(got)
                asked = f", {len(got)} from ChatGPT"
                self._front(self.jd, "job description")
        for f in todo:                                  # every required question gets an answer
            if f.id not in self.answers and (f.required or f.error or (
                    self.s.answer_all and f.kind in ("select", "radio", "listbox", "checkbox_group")
                    and not is_profile_question(f.label) and not SKIP_EMPTY.search(f.label))):
                a = self._fallback_answer(f)
                if a and f.error and self._key(a.value) in self.tried.get(f.label, []):
                    a = self._fix_answer(f, a) or a
                if a:
                    self.answers[f.id] = a
        self._emit_form()
        n_prof = sum(1 for a in self.answers.values() if a.source != "ChatGPT")
        missing = [f.label for f in todo if f.required and f.id not in self.answers]
        if missing:
            self.log("No answer for required: " + "; ".join(missing[:6]), "warn")
        return f"{len(self.answers)} of {len(todo)} answered ({n_prof} from the profile{asked})"

    NEUTRAL = re.compile(r"prefer not|decline|not (to )?(say|specified|disclose)|other|n/?a|none", re.I)

    @staticmethod
    def _key(v) -> str:
        return json.dumps(v, sort_keys=True) if isinstance(v, (list, dict, bool)) else str(v).strip().lower()

    def _verify_fixed(self) -> None:
        """After filling: read the page again and make sure "How did you hear" shows LinkedIn / Other,
        acknowledgements are ticked / Yes, Hispanic / Latino is Yes - fill again (next choice) if not."""
        if not self.candidate:
            return
        for rnd in range(2):
            want = {}
            for f in self.fields:
                fa = fixed_answer(f, self.candidate)
                if fa is not None and f.id in self.answers:
                    want[(f.kind, f.label)] = (f, self.answers[f.id].value)
            if not want:
                return
            res = self.bridge.send("scan", target=self.ext_token, timeout=30, check=self._check, readDropdowns=False)
            if not res:
                return
            page = res[0].get("result") or {}
            redo, names = {}, []
            for x in page.get("fields") or []:
                hit = want.get((x.get("kind"), x.get("question", "")))
                if not hit:
                    continue
                f, val = hit
                if answer_matches(x.get("value"), val):
                    continue
                if rnd:                                  # the same value did not stick twice: the next choice
                    prefs = fixed_preferences(f, self.candidate)
                    nxt = [v for v in prefs if not answer_matches(v, val)]
                    if nxt:
                        val = nxt[0]
                        self.answers[f.id] = Answer(val, "fix", "the first choice did not stick")
                redo[str(x["id"])] = val
                names.append(f.label[:50])
            if not redo:
                return
            self.log(f"Not set on the page yet - filling again: {'; '.join(names[:6])}", "warn")
            res = self.bridge.send("fill", target=self.ext_token, timeout=60 + 10 * len(redo), check=self._check,
                                   answers=redo)
            rep = (res[0].get("result") or {}).get("report", {}) if res else {}
            for fid, r in list(rep.items()):
                if isinstance(r, str) and r.startswith("KEYBOARD|"):
                    self._type_with_keyboard({**json.loads(r.split("|", 1)[1]), "token": self.ext_token or ""})
            self._sleep(0.8)

    def _fix_answer(self, f, current: Optional[Answer]) -> Optional[Answer]:
        """Another value for a field the page marked as wrong (red text / Errors Found)."""
        tried = self.tried.setdefault(f.label, [])
        if f.value not in ("", None, [], False):
            tried.append(self._key(f.value))
        err = f.error.lower()
        fresh = lambda v: self._key(v) not in tried       # noqa: E731
        note = f"fixing: {f.error[:80]}"
        # "required" on a field that shows no value: the value did not stick - type it once more
        if current is not None and f.value in ("", None, [], False) and \
                re.search(r"required|must have a value|cannot be (blank|empty)|please (enter|select)", err) and \
                tried.count(self._key(current.value)) < 2:
            return Answer(current.value, current.source, note)
        prefs = fixed_preferences(f, self.candidate) if self.candidate else []
        if prefs:                                       # LinkedIn / Other, Yes, ticked: the same order every time
            for v in prefs:
                if tried.count(self._key(v)) < 3:       # a value that did not stick gets a few more tries
                    return Answer(v, "fix", note)
            return Answer(prefs[0], "fix", note)
        if f.kind == "checkbox":
            return Answer(True, "fix", note) if fresh(True) else None
        if f.options:
            prefer = []
            if current is not None:
                prefer.append(current.value[0] if isinstance(current.value, list) and current.value else current.value)
            prefer += [o for o in f.options if DECLINE.search(o)] + [o for o in f.options if self.NEUTRAL.search(o)] + list(f.options)
            for o in prefer:
                v = [o] if f.kind in ("checkbox_group", "listbox") else o
                if o in f.options and fresh(v):
                    return Answer(v, "fix", note)
            return None
        base = str(current.value if current is not None else (f.value or "")).strip()
        cands = []
        if re.search(r"phone|mobile|cell", f.label, re.I) and not re.search(r"extension|device|type|code", f.label, re.I):
            full = (self.candidate.get("phone", "mobile", "cell") if self.candidate else "") or base
            nat = national_number(full)
            cands += [re.sub(r"\D", "", nat), nat, re.sub(r"[^\d+]", "", full), full,
                      re.sub(r"(\d{3})(\d{3})(\d{4})$", r"(\1) \2-\3", re.sub(r"\D", "", nat))]
        if "email" in f.label.lower() or "email" in err:
            cands.append(self.candidate.get("email") if self.candidate else "")
        if re.search(r"number|numeric|digits|integer|amount|salary", err + " " + f.label.lower()):
            digits = re.sub(r"[^\d.]", "", base)
            cands += [digits, digits.split(".")[0]]
        if re.search(r"url|link|website|http", err + " " + f.label.lower()) and base and not base.startswith("http"):
            cands.append("https://" + base.lstrip("/"))
        if re.search(r"date|mm/|dd/|yyyy", err + " " + f.label.lower()):
            cands += [time.strftime("%m/%d/%Y"), time.strftime("%Y-%m-%d")]
        if re.search(r"too long|maximum|max(imum)? .*characters|characters? or (fewer|less)", err):
            m = re.search(r"(\d+)", err)
            if m and base:
                cands.append(base[:max(1, int(m.group(1)) - 1)])
        for c in cands:
            if c and fresh(c):
                return Answer(c, "fix", note)
        return None                                     # ChatGPT gets the question with the error

    def _type_with_keyboard(self, job: dict) -> str:
        """Fields that ignore script typing (Workday dates): a real click + real key presses, sent by the
        extension through Chrome's debugger (the mouse and keyboard are not used)."""
        try:
            how = self._real_click(job["rect"], token=job.get("token", ""), text=str(job["text"]), what="the field")
            self._sleep(0.4)
            if how.startswith("FAILED"):
                return how
            return f"typed with real key presses ({job['text']})"
        except Exception as e:  # noqa: BLE001
            return f"FAILED: real typing: {e}"

    def _fallback_answer(self, f) -> Optional[Answer]:
        """A required question nobody could answer: the most neutral real option / a short text."""
        if f.kind == "checkbox":
            return Answer(True, "required")
        if f.options:
            pick = next((o for o in f.options if DECLINE.search(o)), None) or \
                next((o for o in f.options if self.NEUTRAL.search(o)), None) or f.options[0]
            return Answer([pick] if f.kind in ("checkbox_group", "listbox") else pick, "required")
        if f.kind == "select":
            return None
        lab = f.label.lower()                           # a short answer a person would write - never "N/A"
        if re.search(r"how many|number of|years|salary|compensation|rate|\bgpa\b|percent|%", lab):
            years = (self.candidate.get("years of experience") if self.candidate else "") or ""
            m = re.search(r"\d+", years)
            if re.search(r"year", lab) and m:
                return Answer(m.group(0), "required", "from your years of experience")
            return Answer("Open to discussing", "required") if re.search(r"salary|compensation|rate", lab) else None
        if re.match(r"(are|do|does|did|will|would|can|could|have|has|is)\b", lab):
            return Answer("Yes", "required")
        if f.kind == "textarea" or OPEN_Q.search(lab):
            return Answer("I'd be glad to talk about this in more detail during an interview.", "required")
        return None

    def step_form_fill(self):
        if getattr(self, "form_skip", False):
            return "skipped"
        self._front(self.jd, "job description")
        if getattr(self, "form_mode", "uia") == "ext":
            answers = {str(f.refs["fid"]): self.answers[f.id].value for f in self.fields if f.id in self.answers}
            for f in self.fields:
                if f.id not in self.answers:
                    f.status = "left empty" if needs_filling(f) else "kept"
            res = self.bridge.send("fill", target=self.ext_token, timeout=60 + 10 * len(answers),
                                   check=self._check, answers=answers)
            if not res:
                raise StepError("The page did not answer the fill command (page reloaded or closed?)")
            report = res[0]["result"].get("report", {})
            for fid, rep in list(report.items()):
                if isinstance(rep, str) and rep.startswith("KEYBOARD|"):
                    report[fid] = self._type_with_keyboard({**json.loads(rep.split("|", 1)[1]), "token": self.ext_token or ""})
            done = failed = 0
            for f in self.fields:
                r = report.get(str(f.refs["fid"]))
                if r is not None:
                    f.status = r
                    failed += r.startswith("FAILED")
                    done += not r.startswith("FAILED")
            self._verify_fixed()
            self._emit_form()
            if failed:
                self.log(f"{failed} field(s) could not be filled - see the 'Form' tab.", "warn")
            msg = f"{done} filled on the page" + (f", {failed} failed" if failed else "")
            if self.dry_run:
                return msg + " - review and submit yourself"
            return msg + self._go_on()
        if getattr(self, "form_mode", "uia") == "screen":
            for f in self.fields:
                if f.id not in self.answers:
                    f.status = "left empty" if needs_filling(f) else "kept"
            done, failed = self._fill_form_screen()
            self._emit_form()
            if failed:
                self.log(f"{failed} field(s) could not be filled - see the 'Form' tab.", "warn")
            return f"{done} filled from the screen" + (f", {failed} failed" if failed else "")
        done = failed = 0
        for f in self.fields:
            a = self.answers.get(f.id)
            if a is None:
                f.status = "left empty" if needs_filling(f) else "kept"
                continue
            self._check()
            try:
                f.status = form_uia.fill_field(f, a.value)
                done += 1
            except Exception as e:  # noqa: BLE001
                f.status = f"FAILED: {e}"
                failed += 1
            self.emit("step", key="form_fill", status="running", detail=f"{done + failed} of {len(self.answers)}",
                      elapsed=None)
            self._sleep(self.s.form_field_delay)
        self._emit_form()
        if failed:
            self.log(f"{failed} field(s) could not be filled - see the 'Form' tab.", "warn")
        return f"{done} filled" + (f", {failed} failed" if failed else "")

    def _go_on(self) -> str:
        """After a page is filled: the next page (multi-page forms) or Submit - no re-check of the form."""
        if self.s.form_next_pages:
            return self._next_page()
        return self._submit()

    def _next_page(self) -> str:
        """Multi-page applications (Workday, iCIMS ...): click "Save and Continue" / "Next" - never
        Submit - and fill each next page the same way, until the page shows the Submit button."""
        if self.ext_info.get("hasPassword") and self.ext_info.get("site") == "workday":
            return " - this is a sign-in page: sign in yourself, then click Autofill form"
        while True:
            if self.page_no >= self.s.form_max_pages:
                return f" - stopped after {self.page_no} pages"
            before = (self.ext_info.get("pageKey", ""), sorted(f.label for f in self.fields))
            res = self.bridge.send("next", target=self.ext_token, timeout=15, check=self._check)
            if not res:                                     # the frame changed: find the form's frame again
                tok = self._form_frame_token()
                res = self.bridge.send("next", target=tok, timeout=15, check=self._check) if tok else []
            r = (res[0].get("result") or {}) if res else {}
            if not r.get("clicked"):                        # last page (or a one-page form): Submit
                return self._submit()
            self.log(f"Page {self.page_no} done - clicked “{r['clicked']}”.", "ok")
            end = time.time() + self.s.next_page_timeout
            moved, errors, frames, best = False, [], [], None
            while time.time() < end and not moved:
                self._sleep(2.0)
                if self._submit_state()["done_page"]:       # that button was the last one: it is sent
                    self.submitted = True
                    self.log("✔ Application submitted - the site confirmed it.", "ok")
                    return " - submitted (the site confirmed it)"
                frames = [f for f in self._ext_scan(read_dropdowns=False, timeout=12) if f.get("result")]
                errors = [e for f in frames for e in f["result"].get("errors") or []]
                cands = [f for f in frames if f["result"].get("fields") or f["result"].get("hasSubmit")
                         or f["result"].get("hasNext")]
                if cands:
                    best = max(cands, key=self._frame_score)
                    now = (best["result"].get("pageKey", ""),
                           sorted(str(x.get("question", "")) for x in best["result"].get("fields") or []))
                    moved = now != before
                if errors and not moved and time.time() > end - self.s.next_page_timeout + 6:
                    break
            if not moved:
                self.log("The page did not move on" + (": " + " · ".join(errors[:4]) if errors else ""), "warn")
                if self._page_retries < self.s.fix_attempts:  # read the red texts, fix those fields, try again
                    self._page_retries += 1
                    self.log(f"Fixing the errors on the page (attempt {self._page_retries} of {self.s.fix_attempts}) …", "warn")
                    return f" · fix {self._page_retries}: " + self._fill_page_again()
                return " - the page did not move on (see the log): fix it and click Autofill form again"
            self._page_retries = 0
            self._learn_fixes()
            self.tried = {}
            self.done_rows = list(self.form_rows)
            self.page_no += 1
            self.ext_token = best["token"]
            self.ext_info = best["result"]
            if self.attach_later:                           # the resume field may be on this page
                withfile = [f for f in frames if f["result"].get("hasResumeInput")]
                withbutton = [f for f in frames if f["result"].get("hasAttachButton")]
                if withfile or withbutton:
                    self.attach_later = False
                    if withfile:
                        self.ext_attach_token = withfile[0]["token"]
                    else:
                        self.ext_attach_token = ""
                        self.step_find_attach()
                    self._parse_waited = False
                    for key in ("upload", "verify"):
                        self.emit("step", key=key, status="running", detail=f"page {self.page_no}", elapsed=None)
                        d = getattr(self, f"step_{key}")()
                        self.emit("step", key=key, status="done", detail=f"page {self.page_no}: {d}", elapsed=None)
                        self.log(f"{dict(STEPS)[key]} (page {self.page_no}): {d}", "ok")
            if not any(f["result"].get("fields") for f in frames):
                if best["result"].get("hasNext"):
                    self.log(f"Page {self.page_no} ({best['result'].get('pageKey', '').split(' | ')[0] or 'no title'}) "
                             f"has nothing to fill - going on.", "ok")
                    self.fields = []
                    continue
                return self._submit()
            return self._fill_page_again()

    _page_retries = 0
    _submit_tries = 0
    _submits_total = 0
    submitted = False

    def _site_key(self) -> str:
        """greenhouse / ashby / workday / icims / lever … or the site's host."""
        host = str(self.ext_info.get("host") or "")
        name = str(self.ext_info.get("site") or "")
        for key, rx in (("greenhouse", r"greenhouse"), ("ashby", r"ashbyhq|ashby"), ("workday", r"myworkday|workday"),
                        ("icims", r"icims"), ("lever", r"lever\.co"), ("smartrecruiters", r"smartrecruiters")):
            if re.search(rx, f"{name} {host}", re.I):
                return key
        return name or host or ""

    def _learn_fixes(self) -> None:
        """The page accepted the answers that replaced rejected ones: use them next time."""
        if self.history and self.page_fixed:
            site = self._site_key()
            for label, (kind, value) in self.page_fixed.items():
                self.history.good(site, kind, label, value)
            self.log(f"Learned {len(self.page_fixed)} fixed answer(s) for next time.", "ok")
        self.page_fixed = {}

    def _submit_state(self) -> dict:
        res = self.bridge.send("submit", window_title=self._jd_title(), timeout=10, settle=0.8, check=self._check, peek=True)
        st = {"submitted": False, "errors": [], "hasSubmit": False, "done_page": False}
        for x in res or []:
            r = x.get("result") or {}
            st["submitted"] |= bool(r.get("submitted"))
            # a confirmation page: the thank-you text and no form left (job pages also say "thank you for your interest")
            st["done_page"] |= bool(r.get("submitted")) and int(r.get("inputs") or 0) < 3 and not r.get("hasSubmit")
            st["errors"] += r.get("errors") or []
            st["hasSubmit"] |= bool(r.get("hasSubmit"))
        return st

    def _submit(self) -> str:
        """The form is filled: press Submit, then make sure the site took the application."""
        if not self.s.auto_submit or self.dry_run:
            return " - review and submit yourself"
        self._submit_tries += 1                          # tries on THIS page (reset when a new page opens)
        self._submits_total += 1
        if self._submit_tries > self.s.fix_attempts + 1 or self._submits_total > self.s.max_submits:
            return " - Submit did not go through (see the log)"
        res = self.bridge.send("submit", target=self.ext_token, timeout=15, check=self._check)
        if not res:                                         # the frame changed: find the form's frame again
            tok = self._form_frame_token()
            res = self.bridge.send("submit", target=tok, timeout=15, check=self._check) if tok else []
        r = (res[0].get("result") or {}) if res else {}
        if not r.get("clicked"):
            return " - no Submit button found: submit yourself"
        self.log(f"Clicked “{r['clicked']}” - submitting the application.", "ok")
        before = (self.ext_info.get("pageKey", ""), sorted(f.label for f in self.fields))
        mouse_done = False
        start = time.time()
        while time.time() < start + self.s.submit_timeout:
            self._sleep(2.5)
            st = self._submit_state()
            if st["submitted"]:
                self._learn_fixes()
                self.submitted = True
                self.log("✔ Application submitted - the site confirmed it.", "ok")
                return " - ✔ application SUBMITTED"
            frames = [f for f in self._ext_scan(read_dropdowns=False, timeout=10) if f.get("result")]
            with_fields = [f for f in frames if f["result"].get("fields")]
            pages = [f for f in frames if f["result"].get("fields") or f["result"].get("hasNext") or f["result"].get("hasSubmit")]
            now, best = None, None
            if pages:
                best = max(pages, key=self._frame_score)
                now = (best["result"].get("pageKey", ""), sorted(str(x.get("question", "")) for x in best["result"].get("fields") or []))
            moved = now is not None and now != before
            if moved and not st["errors"]:                    # Submit opened the NEXT page (iCIMS, Workday ...)
                self._learn_fixes()
                self._submit_tries, self._page_retries, self.tried = 0, 0, {}
                self.done_rows = list(self.form_rows)
                self.page_no += 1
                self.ext_token, self.ext_info = best["token"], best["result"]
                self.log(f"Page {self.page_no} opened after Submit - filling it and going on until the application "
                         f"is confirmed.", "ok")
                if best["result"].get("fields"):
                    return f" · page {self.page_no}: " + self._fill_page_again()
                if best["result"].get("hasNext"):
                    self.fields = []
                    return self._next_page()
                return self._submit()
            if st["errors"] or (moved and with_fields):
                self.log("After Submit the page asks for more: " + (" · ".join(st["errors"][:4]) or "new fields") +
                         " - filling them and submitting again.", "warn")
                self._page_retries = 0
                return " · after Submit: " + self._fill_page_again()
            if not pages and time.time() > start + 10:    # the form is gone, no thank-you text (yet)
                self.submitted = True
                self.log("✔ The form closed after Submit - application sent (no thank-you text was shown).", "ok")
                return " - ✔ application SUBMITTED"
            if not mouse_done and time.time() > start + 8 and r.get("rect"):
                how = self._real_click(r["rect"], token=self.ext_token or "", what=f"“{r['clicked']}”")
                self.log(f"The page ignored the click on “{r['clicked']}” - real click: {how}.", "warn")
                mouse_done = True
        return " - Submit was clicked but the site did not confirm it: check the page"

    ext_top = None                                   # was the filled form in the top page or in a frame?
    _exp_done = False

    def _jobs(self) -> tuple[list, str]:
        from .experience import from_profile_text, from_resume_json
        if self.json_text:
            jobs = from_resume_json(self.json_text)
            if jobs:
                return jobs, "the resume generated for this job"
        if LAST_RESUME.is_file():
            jobs = from_resume_json(LAST_RESUME.read_text(encoding="utf-8", errors="replace"))
            if jobs:
                return jobs, "the last generated resume"
        if self.candidate:
            jobs = from_profile_text(self.candidate.text)
            if jobs:
                return jobs, "profile.txt"
        return [], ""

    def _workday_experience(self, token: str) -> None:
        """Workday "My Experience": delete the Work Experience Workday pre-filled from the resume, then Add
        each job (Job Title, Company, Location, I currently work here, From, To, Role Description) with
        Add / Add Another."""
        from .experience import summary
        jobs, src = self._jobs()
        if not jobs:
            self.log("Work Experience: no jobs found (generated resume JSON or a WORK EXPERIENCE section in "
                     "profile.txt) - leaving Workday's entries as they are.", "warn")
            return
        self.log(f"Work Experience from {src}: {summary(jobs)}", "ok")

        def exp(**kw) -> dict:
            res = self.bridge.send("site", target=token, timeout=40, settle=0.3, check=self._check, do="exp", **kw)
            r = (res[0].get("result") or {}) if res else {}
            if not res:
                raise StepError("Work Experience: the page did not answer")
            if r.get("error"):
                raise StepError(f"Work Experience: {r['error']}")
            return r

        removed, stuck = 0, 0
        for _ in range(30):                               # Delete EVERY pre-filled job - checked after each one
            self._check()
            left = exp(op="info").get("blocks") or 0
            if not left:
                break
            r = exp(op="delete_one")
            if r.get("deleted"):
                removed += 1
                stuck = 0
            elif r.get("rect"):                            # the page ignored the clicks: a real click
                self._real_click(r["rect"], token=token, what="Delete")
                self._sleep(1.2)
                exp(op="confirm")
                self._sleep(0.8)
                if (exp(op="info").get("blocks") or 0) < left:
                    removed += 1
                    stuck = 0
                else:
                    stuck += 1
            else:
                stuck += 1
            if stuck >= 3:
                raise StepError(f"Work Experience: could not delete the entries Workday filled in "
                                f"({left} still there) - delete them yourself, then press Autofill form")
            self.emit("step", key="form_read", status="running", detail=f"deleting Work Experience … {removed}", elapsed=None)
            self._sleep(0.5)
        left = exp(op="info").get("blocks") or 0
        if left:
            raise StepError(f"Work Experience: {left} entr{'y' if left == 1 else 'ies'} Workday filled in could "
                            f"not be deleted - delete them yourself, then press Autofill form")
        if removed:
            self.log(f"Deleted all {removed} Work Experience entr{'y' if removed == 1 else 'ies'} Workday had filled in.", "ok")
        else:
            self.log("Work Experience: Workday had filled in no entries.", "ok")
        for i, job in enumerate(jobs):
            self._check()
            self.emit("step", key="form_read", status="running",
                      detail=f"Work Experience {i + 1} of {len(jobs)}: {job['title']} @ {job['company']}", elapsed=None)
            r = exp(op="add")
            if (r.get("blocks") or 0) < i + 1:
                raise StepError(f"Work Experience: “{r.get('clicked') or 'Add'}” did not open entry {i + 1}")
            self._sleep(0.8)
            r = exp(op="fill", index=i, job=job)
            typed = []
            for k in r.get("keyboard") or []:             # From / To boxes that only take real key presses
                job_ = exp(op="keyrect", index=i, which=k["which"], text=k["text"])   # measured right now
                typed.append(f"{k.get('label')}: {self._type_with_keyboard({**job_, 'token': token})}")
                self._sleep(0.4)
            self.log(f"Work Experience {i + 1}: {job['title']} @ {job['company']} - filled "
                     f"{', '.join(r.get('filled') or [])}" + (f"; {'; '.join(typed)}" if typed else ""), "ok")
        n = exp(op="info").get("blocks") or 0
        if n != len(jobs):
            self.log(f"Work Experience: the page shows {n} entries for {len(jobs)} job(s) - check them.", "warn")
        self.log(f"Work Experience: {len(jobs)} job(s) entered.", "ok")
    _parse_waited = False

    def _wait_for_resume_parse(self) -> None:
        """iCIMS: after the upload it reads the resume and fills (often redraws) the form itself. Wait until
        nothing is loading and the fields have stopped changing, then Autobid fills what is still empty."""
        self.log("iCIMS is reading the uploaded resume and filling fields itself - waiting until it has finished …", "ok")
        start = time.time()
        last, stable, seen_busy = None, 0, False
        while time.time() - start < self.s.icims_parse_wait:
            self._check()
            self.emit("step", key="form_read", status="running",
                      detail=f"waiting for iCIMS to read the resume … {int(time.time() - start)}s", elapsed=None)
            self._sleep(2.0)
            frames = [f for f in self._ext_scan(read_dropdowns=False, timeout=12) if f.get("result")]
            busy = any(f["result"].get("busy") for f in frames)
            seen_busy |= busy
            snap = sorted((str(x.get("question", "")), json.dumps(x.get("value"), sort_keys=True))
                          for f in frames for x in (f["result"].get("fields") or []))
            if not busy and snap and snap == last and time.time() - start >= self.s.icims_parse_min:
                stable += 1
            else:
                stable = 0
            if stable >= 2:
                filled = sum(1 for _, v in snap if v not in ('""', "[]", "false", "null"))
                self.log(f"… iCIMS has finished reading the resume ({filled} of {len(snap)} fields filled by iCIMS).", "ok")
                return
            last = snap
        self.log("iCIMS kept changing the form - filling it now.", "warn")

    def _frame_score(self, f: dict) -> float:
        """Which frame holds the application: most fields, and the same kind of frame as before (iCIMS: the
        content frame, never a "join our talent community" box on the wrapper page)."""
        r = f.get("result") or {}
        sc = float(len(r.get("fields") or []))
        if self.ext_top is not None and bool(f.get("top")) == self.ext_top:
            sc += 100
        if r.get("hasNext") or r.get("hasResumeInput"):
            sc += 0.5
        return sc

    def _form_frame_token(self) -> str:
        frames = [f for f in self._ext_scan(read_dropdowns=False, timeout=12) if (f.get("result") or {}).get("fields")
                  or (f.get("result") or {}).get("hasNext") or (f.get("result") or {}).get("hasSubmit")]
        return max(frames, key=self._frame_score)["token"] if frames else ""

    def _fill_page_again(self) -> str:
        detail = ""
        for key in ("form_read", "form_decide", "form_fill"):
            self._check()
            self.emit("step", key=key, status="running", detail=f"page {self.page_no}", elapsed=None)
            detail = getattr(self, f"step_{key}")() or ""
            self.emit("step", key=key, status="done", detail=f"page {self.page_no}: {detail}", elapsed=None)
            if key != "form_fill":
                self.log(f"{dict(STEPS)[key]} (page {self.page_no}): {detail}", "ok")
        return f" · page {self.page_no}: {detail}"

    # -------------------------------------------------------------------- run
    def run(self):
        result = {"status": "failed", "error": "", "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        steps = [(k, getattr(self, f"step_{k}")) for k, _ in STEPS]
        if self.start_at:
            keys = [k for k, _ in steps]
            first = keys.index(self.start_at)
            for k in keys[:first]:
                self.emit("step", key=k, status="skipped", detail="", elapsed=None)
            steps = steps[first:]
        done, current = [], None
        t0 = time.time()
        com = uia.thread_init()
        com.__enter__()
        try:
            for key, fn in steps:
                self._check()
                current = key
                ts = time.time()
                self.emit("step", key=key, status="running", detail="", elapsed=None)
                detail = fn() or ""
                self.emit("step", key=key, status="done", detail=detail, elapsed=round(time.time() - ts, 1))
                self.log(f"{dict(STEPS)[key]}: {detail}", "ok")
                done.append(key)
                current = None
            result["status"] = "success"
        except AppSubmitted as e:
            done.append(current)
            self.emit("step", key=current, status="done", detail=f"✔ Application submitted - {e}", elapsed=None)
            self.log(f"✔ Application submitted - {e}.", "ok")
            current = None
            result["status"] = "success"
        except DryRunDone as e:
            done.append(current)
            self.emit("step", key=current, status="done", detail=str(e), elapsed=None)
            current = None
            result.update(status="diagnosed", error="", diagnosis=str(e))
        except StopRequested:
            result.update(status="stopped", error="Stopped by you")
        except pyautogui.FailSafeException:
            result.update(status="stopped", error="Fail-safe: mouse moved into a screen corner")
        except Exception as e:  # noqa: BLE001
            result["error"] = str(e) or type(e).__name__
            if not isinstance(e, StepError):
                self.log(traceback.format_exc(), "error")
        finally:
            if current:
                self.emit("step", key=current, status="failed" if result["status"] == "failed" else "skipped",
                          detail=result["error"], elapsed=None)
            for key, _ in steps:
                if key not in done and key != current:
                    self.emit("step", key=key, status="skipped", detail="", elapsed=None)
            if result["error"]:
                self.log(result["error"], "error" if result["status"] == "failed" else "warn")
            try:
                com.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            if self.history is not None and self.form_rows:
                try:
                    report = self.history.save_run({
                        "site": self._site_key(), "job": (self._jd_title() or "").replace(" - Google Chrome", "")[:120],
                        "url": str(self.ext_info.get("url") or ""), "status": result["status"],
                        "submitted": self.submitted, "error": result.get("error", ""), "form": self.form_rows})
                    result["history_report"] = str(report)
                    self.log(f"Saved to the application history: {report.name}", "ok")
                except Exception as e:  # noqa: BLE001
                    self.log(f"Could not save the history: {e}", "warn")
            try:
                result["job"] = (self._jd_title() or "").replace(" - Google Chrome", "")[:120]
            except Exception:  # noqa: BLE001
                result["job"] = ""
            result.update(form=self.form_rows, found_button=self.found_button, debug_dir=str(self.debug_dir) if self.debug_dir and self.debug_dir.exists() else "",
                          attached=self.attached, upload_path=self.upload_path or "", submitted=self.submitted,
                          duration=round(time.time() - t0, 1), jd_chars=len(self.job.text) if self.job else 0,
                          profile=self.profile, json_text=self.json_text,
                          output_dir=self.output_dir, files=self.files)
            self.emit("done", result=result)
