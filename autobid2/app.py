"""Autobid 2 - targeting: pick the job-description and ChatGPT browsers by clicking them,
outline them with coloured rectangles, and find ChatGPT's chat box and send button."""
from __future__ import annotations

import os
import queue
import re
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Callable, Optional

from PIL import Image, ImageGrab

from . import winapi as W
from .blake_bridge import BlakeBridge, BlakeError
from .bridge import Bridge
from .config import load_settings, save_settings
from .detect import Detection, anchor, detect_chatgpt, detect_near, resolve
from .overlay import Box, TargetOverlay
from .profile import Profile, load_profile
from .runner import STEPS, Runner

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = {"ready": ROOT / "templates" / "send_ready.png", "idle": ROOT / "templates" / "send_idle.png"}
COPY_TEMPLATE = ROOT / "templates" / "copy_code.png"

JD_COLOR = "#FF3B30"        # red
GPT_COLOR = "#0A84FF"       # blue
BOX_COLOR = "#FFCC00"       # yellow
BTN_COLOR = "#FF2D95"       # pink
COPY_COLOR = "#34C759"      # green
ATTACH_COLOR = "#FF9500"    # orange
OK, BAD, MUTED = "#1A7F37", "#C62828", "#666666"


class ClickPicker:
    """Waits for the user's next left-click anywhere on screen (outside our own windows)
    and reports the top-level window under it. Esc cancels."""

    def __init__(self, root: tk.Tk, ignore: Callable[[], set[int]], on_pick, on_cancel, timeout: float = 30):
        self.root, self.ignore, self.on_pick, self.on_cancel = root, ignore, on_pick, on_cancel
        self.deadline = time.time() + timeout
        self.state = "wait_release"
        self.active = True
        self._poll()

    def cancel(self):
        self.active = False

    def _poll(self):
        if not self.active:
            return
        if W.key_down(W.VK_ESCAPE) or time.time() > self.deadline:
            self.active = False
            self.on_cancel()
            return
        down = W.key_down(W.VK_LBUTTON)
        if self.state == "wait_release" and not down:
            self.state = "armed"
        elif self.state == "armed" and down:
            self.state = "pressed"
        elif self.state == "pressed" and not down:
            x, y = W.cursor_pos()
            hwnd = W.root_window_at(x, y)
            if hwnd and hwnd not in self.ignore():
                self.active = False
                self.on_pick(hwnd, (x, y))
                return
            self.state = "armed"
        self.root.after(25, self._poll)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Autobid 2 — target browsers")
        self.geometry("860x860")
        self.minsize(760, 700)
        self.attributes("-topmost", False)

        self.templates = {k: Image.open(p).convert("RGB") for k, p in TEMPLATES.items() if p.is_file()}
        self.jd: Optional[W.WindowInfo] = None
        self.gpt: Optional[W.WindowInfo] = None
        self.copy_tpl = Image.open(COPY_TEMPLATE).convert("RGB") if COPY_TEMPLATE.is_file() else None
        self.det = Detection()
        self.locks: dict[str, tuple] = {}           # kind -> anchored rect; locked = never re-detected
        self.lock_src: dict[str, str] = {}          # kind -> "detected" | "picked"
        self.copy_rect: Optional[tuple] = None      # newest Copy code button (window-relative)
        self.picker: Optional[ClickPicker] = None
        self.last_detect = 0.0
        self.last_geom = None
        self.geom_changed_at = 0.0
        self.detecting = False
        self.results: queue.Queue = queue.Queue()     # detection thread -> Tk thread
        self.run_events: queue.Queue = queue.Queue()  # run thread -> Tk thread
        self.s = load_settings()
        self.worker: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.run_started: Optional[float] = None
        self.profile: Optional[Profile] = None
        self.bridge = Bridge()
        self.bridge_ok = self.bridge.start()

        self.ov_jd = TargetOverlay(self, JD_COLOR, "JOB DESCRIPTION")
        self.ov_gpt = TargetOverlay(self, GPT_COLOR, "CHATGPT")
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(120, self._tick)
        if not W.IS_WINDOWS:
            self.log("Autobid 2 controls Windows applications - run it on Windows.", BAD)

    # ------------------------------------------------------------------- layout
    def _build(self):
        st = ttk.Style(self)
        if "vista" in st.theme_names():
            st.theme_use("vista")
        st.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 5))
        st.configure("Treeview", rowheight=24)
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)

        bar = ttk.Frame(root)
        bar.pack(fill="x", pady=(0, 8))           # the Run buttons stay at the top of the window
        # Run: the imported job URLs (tab 7), one by one: new tab -> the whole application -> next URL
        self.btn_run = ttk.Button(bar, text="▶  Run", style="Big.TButton", command=self.start_urls)
        self.btn_run.pack(side="left")
        self.btn_attach = ttk.Button(bar, text="Find resume button", command=self.start_attach)
        self.btn_attach.pack(side="left", padx=(6, 0))
        self.btn_upload = ttk.Button(bar, text="Attach resume", command=self.start_upload)
        self.btn_upload.pack(side="left", padx=(6, 0))
        self.btn_fill = ttk.Button(bar, text="Autofill form", command=self.start_autofill)
        self.btn_fill.pack(side="left", padx=(6, 0))
        self.btn_hunt = ttk.Button(bar, text="Apply on this page", command=self.start_run)   # no Jobright
        self.btn_hunt.pack(side="left", padx=(6, 0))
        self.btn_stop = ttk.Button(bar, text="■  Stop", command=self.stop_run, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        self.last_resume = ""
        self.lbl_ready = tk.Label(bar, text="", font=("Segoe UI", 10, "bold"))
        self.lbl_ready.pack(side="left", padx=10)

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self._build_targets(self._tab("1 · Targets"))
        self._build_blake(self._tab("2 · Blake (Alt+Q)"))
        self._build_run(self._tab("3 · Run"))
        self._build_profile(self._tab("4 · Profile (autofill)"))
        self._build_email(self._tab("5 · Email (codes)"))
        self._build_history(self._tab("6 · History"))
        self._build_urls(self._tab("7 · URL list"))


        self.txt = tk.Text(root, height=7, font=("Consolas", 9), relief="flat", bg="#f6f6f6", state="disabled")
        self.txt.pack(fill="x")

    def _tab(self, title):
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text=title)
        self.tabs = getattr(self, "tabs", {})
        self.tabs[title] = f
        return f

    def _build_targets(self, root):
        ttk.Label(root, text="Target the two browsers", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, text="Click “Target”, then click the Chrome window (its tab strip or title bar is safest). "
                             "Esc cancels.", foreground=MUTED).pack(anchor="w", pady=(2, 6))

        c1 = self._card(root, "1", "Job description browser", JD_COLOR)
        self.lbl_jd = self._status(c1, "Not targeted")
        b1 = ttk.Frame(c1)
        b1.pack(anchor="w", pady=(6, 0))
        self.btn_jd = ttk.Button(b1, text="◎  Target job description browser", style="Big.TButton",
                                 command=lambda: self.start_pick("jd"))
        self.btn_jd.pack(side="left")
        ttk.Button(b1, text="Clear", command=lambda: self.clear("jd")).pack(side="left", padx=6)
        ttk.Button(b1, text="Set safe click spot", command=lambda: self.start_pick("jd_spot")).pack(side="left")
        ttk.Button(b1, text="No click", command=self._clear_jd_spot).pack(side="left", padx=6)
        self.lbl_spot = tk.Label(c1, text="", fg=MUTED, anchor="w")
        self.lbl_spot.pack(fill="x")
        self._show_spot()

        c2 = self._card(root, "2", "ChatGPT browser (resume generating)", GPT_COLOR)
        self.lbl_gpt = self._status(c2, "Not targeted")
        b2 = ttk.Frame(c2)
        b2.pack(anchor="w", pady=(6, 4))
        self.btn_gpt = ttk.Button(b2, text="◎  Target ChatGPT browser", style="Big.TButton",
                                  command=lambda: self.start_pick("gpt"))
        self.btn_gpt.pack(side="left")
        ttk.Button(b2, text="Clear", command=lambda: self.clear("gpt")).pack(side="left", padx=6)
        rows = ttk.Frame(c2)
        rows.pack(fill="x", pady=(4, 0))
        self.lbl_box = self._swatch_row(rows, BOX_COLOR, "Chat box", 0)
        self.lbl_btn = self._swatch_row(rows, BTN_COLOR, "Send button", 1)
        b3 = ttk.Frame(c2)
        b3.pack(anchor="w", pady=(6, 0))
        ttk.Button(b3, text="Unlock && detect again", command=self.redetect).pack(side="left")
        ttk.Button(b3, text="Pick chat box", command=lambda: self.start_pick("chat_box")).pack(side="left", padx=6)
        ttk.Button(b3, text="Pick send button", command=lambda: self.start_pick("send_button")).pack(side="left")
        ttk.Label(c2, foreground=MUTED, wraplength=720, text=(
            "Once found, the chat box and send button are LOCKED: they are never re-detected or moved "
            "(they stay anchored to the bottom-centre of the ChatGPT window, so moving or resizing it is fine). "
            "Only “Unlock & detect again” or “Pick …” changes them.")).pack(anchor="w", pady=(6, 0))
        self.lbl_copy = self._swatch_row(rows, COPY_COLOR, "Copy code", 2)
        self.var_show = tk.BooleanVar(value=True)
        ttk.Checkbutton(root, text="Show rectangles", variable=self.var_show,
                        command=self._toggle_show).pack(anchor="w", pady=(6, 0))
        ext = ttk.Frame(root)
        ext.pack(fill="x", pady=(8, 0))
        ttk.Label(ext, text="Chrome extension “Autobid Fill”:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.lbl_ext = tk.Label(ext, text="", anchor="w", justify="left")
        self.lbl_ext.pack(side="left", padx=6)
        self._ext_state = None

    def _build_blake(self, root):
        ttk.Label(root, text="Alt+Q with Blake", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, wraplength=760, justify="left", foreground=MUTED, text=(
            "Blake listens with the `keyboard` library, which ignores simulated Alt+key presses - so pressing "
            "Alt+Q from a program never reaches Blake. Autobid therefore runs Blake's Alt+Q itself, with Blake's "
            "own code: the ACTIVE profile's prompt.txt + “JOB_DESCRIPTION:” + the extracted job description, "
            "pasted into the ChatGPT chat box. Switch the profile card in Blake as usual - it is read at every run."
        )).pack(anchor="w", pady=(2, 10))
        self.var_blake = tk.BooleanVar(value=self.s.blake_mode)
        ttk.Checkbutton(root, text="Use Blake for Alt+Q (recommended)", variable=self.var_blake,
                        command=self.check_blake).pack(anchor="w")
        row = ttk.Frame(root)
        row.pack(fill="x", pady=8)
        ttk.Label(row, text="Blake folder").pack(side="left")
        self.var_blake_dir = tk.StringVar(value=self.s.blake_dir)
        ttk.Entry(row, textvariable=self.var_blake_dir).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=self._browse_blake).pack(side="left")
        ttk.Button(row, text="Check", command=self.check_blake).pack(side="left", padx=6)
        self.lbl_blake = tk.Label(root, text="", anchor="w", justify="left", wraplength=760)
        self.lbl_blake.pack(fill="x")
        rowo = ttk.Frame(root)
        rowo.pack(fill="x", pady=(10, 0))
        ttk.Label(rowo, text="PDF output folder (Alt+1)").pack(side="left")
        self.var_out = tk.StringVar(value=self.s.blake_output_root)
        ttk.Entry(rowo, textvariable=self.var_out, width=30).pack(side="left", padx=6)
        ttk.Label(rowo, text="→ <name>\\<Company>_<Role>\\resume.pdf, cover_letter.pdf", foreground=MUTED).pack(side="left")
        row2 = ttk.Frame(root)
        row2.pack(fill="x", pady=(14, 0))
        ttk.Label(row2, text="Without Blake, press these keys instead:  Alt+Q =").pack(side="left")
        self.var_keys = tk.StringVar(value=self.s.alt_q_keys)
        ttk.Entry(row2, textvariable=self.var_keys, width=10).pack(side="left", padx=6)
        ttk.Label(row2, text="Alt+1 =").pack(side="left")
        self.var_keys1 = tk.StringVar(value=self.s.alt_1_keys)
        ttk.Entry(row2, textvariable=self.var_keys1, width=10).pack(side="left", padx=6)
        self.after(200, lambda: self.check_blake(quiet=True))

    def _build_profile(self, root):
        ttk.Label(root, text="Profile for autofilling application forms", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, foreground=MUTED, wraplength=760, justify="left", text=(
            "Import profile.txt before running. Lines like “Phone: +1 555 0100” are used directly "
            "(name, email, phone, LinkedIn, location, work authorization, sponsorship, salary, notice …). "
            "Autobid reads ALL fields of the form first, answers what the profile states, then asks ChatGPT "
            "the remaining questions in one message (with the profile, the job and every option). "
            "Nothing is submitted.")).pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(root)
        row.pack(fill="x")
        ttk.Button(row, text="Import profile.txt …", style="Big.TButton", command=self.import_profile).pack(side="left")
        self.lbl_profile = tk.Label(row, text="No profile imported", fg=BAD, anchor="w")
        self.lbl_profile.pack(side="left", padx=10)
        opts = ttk.Frame(root)
        opts.pack(fill="x", pady=8)
        self.var_gptq = tk.BooleanVar(value=self.s.form_use_chatgpt)
        ttk.Checkbutton(opts, text="Ask ChatGPT the questions the profile cannot answer",
                        variable=self.var_gptq).pack(anchor="w")
        self.var_eeo = tk.BooleanVar(value=self.s.eeo_decline)
        ttk.Checkbutton(opts, text="Voluntary demographic questions (gender, race, veteran, disability): "
                                   "“decline to self-identify” unless the profile says otherwise",
                        variable=self.var_eeo).pack(anchor="w")
        self.var_overwrite = tk.BooleanVar(value=self.s.form_overwrite)
        ttk.Checkbutton(opts, text="Also change fields the page already filled in",
                        variable=self.var_overwrite).pack(anchor="w")
        self.var_submit = tk.BooleanVar(value=self.s.auto_submit)
        ttk.Checkbutton(opts, text="Submit the application automatically when the form is filled "
                                   "(errors are fixed and it is submitted again; security codes come from Outlook)",
                        variable=self.var_submit).pack(anchor="w")
        self.var_next = tk.BooleanVar(value=self.s.form_next_pages)
        ttk.Checkbutton(opts, text="Multi-page forms (Workday, iCIMS …): click “Save and Continue” / “Next” and fill "
                                   "the next page too, until the Submit page",
                        variable=self.var_next).pack(anchor="w")
        acc = ttk.LabelFrame(root, text=" Job-site account (Workday) – used to create the account and to sign in ")
        acc.pack(fill="x", pady=(0, 8))
        ttk.Label(acc, text="Email:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        self.var_site_email = tk.StringVar(value=self.s.site_email)
        ttk.Entry(acc, textvariable=self.var_site_email, width=36).grid(row=0, column=1, sticky="w")
        ttk.Label(acc, text="Password:").grid(row=0, column=2, sticky="w", padx=(14, 6))
        self.var_site_pw = tk.StringVar(value=self.s.site_password)
        self.ent_site_pw = ttk.Entry(acc, textvariable=self.var_site_pw, width=24, show="•")
        self.ent_site_pw.grid(row=0, column=3, sticky="w")
        self.var_show_pw = tk.BooleanVar(value=False)
        ttk.Checkbutton(acc, text="show", variable=self.var_show_pw,
                        command=lambda: self.ent_site_pw.configure(show="" if self.var_show_pw.get() else "•")
                        ).grid(row=0, column=4, padx=6)
        ttk.Label(acc, foreground=MUTED, text="Empty email = the email in profile.txt. Saved on this PC in config.json. "
                                             "Verification emails are read from Outlook (Email tab).").grid(
            row=1, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 4))
        for v in (self.var_site_email, self.var_site_pw):
            v.trace_add("write", lambda *_: self._save_account())
        pn = ttk.Panedwindow(root, orient="horizontal")
        pn.pack(fill="both", expand=True)
        left = ttk.Frame(pn)
        ttk.Label(left, text="Facts found (Key: value lines)").pack(anchor="w")
        self.facts_tree = ttk.Treeview(left, columns=("key", "value"), show="headings")
        self.facts_tree.heading("key", text="Key")
        self.facts_tree.heading("value", text="Value")
        self.facts_tree.column("key", width=160)
        self.facts_tree.pack(fill="both", expand=True)
        pn.add(left, weight=1)
        right = ttk.Frame(pn)
        ttk.Label(right, text="profile.txt").pack(anchor="w")
        self.txt_profile = ScrolledText(right, wrap="word", font=("Consolas", 9), relief="flat", state="disabled")
        self.txt_profile.pack(fill="both", expand=True)
        pn.add(right, weight=1)
        if self.s.profile_path and os.path.isfile(self.s.profile_path):
            self.after(100, lambda: self._load_profile(self.s.profile_path, quiet=True))

    # --------------------------------------------------------------------- history
    def _build_history(self, root):
        from .history import History, is_mistake
        self._is_mistake = is_mistake
        self.history = History(ROOT / "history")
        ttk.Label(root, text="Application history & mistakes", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, foreground=MUTED, wraplength=820, justify="left", text=(
            "Every application is saved with all its questions, options and answers. Answers a site rejected "
            "(red errors) are remembered and never given again; the answer that fixed it is used next time - "
            "on the same site first, then on any site.")).pack(anchor="w", pady=(2, 6))
        bar = ttk.Frame(root)
        bar.pack(fill="x")
        ttk.Button(bar, text="Refresh", command=self.history_refresh).pack(side="left")
        ttk.Button(bar, text="Open report", command=self.history_open).pack(side="left", padx=4)
        ttk.Button(bar, text="Open history folder", command=lambda: os.startfile(str(self.history.dir))
                   if hasattr(os, "startfile") else None).pack(side="left")
        ttk.Button(bar, text="Forget learned answers", command=self.history_forget).pack(side="left", padx=4)
        self.lbl_learned = ttk.Label(bar, foreground=MUTED)
        self.lbl_learned.pack(side="left", padx=10)
        pn = ttk.Panedwindow(root, orient="vertical")
        pn.pack(fill="both", expand=True, pady=(6, 0))
        cols = ("time", "site", "job", "result", "fields", "mistakes")
        self.hist_runs = ttk.Treeview(pn, columns=cols, show="headings", height=7)
        for c, w in zip(cols, (140, 90, 380, 110, 60, 70)):
            self.hist_runs.heading(c, text=c.title())
            self.hist_runs.column(c, width=w, stretch=(c == "job"))
        self.hist_runs.bind("<<TreeviewSelect>>", self._history_show)
        pn.add(self.hist_runs, weight=1)
        cols2 = ("page", "question", "type", "answer", "result", "error")
        self.hist_fields = ttk.Treeview(pn, columns=cols2, show="headings", height=12)
        for c, w in zip(cols2, (40, 330, 80, 220, 160, 260)):
            self.hist_fields.heading(c, text=c.title())
            self.hist_fields.column(c, width=w, stretch=(c in ("question", "error")))
        self.hist_fields.tag_configure("bad", background="#FDECEC")
        pn.add(self.hist_fields, weight=2)
        self._hist = []
        self.after(500, self.history_refresh)

    # ------------------------------------------------------------------ tab 7: the job URL list
    URL_COLORS = {"applied": "#E8F5E9", "failed": "#FDECEC", "skipped": "#F2F2F2", "running": "#E3F0FF",
                  "stopped": "#FFF6E0"}

    def _build_urls(self, root):
        from .jobhunt import UrlList
        self.urls = UrlList(ROOT / "history" / "url_list.json")
        ttk.Label(root, text="Job URL list", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, foreground=MUTED, wraplength=820, justify="left", text=(
            "Import a .txt file with job description URLs (one per line). ▶ Run opens them one by one in a new tab of "
            "the job description browser and applies. Applied → the tab is closed. Not finished → the tab stays open "
            "for you. LinkedIn jobs are skipped. Stop keeps the remaining URLs for the next Run.")).pack(anchor="w", pady=(2, 6))
        bar = ttk.Frame(root)
        bar.pack(fill="x")
        ttk.Button(bar, text="Import .txt …", command=self.urls_import).pack(side="left")
        ttk.Button(bar, text="Paste URLs", command=self.urls_paste).pack(side="left", padx=4)
        ttk.Button(bar, text="Retry failed", command=self.urls_retry).pack(side="left")
        ttk.Button(bar, text="Remove selected", command=self.urls_remove).pack(side="left", padx=4)
        ttk.Button(bar, text="Clear list", command=self.urls_clear).pack(side="left")
        ttk.Button(bar, text="Export…", command=self.urls_export).pack(side="left", padx=4)
        self.lbl_urls = ttk.Label(bar, foreground=MUTED)
        self.lbl_urls.pack(side="left", padx=10)
        box = ttk.Frame(root)
        box.pack(fill="both", expand=True, pady=(6, 0))
        cols = ("n", "status", "url", "job", "time", "note")
        self.url_tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="extended")
        for c, t, w in zip(cols, ("#", "Status", "URL", "Job", "Time", "Note"), (40, 80, 330, 200, 115, 260)):
            self.url_tree.heading(c, text=t)
            self.url_tree.column(c, width=w, stretch=c in ("url", "note"), anchor="center" if c == "n" else "w")
        for st, color in self.URL_COLORS.items():
            self.url_tree.tag_configure(st, background=color)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.url_tree.yview)
        self.url_tree.configure(yscrollcommand=sb.set)
        self.url_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.url_tree.bind("<Double-1>", self._url_open)
        self.after(300, self.urls_refresh)

    def urls_refresh(self):
        if not hasattr(self, "url_tree"):
            return
        sel = set(self.url_tree.selection())
        self.url_tree.delete(*self.url_tree.get_children())
        icon = {"applied": "✔ applied", "failed": "✖ failed", "skipped": "– skipped", "running": "▶ running",
                "stopped": "⏸ stopped", "pending": "pending"}
        with self.urls.lock:
            items = [dict(x) for x in self.urls.items]
        for i, x in enumerate(items):
            iid = str(i)
            self.url_tree.insert("", "end", iid=iid, tags=(x["status"],), values=(
                i + 1, icon.get(x["status"], x["status"]), x["url"], x.get("title", ""), x.get("time", ""),
                x.get("note", "")))
            if x["status"] == "running":
                self.url_tree.see(iid)
        for iid in sel:
            if self.url_tree.exists(iid):
                self.url_tree.selection_add(iid)
        c = self.urls.counts()
        self.lbl_urls.configure(text=f"{len(items)} URLs · {c['applied']} applied · {c['failed']} failed · "
                                     f"{c['skipped']} skipped · {c['pending']} to do")

    def _urls_add_text(self, text: str, source: str):
        from .jobhunt import urls_in_text
        urls = urls_in_text(text)
        if not urls:
            messagebox.showwarning("Autobid 2", "No URLs (http:// or https://) found.")
            return
        new = self.urls.add(urls, source)
        self.urls_refresh()
        d = getattr(self.urls, "last_add", {"in_list": 0, "in_file": 0})
        msg = (f"{len(urls)} URL(s) read from {source}.\n\n"
               f"✔ {new} new job(s) added to the list.\n"
               f"– {d['in_list']} already in the list (not added again).\n"
               f"– {d['in_file']} repeated inside the file (added once).")
        self.log("URL list: " + msg.replace("\n\n", " ").replace("\n", " "))
        messagebox.showinfo("Autobid 2", msg)

    def urls_import(self):
        path = filedialog.askopenfilename(title="Job description URLs (.txt)",
                                          filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            try:
                text = Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                messagebox.showerror("Autobid 2", str(e))
                return
            self._urls_add_text(text, Path(path).name)

    def urls_paste(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ""
        self._urls_add_text(text, "clipboard")

    def _url_busy(self) -> bool:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Autobid 2", "Press Stop first.")
            return True
        return False

    def urls_retry(self):
        if not self._url_busy():
            n = self.urls.retry_failed()
            self.urls_refresh()
            self.log(f"URL list: {n} failed / skipped URL(s) will run again.")

    def urls_remove(self):
        if self._url_busy():
            return
        with self.urls.lock:
            urls = [self.urls.items[int(i)]["url"] for i in self.url_tree.selection() if int(i) < len(self.urls.items)]
        self.urls.remove(urls)
        self.urls_refresh()

    def urls_clear(self):
        if not self._url_busy() and messagebox.askyesno("Autobid 2", "Remove every URL (and its status) from the list?"):
            self.urls.clear()
            self.urls_refresh()

    def urls_export(self):
        path = filedialog.asksaveasfilename(title="Save the URL list with its results", defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv"), ("Text", "*.txt")])
        if not path:
            return
        import csv
        with self.urls.lock:
            items = [dict(x) for x in self.urls.items]
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["url", "status", "job", "time", "note", "tries"])
            for x in items:
                w.writerow([x["url"], x["status"], x.get("title", ""), x.get("time", ""), x.get("note", ""), x.get("tries", 0)])

    def _url_open(self, _e=None):
        sel = self.url_tree.selection()
        if sel:
            import webbrowser
            webbrowser.open(self.url_tree.item(sel[0], "values")[2])

    def history_refresh(self):
        self._hist = self.history.runs()
        self.hist_runs.delete(*self.hist_runs.get_children())
        for i, r in enumerate(self._hist):
            res = "submitted" if r.get("submitted") else r.get("status", "")
            self.hist_runs.insert("", "end", iid=str(i), values=(
                str(r.get("time", "")).replace("T", " ")[:16], r.get("site", ""), r.get("job", ""), res,
                len(r.get("form") or []), r.get("mistakes", 0)))
        n = len([k for k in self.history.data if not k.startswith("*|")])
        fixed = len([k for k, v in self.history.data.items() if not k.startswith("*|") and v.get("good") not in (None, "")])
        self.lbl_learned.configure(text=f"{n} questions with past mistakes · {fixed} with a learned fix")

    def _history_show(self, _e=None):
        sel = self.hist_runs.selection()
        if not sel:
            return
        r = self._hist[int(sel[0])]
        self.hist_fields.delete(*self.hist_fields.get_children())
        for row in r.get("form") or []:
            self.hist_fields.insert("", "end", values=(row.get("page", 1), row.get("question", ""), row.get("type", ""),
                                                       row.get("answer", ""), row.get("status", ""), row.get("error", "")),
                                    tags=("bad",) if self._is_mistake(row) else ())

    def history_open(self):
        sel = self.hist_runs.selection()
        r = self._hist[int(sel[0])] if sel else (self._hist[0] if self._hist else None)
        if r and r.get("report"):
            import webbrowser
            webbrowser.open(Path(r["report"]).as_uri())

    def history_forget(self):
        if messagebox.askyesno("Forget learned answers", "Forget every answer Autobid learned from past mistakes?\n"
                                                         "(The application history stays.)"):
            self.history.forget()
            self.history_refresh()

    # --------------------------------------------------------------------- email
    def _build_email(self, root):
        self.mailbox = None
        self.mail_flow = None
        self.mail_q: "queue.Queue" = queue.Queue()
        ttk.Label(root, text="Outlook – verification codes", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(root, foreground=MUTED, wraplength=760, justify="left", text=(
            "Some applications email you a verification / security code. Connect Outlook and Autobid reads your "
            "Inbox AND Junk folder, finds the newest code and types it into the form by itself (it waits up to "
            "3 minutes for the email). Microsoft does not allow passwords for this, so you sign in once in the "
            "browser.")).pack(anchor="w", pady=(2, 8))
        how = ttk.Frame(root)
        how.pack(fill="x")
        self.var_mail = tk.StringVar(value=self.s.mail_method)
        ttk.Radiobutton(how, text="Outlook in Chrome – easiest, no setup: keep outlook.live.com open and signed in "
                                  "in a Chrome tab (needs the Autobid Fill extension)", value="web",
                        variable=self.var_mail).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(how, text="Microsoft Graph sign-in (needs your own app registration – see “How do I get this?”)",
                        value="graph", variable=self.var_mail).grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(how, text="     Application (client) ID:").grid(row=5, column=0, sticky="w")
        self.var_client = tk.StringVar(value=self.s.graph_client_id)
        ttk.Entry(how, textvariable=self.var_client, width=42).grid(row=5, column=1, sticky="w", padx=4)
        ttk.Button(how, text="How do I get this?", command=self._mail_help).grid(row=5, column=2, sticky="w")
        ttk.Radiobutton(how, text="Classic Outlook desktop app on this PC (not the new Outlook)", value="outlook",
                        variable=self.var_mail).grid(row=6, column=0, columnspan=3, sticky="w", pady=(4, 0))
        row = ttk.Frame(root)
        row.pack(fill="x", pady=8)
        ttk.Button(row, text="Connect Outlook", style="Big.TButton", command=self.mail_connect).pack(side="left")
        ttk.Button(row, text="Refresh", command=self.mail_refresh).pack(side="left", padx=4)
        ttk.Button(row, text="Find code", command=self.mail_find_code).pack(side="left")
        ttk.Button(row, text="Sign out", command=self.mail_sign_out).pack(side="left", padx=4)
        self.lbl_mail = tk.Label(row, text="Not connected", fg=BAD, anchor="w", font=("Segoe UI", 10, "bold"))
        self.lbl_mail.pack(side="left", padx=10)
        self.mail_code = tk.Entry(root, font=("Consolas", 13, "bold"), relief="flat", bg="#FFF8E1",
                                  readonlybackground="#FFF8E1", state="readonly")
        self.mail_code.pack(fill="x", pady=(0, 6))
        cols = ("folder", "time", "from", "subject")
        self.mail_tree = ttk.Treeview(root, columns=cols, show="headings", height=8)
        for c, w in zip(cols, (60, 120, 220, 420)):
            self.mail_tree.heading(c, text=c.title())
            self.mail_tree.column(c, width=w, stretch=(c == "subject"))
        self.mail_tree.pack(fill="both", expand=True)
        self.mail_tree.bind("<<TreeviewSelect>>", self._mail_show)
        self.mail_body = ScrolledText(root, height=8, wrap="word", font=("Consolas", 9), relief="flat", state="disabled")
        self.mail_body.pack(fill="both", expand=True, pady=(6, 0))
        self.mails = []
        self._mail_connecting = False
        self.after(300, self._mail_poll)
        self.after(5000, self._mail_auto)
        if self.s.mail_method == "web" or (self.s.mail_method == "graph" and self.s.graph_client_id) \
                or self.s.mail_method == "outlook":
            self.after(800, lambda: self.mail_connect(silent=True))

    def _mail_help(self):
        messagebox.showinfo("Microsoft Graph – one-time setup", (
            "Easier: choose “Outlook in Chrome” instead – it needs no setup.\n\n"
            "A personal account (outlook.com / hotmail) can only register an app if it has an Azure directory. "
            "Without one, Microsoft shows “Selected user account does not exist in tenant 'Microsoft Services'”. "
            "Signing up for a free Azure account at azure.microsoft.com/free creates that directory.\n\n"
            "1. Open https://entra.microsoft.com (sign in with any Microsoft account) → App registrations → "
            "New registration.\n"
            "2. Name: Autobid. Supported account types: “Accounts in any organizational directory and personal "
            "Microsoft accounts”. Leave Redirect URI empty → Register.\n"
            "3. Authentication → Advanced settings → “Allow public client flows” = Yes → Save.\n"
            "4. API permissions → Add → Microsoft Graph → Delegated → Mail.Read (User.Read is already there).\n"
            "5. Copy “Application (client) ID” from Overview into Autobid and click “Sign in to Outlook”.\n\n"
            "Autobid shows a short code; enter it on microsoft.com/devicelogin and sign in with the mailbox "
            "that receives your job emails. The sign-in is remembered in mail_token.json."))

    def _mail_make(self):
        from .mail import GraphMailbox, OutlookDesktop
        self.s.mail_method = self.var_mail.get()
        self.s.graph_client_id = self.var_client.get().strip()
        save_settings(self.s)
        if self.s.mail_method == "outlook":
            return OutlookDesktop()
        if self.s.mail_method == "web":
            from .mail import WebOutlook
            return WebOutlook(self.bridge if self.bridge_ok else None)
        return GraphMailbox(self.s.graph_client_id, str(ROOT / "mail_token.json"), self.s.graph_authority)

    def _mail_bg(self, fn, *a):
        threading.Thread(target=lambda: self.mail_q.put(fn(*a)), daemon=True).start()

    def mail_connect(self, silent: bool = False):
        try:
            box = self._mail_make()
        except Exception as e:  # noqa: BLE001
            self.lbl_mail.configure(text=f"✖ {e}", fg=BAD)
            return

        def work():
            try:
                who = box.account()
                if box.name == "Outlook in Chrome":
                    box.messages("inbox", 3)
                    return ("ok", box, box.account())
                if who or box.name == "Classic Outlook":
                    box.messages("inbox", 1)                       # really works?
                    return ("ok", box, who)
                if silent:
                    return ("state", "Not signed in", BAD)
                flow = box.start_sign_in()
                self.mail_q.put(("code", flow))
                return ("ok", box, box.finish_sign_in(flow))
            except Exception as e:  # noqa: BLE001
                return ("state", f"✖ {e}", BAD)
        self.lbl_mail.configure(text="Connecting …", fg="#0B63C5")
        self._mail_connecting = True
        self._mail_bg(work)

    def mail_sign_out(self):
        try:
            if self.mailbox and hasattr(self.mailbox, "sign_out"):
                self.mailbox.sign_out()
        finally:
            self.mailbox = None
            self.mail_tree.delete(*self.mail_tree.get_children())
            self.lbl_mail.configure(text="Not connected", fg=BAD)

    def mail_refresh(self):
        box = self.mailbox
        if not box:
            self.lbl_mail.configure(text="Sign in first", fg=BAD)
            return

        def work():
            try:
                from .mail import recent_mails
                return ("mails", recent_mails(box, 25))
            except Exception as e:  # noqa: BLE001
                return ("state", f"✖ {e}", BAD)
        self._mail_bg(work)

    def mail_find_code(self):
        from .mail import find_verification
        import datetime as _dt
        since = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=2)
        found = find_verification(self.mails, since)
        self.mail_code.configure(state="normal")
        self.mail_code.delete(0, "end")
        if found:
            f = found[0]
            self.mail_code.insert(0, f"{f.value}     ← {f.mail.subject} ({f.mail.folder}, {f.mail.received.astimezone():%H:%M})")
            if f.kind == "code":
                self.clipboard_clear()
                self.clipboard_append(f.value)
                self.log(f"Verification code {f.value} copied to the clipboard.", OK)
        else:
            self.mail_code.insert(0, "No verification code in the last 2 hours (Inbox + Junk) – click Refresh.")
        self.mail_code.configure(state="readonly")

    def _mail_show(self, _e=None):
        sel = self.mail_tree.selection()
        if sel:
            m = self.mails[int(sel[0])]
            self._set_text(self.mail_body, f"From: {m.sender} <{m.address}>\nSubject: {m.subject}\n"
                                           f"Folder: {m.folder}\n\n{m.body or m.preview}")

    def _mail_auto(self):
        """Read Inbox + Junk by itself: connect when possible, then refresh every N seconds."""
        every = max(20.0, float(self.s.mail_auto_refresh or 0))
        if self.s.mail_auto_refresh:
            w = getattr(self, "worker", None)
            busy = w is not None and w.is_alive()               # a run reads the mail itself
            if self.mailbox is None and not self._mail_connecting:
                if self.s.mail_method == "web" and self.bridge_ok and self._outlook_tab_open():
                    self.mail_connect(silent=True)
                elif self.s.mail_method == "graph" and self.s.graph_client_id or self.s.mail_method == "outlook":
                    self.mail_connect(silent=True)
            elif self.mailbox is not None and not busy:
                self.mail_refresh()
        self.after(int(every * 1000), self._mail_auto)

    def _outlook_tab_open(self) -> bool:
        from .mail import OUTLOOK_URL
        now = time.time()
        return any(re.search(OUTLOOK_URL, f.get("url") or "", re.I) and now - f.get("seen", 0) < 75
                   for f in list(self.bridge.frames.values()))

    def _mail_poll(self):
        while not self.mail_q.empty():
            msg = self.mail_q.get_nowait()
            if msg[0] == "code":
                flow = msg[1]
                self.lbl_mail.configure(text=f"Go to {flow['verification_uri']} and enter  {flow['user_code']}", fg="#0B63C5")
                self.clipboard_clear()
                self.clipboard_append(flow["user_code"])
                try:
                    import webbrowser
                    webbrowser.open(flow["verification_uri"])
                except Exception:  # noqa: BLE001
                    pass
                self.log(f"Outlook sign-in: enter code {flow['user_code']} (copied) on {flow['verification_uri']}", OK)
            elif msg[0] == "ok":
                self._mail_connecting = False
                self.mailbox = msg[1]
                self.lbl_mail.configure(text=f"✔ Connected ({msg[1].name}) {msg[2]}", fg=OK)
                self.mail_refresh()
            elif msg[0] == "mails":
                self.mails = msg[1]
                self.mail_tree.delete(*self.mail_tree.get_children())
                for i, m in enumerate(self.mails):
                    self.mail_tree.insert("", "end", iid=str(i), values=(
                        m.folder, f"{m.received.astimezone():%m-%d %H:%M}" if m.received.year > 1971 else "earlier", m.sender or m.address, m.subject))
            elif msg[0] == "state":
                self._mail_connecting = False
                if self.mailbox is None or not str(msg[1]).startswith("Not signed in"):
                    self.lbl_mail.configure(text=msg[1], fg=msg[2])
        self.after(300, self._mail_poll)

    def _save_account(self):
        self.s.site_email = self.var_site_email.get().strip()
        self.s.site_password = self.var_site_pw.get()
        save_settings(self.s)

    def import_profile(self):
        path = filedialog.askopenfilename(title="Import profile.txt",
                                          filetypes=[("Text", "*.txt"), ("All files", "*.*")])
        if path:
            self._load_profile(path)

    def _load_profile(self, path: str, quiet: bool = False):
        try:
            prof = load_profile(path)
        except OSError as e:
            messagebox.showerror("Autobid 2", f"Cannot read {path}:\n{e}")
            return
        self.profile = prof
        self.s.profile_path = path
        save_settings(self.s)
        self._set_text(self.txt_profile, prof.text)
        self.facts_tree.delete(*self.facts_tree.get_children())
        for k, v in prof.facts.items():
            self.facts_tree.insert("", "end", values=(k, v))
        name = prof.full_name or "(no Name: line)"
        self.lbl_profile.configure(text=f"✔ {os.path.basename(path)} · {name} · {len(prof.facts)} facts", fg=OK)
        if not quiet:
            self.log(f"Profile imported: {path} ({len(prof.facts)} facts)", OK)

    def start_autofill(self):
        """Read the whole form, decide every answer, fill it, check it (steps 18-21)."""
        if self.worker and self.worker.is_alive():
            return
        if not self.jd:
            messagebox.showwarning("Autobid 2", "Target the job description browser first (tab 1).")
            self.nb.select(0)
            return
        if not self.profile:
            messagebox.showwarning("Autobid 2", "Import profile.txt first (tab 4).")
            self.nb.select(3)
            return
        self._collect()
        self._start_runner(start_at="site_flow", dry_run=False, title="Autofilling the application form")

    def _build_run(self, root):
        tree = ttk.Treeview(root, columns=("step", "status", "time", "detail"), show="headings", height=len(STEPS))
        for col, text, width, stretch in (("step", "Step", 270, False), ("status", "Status", 90, False),
                                          ("time", "Time", 55, False), ("detail", "Detail", 300, True)):
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor="w", stretch=stretch)
        for status, color in (("pending", MUTED), ("running", "#0B63C5"), ("done", OK),
                              ("failed", BAD), ("skipped", "#9E9E9E")):
            tree.tag_configure(status, foreground=color)
        tree.pack(fill="x")
        self.tree = tree
        self._reset_steps()
        self.var_click = tk.BooleanVar(value=self.s.bid_attach)
        ttk.Checkbutton(root, text="Bid: click the resume button, choose the PDF, click Open, check it is attached "
                                   "(off = only find and outline the button)",
                        variable=self.var_click).pack(anchor="w", pady=(6, 0))
        self.var_trim = tk.BooleanVar(value=self.s.trim_jd)
        ttk.Checkbutton(root, text="Cut “similar jobs” / footer clutter from the job page",
                        variable=self.var_trim).pack(anchor="w", pady=(6, 4))
        inner = ttk.Notebook(root)
        inner.pack(fill="both", expand=True)
        self.txt_jd = self._text_page(inner, "Job description")
        self.txt_prompt = self._text_page(inner, "Pasted into ChatGPT")
        self.txt_json = self._text_page(inner, "Generated JSON")
        self.txt_ocr = self._text_page(inner, "Page text (what Autobid read)")
        ff = ttk.Frame(inner)
        cols = (("question", "Question", 300), ("type", "Type", 90), ("answer", "Answer", 240),
                ("source", "From", 75), ("status", "Status", 150))
        self.form_tree = ttk.Treeview(ff, columns=[c[0] for c in cols], show="headings")
        for c, t, w in cols:
            self.form_tree.heading(c, text=t)
            self.form_tree.column(c, width=w, anchor="w", stretch=(c in ("question", "answer")))
        self.form_tree.tag_configure("req_missing", foreground=BAD)
        self.form_tree.tag_configure("failed", foreground=BAD)
        self.form_tree.tag_configure("ok", foreground=OK)
        sb = ttk.Scrollbar(ff, orient="vertical", command=self.form_tree.yview)
        self.form_tree.configure(yscrollcommand=sb.set)
        self.form_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        inner.add(ff, text="Form")
        self.form_tab = ff
        self.inner_nb = inner
        self.lbl_jd_info = tk.Label(root, text="", fg=MUTED, anchor="w")
        self.lbl_jd_info.pack(fill="x")
        frow = ttk.Frame(root)
        frow.pack(fill="x", pady=(4, 0))
        self.lbl_files = tk.Label(frow, text="", fg=OK, anchor="w", justify="left")
        self.lbl_files.pack(side="left", fill="x", expand=True)
        self.btn_folder = ttk.Button(frow, text="Open PDF folder", command=self._open_output, state="disabled")
        self.btn_folder.pack(side="right")
        self.btn_debug = ttk.Button(frow, text="Open debug pictures", command=self._open_debug, state="disabled")
        self.btn_debug.pack(side="right", padx=6)
        self.debug_dir = ""
        self.output_dir = ""

    @staticmethod
    def _text_page(nb, title):
        f = ttk.Frame(nb)
        t = ScrolledText(f, wrap="word", font=("Consolas", 9), relief="flat", state="disabled")
        t.pack(fill="both", expand=True)
        nb.add(f, text=title)
        return t

    @staticmethod
    def _set_text(widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def _reset_steps(self):
        self.tree.delete(*self.tree.get_children())
        for key, label in STEPS:
            self.tree.insert("", "end", iid=key, values=(label, "•  pending", "", ""), tags=("pending",))

    def _card(self, parent, num, title, color):
        outer = tk.Frame(parent, bg=color, padx=3, pady=3)
        outer.pack(fill="x", pady=6)
        inner = ttk.Frame(outer, padding=10)
        inner.pack(fill="both")
        ttk.Label(inner, text=f"{num} · {title}", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        return inner

    def _status(self, parent, text):
        lbl = tk.Label(parent, text=text, fg=MUTED, anchor="w", justify="left", wraplength=640)
        lbl.pack(fill="x")
        return lbl

    def _swatch_row(self, parent, color, name, row):
        tk.Frame(parent, bg=color, width=14, height=14).grid(row=row, column=0, padx=(0, 6), pady=2)
        ttk.Label(parent, text=name, width=12).grid(row=row, column=1, sticky="w")
        lbl = tk.Label(parent, text="—", fg=MUTED, anchor="w")
        lbl.grid(row=row, column=2, sticky="w")
        return lbl

    # ------------------------------------------------------------------ helpers
    def log(self, msg: str, color: str = "#222222"):
        self.txt.configure(state="normal")
        tag = f"c{color}"
        self.txt.tag_configure(tag, foreground=color)
        self.txt.insert("end", time.strftime("[%H:%M:%S] ") + msg + "\n", tag)
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _overlay_hwnds(self) -> set[int]:
        return {ov.hwnd for ov in (self.ov_jd, self.ov_gpt) if ov.hwnd}

    def _own_hwnds(self) -> set[int]:
        hw = self._overlay_hwnds()
        try:
            hw.add(int(self.wm_frame(), 16))
        except (tk.TclError, ValueError):
            pass
        return hw

    def _toggle_show(self):
        for ov in (self.ov_jd, self.ov_gpt):
            ov.set_enabled(self.var_show.get())

    # --------------------------------------------------------------- targeting
    def start_pick(self, kind: str):
        if self.picker and self.picker.active:
            self.picker.cancel()
        if kind == "jd_spot" and not self.jd:
            messagebox.showinfo("Autobid 2", "Target the job description browser first.")
            return
        if kind in ("chat_box", "send_button") and not self.gpt:
            messagebox.showinfo("Autobid 2", "Target the ChatGPT browser first.")
            return
        prompts = {
            "jd": ("Click the Chrome window with the JOB DESCRIPTION …", JD_COLOR),
            "gpt": ("Click the Chrome window with CHATGPT …", GPT_COLOR),
            "chat_box": ("Click inside ChatGPT's chat box …", BOX_COLOR),
            "send_button": ("Click ChatGPT's send button …", BTN_COLOR),
            "jd_spot": ("Click an EMPTY part of the job page (no link, no button) …", JD_COLOR),
        }
        text, color = prompts[kind]
        self.lbl_ready.configure(text=text + "  (Esc = cancel)", fg=color)
        self.log(text)
        self.picker = ClickPicker(self, self._own_hwnds,
                                  on_pick=lambda h, pt: self._picked(kind, h, pt),
                                  on_cancel=lambda: self._pick_cancelled(kind))

    def _pick_cancelled(self, kind):
        self.log("Targeting cancelled.", MUTED)
        self._update_ready()

    def _picked(self, kind: str, hwnd: int, pt: tuple[int, int]):
        info = W.window_info(hwnd)
        if kind == "jd_spot":
            if not self.jd or hwnd != self.jd.hwnd:
                self.log("That click was not inside the job description browser.", BAD)
            else:
                l, t, r, b = W.visible_rect(hwnd)
                self.s.jd_click = [round((pt[0] - l) / max(1, r - l), 4), round((pt[1] - t) / max(1, b - t), 4)]
                save_settings(self.s)
                self._show_spot()
                self.log("Safe click spot saved for the job description browser.", OK)
            self._update_ready()
            return
        if kind in ("chat_box", "send_button"):
            if not self.gpt or hwnd != self.gpt.hwnd:
                self.log("That click was not inside the ChatGPT browser.", BAD)
                self._update_ready()
                return
            self._manual_pick(kind, pt)
            return
        if not info:
            return
        if not info.is_chromium:
            if not messagebox.askyesno("Autobid 2", f"“{info.title}” does not look like a Chrome window.\n"
                                                     "Use it anyway?"):
                self._update_ready()
                return
        other = self.gpt if kind == "jd" else self.jd
        if other and other.hwnd == hwnd:
            messagebox.showwarning("Autobid 2", "This window is already targeted for the other role.\n"
                                                "Use two separate Chrome windows (drag a tab out to make one).")
            self._update_ready()
            return
        if kind == "jd":
            self.jd = info
            self.ov_jd.attach(hwnd)
            self.lbl_jd.configure(text=f"✔ {info.title}", fg=OK)
            self.log(f"Job description browser: {info.title}", OK)
        else:
            self.gpt = info
            self._unlock()
            self.det = Detection()
            self.ov_gpt.attach(hwnd)
            self.lbl_gpt.configure(text=f"✔ {info.title}", fg=OK)
            self.log(f"ChatGPT browser: {info.title}", OK)
            self.after(350, lambda: self.detect(force=True))
        self._update_ready()

    def clear(self, kind: str):
        if kind == "jd":
            self.jd = None
            self.ov_jd.attach(None)
            self.lbl_jd.configure(text="Not targeted", fg=MUTED)
        else:
            self.gpt = None
            self.det = Detection()
            self._unlock()
            self.ov_gpt.attach(None)
            self.lbl_gpt.configure(text="Not targeted", fg=MUTED)
            self._show_detection()
        self._update_ready()

    # --------------------------------------------------------------- detection
    def _capture_gpt(self) -> tuple[Image.Image, tuple[int, int, int, int]]:
        rect = W.visible_rect(self.gpt.hwnd)
        hide = not self.ov_gpt.capture_excluded
        if hide:                                   # older Windows: hide our lines while capturing
            self.ov_gpt.hide_temporarily()
            self.update_idletasks()
            time.sleep(0.06)
        img = ImageGrab.grab(bbox=rect, all_screens=True)
        return img, rect

    def detect(self, force: bool = False, bring_front: bool = False):
        if not self.gpt or self.detecting:
            return
        if not W.is_showing(self.gpt.hwnd):
            if force:
                self.log("ChatGPT browser is minimized or closed.", BAD)
            return
        if bring_front:
            W.activate(self.gpt.hwnd)
            self.after(300, lambda: self.detect(force=True))
            return
        if W.foreground() != self.gpt.hwnd and not force:
            return
        if self._fully_locked():
            return
        self.detecting = True
        try:
            img, rect = self._capture_gpt()
        except Exception as e:  # noqa: BLE001
            self.detecting = False
            self.log(f"Screenshot failed: {e}", BAD)
            return

        def work():
            try:
                det = detect_chatgpt(img, self.templates)
            except Exception as e:  # noqa: BLE001
                det = Detection(notes=[f"detection error: {e}"])
            self.results.put((det, force, rect))
        threading.Thread(target=work, daemon=True).start()

    def _detected(self, det: Detection, announce: bool, rect):
        self.detecting = False
        self.last_detect = time.time()
        self.det = det
        if announce:
            for n in det.notes:
                self.log(f"Detect: {n}", MUTED)
        ww, wh = rect[2] - rect[0], rect[3] - rect[1]
        for kind, r in (("chat_box", det.chat_box), ("send_button", det.send_button)):
            if r and kind not in self.locks:
                self.locks[kind] = anchor(r, ww, wh)
                self.lock_src[kind] = "detected"
                self.log(f"Locked: {'chat box' if kind == 'chat_box' else 'send button'}.", OK)
        self._show_detection()
        self._update_ready()

    def _unlock(self):
        self.locks.clear()
        self.lock_src.clear()
        self.copy_rect = None

    def _gpt_by_extension(self) -> bool:
        """ChatGPT is driven by the extension (no locks, no mouse needed)."""
        return bool(self.s.chatgpt_via_extension and self.s.blake_mode)

    def _fully_locked(self) -> bool:
        return "chat_box" in self.locks and "send_button" in self.locks

    def redetect(self):
        if not self.gpt:
            return
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Autobid 2", "Wait until the run has finished.")
            return
        self._unlock()
        self.log("Unlocked - detecting the chat box and send button again ...")
        self._show_detection()
        self.detect(force=True, bring_front=True)

    def _gpt_size(self):
        l, t, r, b = W.visible_rect(self.gpt.hwnd)
        return r - l, b - t

    def _manual_pick(self, kind: str, pt: tuple[int, int]):
        try:
            img, rect = self._capture_gpt()
        except Exception as e:  # noqa: BLE001
            self.log(f"Screenshot failed: {e}", BAD)
            return
        rel = (pt[0] - rect[0], pt[1] - rect[1])
        r = detect_near(img, rel, kind)
        self.locks[kind] = anchor(r, rect[2] - rect[0], rect[3] - rect[1])
        self.lock_src[kind] = "picked"
        self.log(f"Locked: {'chat box' if kind == 'chat_box' else 'send button'} picked by you {r}", OK)
        self._show_detection()
        self._update_ready()

    def current_rects(self) -> tuple[Optional[tuple], Optional[tuple]]:
        if not self.gpt or not self.locks:
            return None, None
        try:
            ww, wh = self._gpt_size()
        except RuntimeError:
            return None, None
        box = resolve(self.locks["chat_box"], ww, wh) if "chat_box" in self.locks else None
        btn = resolve(self.locks["send_button"], ww, wh) if "send_button" in self.locks else None
        return box, btn

    def _show_detection(self):
        box, btn = self.current_rects()
        boxes = []
        if box:
            boxes.append(Box(box, BOX_COLOR, "CHAT BOX"))
            self.lbl_box.configure(text=f"locked ({self.lock_src.get('chat_box')}) · {box[2]}x{box[3]}", fg=OK)
        else:
            self.lbl_box.configure(text="not found yet" if self.gpt else "-", fg=BAD if self.gpt else MUTED)
        if btn:
            boxes.append(Box(btn, BTN_COLOR, "SEND"))
            self.lbl_btn.configure(text=f"locked ({self.lock_src.get('send_button')}) · {btn[2]}x{btn[3]}", fg=OK)
        else:
            self.lbl_btn.configure(text="not found yet" if self.gpt else "-", fg=BAD if self.gpt else MUTED)
        if self.copy_rect:
            boxes.append(Box(self.copy_rect, COPY_COLOR, "COPY"))
            self.lbl_copy.configure(text=f"found · {self.copy_rect[2]}x{self.copy_rect[3]} "
                                         f"at ({self.copy_rect[0]}, {self.copy_rect[1]})", fg=OK)
        else:
            self.lbl_copy.configure(text="found after ChatGPT answers (during Run)", fg=MUTED)
        self.ov_gpt.set_boxes(boxes)

    def _update_ready(self):
        if self.run_started:
            return
        box, btn = self.current_rects()
        if self.jd and self.gpt and box and btn:
            self.lbl_ready.configure(text="✔ Ready — press Run", fg=OK)
        else:
            missing = [n for n, v in (("job description browser", self.jd), ("ChatGPT browser", self.gpt),
                                      ("chat box", box), ("send button", btn)) if not v]
            self.lbl_ready.configure(text="Missing: " + ", ".join(missing), fg=BAD)

    # ---------------------------------------------------------------- jd spot
    def _show_spot(self):
        if self.s.jd_click:
            self.lbl_spot.configure(text=f"Before Ctrl+A, click the saved safe spot "
                                         f"({self.s.jd_click[0]:.2f}, {self.s.jd_click[1]:.2f} of the window).")
        else:
            self.lbl_spot.configure(text="Before Ctrl+A: no click (the page keeps the focus it had). "
                                         "Set a safe click spot if copying picks up the address bar.")

    def _clear_jd_spot(self):
        self.s.jd_click = []
        save_settings(self.s)
        self._show_spot()

    # ------------------------------------------------------------------ blake
    def _collect(self):
        self.s.blake_mode = bool(self.var_blake.get())
        self.s.blake_dir = self.var_blake_dir.get().strip()
        self.s.alt_q_keys = self.var_keys.get().strip() or "alt+q"
        self.s.alt_1_keys = self.var_keys1.get().strip() or "alt+1"
        self.s.blake_output_root = self.var_out.get().strip() or r"D:\@Profiles"
        self.s.trim_jd = bool(self.var_trim.get())
        self.s.bid_attach = bool(self.var_click.get())
        self.s.form_use_chatgpt = bool(self.var_gptq.get())
        self.s.eeo_decline = bool(self.var_eeo.get())
        self.s.form_overwrite = bool(self.var_overwrite.get())
        self.s.form_next_pages = bool(self.var_next.get())
        self.s.auto_submit = bool(self.var_submit.get())
        self.s.site_email = self.var_site_email.get().strip()
        self.s.site_password = self.var_site_pw.get()
        save_settings(self.s)

    def _browse_blake(self):
        path = filedialog.askdirectory(title="Choose the Blake folder (contains html_export.py)",
                                       initialdir=self.var_blake_dir.get() or None)
        if path:
            self.var_blake_dir.set(str(Path(path)))
            self.check_blake()

    def check_blake(self, quiet: bool = False) -> bool:
        self._collect()
        if not self.s.blake_mode:
            self.lbl_blake.configure(text=f"Off - Autobid will press {self.s.alt_q_keys.upper()} itself "
                                          "(Blake will NOT react to it).", fg="#B26B00")
            return True
        try:
            text = BlakeBridge(self.s.blake_dir, self.s.blake_output_root).describe()
        except BlakeError as e:
            self.lbl_blake.configure(text=f"✖ {e}", fg=BAD)
            if not quiet:
                self.log(f"Blake: {e}", BAD)
            return False
        except Exception as e:  # noqa: BLE001
            self.lbl_blake.configure(text=f"✖ Blake error: {e}", fg=BAD)
            return False
        self.lbl_blake.configure(text=f"✔ {text}", fg=OK)
        if not quiet:
            self.log(f"Blake ready: {text}", OK)
        return True

    # -------------------------------------------------------------------- run
    def start_run(self):
        if self.worker and self.worker.is_alive():
            return
        if not (self.jd and self.gpt):
            messagebox.showwarning("Autobid 2", "Target both browsers first (tab 1).")
            self.nb.select(0)
            return
        self._collect()
        if self.s.blake_mode and not self.check_blake(quiet=True):
            messagebox.showerror("Autobid 2", "Blake is not ready:\n\n" + self.lbl_blake.cget("text"))
            self.nb.select(1)
            return
        if not self._fully_locked() and not self._gpt_by_extension():
            messagebox.showwarning("Autobid 2", "The chat box and send button are not locked yet (tab 1).")
            self.nb.select(0)
            return
        self.copy_rect = None
        self._show_detection()
        self._set_text(self.txt_json, "")
        self.lbl_files.configure(text="")
        self.btn_folder.configure(state="disabled")
        self._set_text(self.txt_jd, "")
        self._set_text(self.txt_prompt, "")
        self.lbl_jd_info.configure(text="")
        self._start_runner(dry_run=not self.s.bid_attach, title="Run started")

    def start_attach(self):
        """Find + outline the resume / CV button on the job page (no click, no PDF needed)."""
        if self.worker and self.worker.is_alive():
            return
        if not self.jd:
            messagebox.showwarning("Autobid 2", "Target the job description browser first (tab 1).")
            self.nb.select(0)
            return
        self._collect()
        self._start_runner(start_at="jd_back", dry_run=True, title="Finding the resume / CV button")

    def start_upload(self):
        """Find the resume button, click it, choose the resume in the file window, Open, check."""
        if self.worker and self.worker.is_alive():
            return
        if not self.jd:
            messagebox.showwarning("Autobid 2", "Target the job description browser first (tab 1).")
            self.nb.select(0)
            return
        path = self.last_resume if self.last_resume and os.path.isfile(self.last_resume) else ""
        if not path:
            path = filedialog.askopenfilename(title="Choose the resume PDF to attach",
                                              filetypes=[("PDF", "*.pdf"), ("All files", "*.*")])
        if not path:
            return
        self._collect()
        self._start_runner(start_at="jd_back", dry_run=False, upload_file=path,
                           title=f"Attaching {os.path.basename(path)}")

    def start_urls(self):
        """▶ Run: the job URLs of tab 7, one by one (pending ones first; Stop keeps the rest for later)."""
        if not self.urls.next():
            messagebox.showinfo("Autobid 2", "No job URLs left to apply to.\n\nImport a .txt file with job "
                                             "description URLs on tab 7 (URL list) first.")
            self.nb.select(self.nb.index(self.tabs["7 · URL list"]))
            return
        self.start_hunt(url_list=True)

    def start_hunt(self, url_list: bool = False):
        """Jobright (or the imported URL list): run the normal steps on each job, until done or Stop."""
        if self.worker and self.worker.is_alive():
            return
        if not (self.jd and self.gpt):
            messagebox.showwarning("Autobid 2", "Target both browsers first (tab 1).")
            self.nb.select(0)
            return
        self._collect()
        if self.s.blake_mode and not self.check_blake(quiet=True):
            messagebox.showerror("Autobid 2", "Blake is not ready:\n\n" + self.lbl_blake.cget("text"))
            self.nb.select(1)
            return
        if not self._fully_locked() and not self._gpt_by_extension():
            messagebox.showwarning("Autobid 2", "The chat box and send button are not locked yet (tab 1).")
            self.nb.select(0)
            return
        if not self.profile:
            messagebox.showwarning("Autobid 2", "Import profile.txt first (tab 4).")
            self.nb.select(3)
            return
        if not (self.bridge_ok and self.bridge.connected()):
            messagebox.showwarning("Autobid 2", "The Autobid Fill Chrome extension is not connected - Run needs it.\n\n"
                                   "• open any normal web page in the job description browser and press F5\n"
                                   "• chrome://extensions → Autobid Fill → Details → Site access: “On all sites”\n"
                                   "• the extension must be in the same Chrome profile as the job description browser\n"
                                   "• close any other Autobid window that is still running")
            return
        from .jobhunt import JobHunter
        self.copy_rect = None
        self._show_detection()
        self._set_text(self.txt_json, "")
        self.lbl_files.configure(text="")
        self._set_text(self.txt_jd, "")
        self._set_text(self.txt_prompt, "")
        self.lbl_jd_info.configure(text="")
        put = lambda kind, **d: self.run_events.put((kind, d))   # noqa: E731
        self.stop_event.clear()
        counts = {}

        def run_job(job: dict) -> dict:
            got = {}

            def emit(kind, **d):
                if kind == "done":
                    got.update(d["result"])
                    return
                put(kind, **d)
            put("reset_steps")
            runner = Runner(self.s, self.jd, self.gpt, self.templates, emit, self.stop_event,
                            locks=dict(self.locks), copy_tpl=self.copy_tpl, debug_root=str(ROOT / "debug"),
                            profile=self.profile, bridge=self.bridge, mailbox=self.mailbox, history=self.history,
                            dry_run=False)
            runner.run()
            put("job_done", result={k: got.get(k) for k in ("status", "error", "submitted")}, counts=hunter.counts)
            return got

        logf = lambda msg, level="info": put("log", msg=msg, level=level)   # noqa: E731
        if url_list:
            from .jobhunt import UrlRunner
            hunter = UrlRunner(self.s, self.bridge, lambda: self._jd_window_title(), run_job, logf, self.stop_event,
                               self.urls, on_change=lambda: put("urls_changed"))
        else:
            hunter = JobHunter(self.s, self.bridge, lambda: self._jd_window_title(), run_job, logf, self.stop_event,
                               ROOT / "history" / "jobright_seen.json")

        def work():
            try:
                r = hunter.run()
            except Exception as e:  # noqa: BLE001
                r = {"status": "failed", "error": str(e), **hunter.counts}
            put("done", result={"hunt": True, **counts, **r})
        self.worker = threading.Thread(target=work, daemon=True)
        self.run_started = time.time()
        for b in (self.btn_run, self.btn_attach, self.btn_upload, self.btn_fill, self.btn_hunt):
            b.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.nb.select(2)
        self.log("──── Applying to the URL list (press Stop to end it) ────" if url_list else
                 "──── Job hunt on Jobright started (press Stop to end it) ────")
        self.worker.start()

    def _jd_window_title(self) -> str:
        try:
            info = W.window_info(self.jd.hwnd)
        except Exception:  # noqa: BLE001
            info = None
        return info.title if info else self.jd.title

    def _start_runner(self, title: str, **kw):
        self.ov_jd.set_boxes([])
        self._reset_steps()
        self._set_text(self.txt_ocr, "")
        self.btn_debug.configure(state="disabled")
        self.stop_event.clear()
        runner = Runner(self.s, self.jd, self.gpt, self.templates,
                        lambda kind, **d: self.run_events.put((kind, d)), self.stop_event,
                        locks=dict(self.locks), copy_tpl=self.copy_tpl, debug_root=str(ROOT / "debug"),
                        profile=self.profile, bridge=self.bridge if self.bridge_ok else None,
                        mailbox=self.mailbox, history=self.history, **kw)
        self.worker = threading.Thread(target=runner.run, daemon=True)
        self.run_started = time.time()
        for b in (self.btn_run, self.btn_attach, self.btn_upload, self.btn_fill, self.btn_hunt):
            b.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.nb.select(2)
        self.log(f"──── {title} ────")
        self.worker.start()

    def _open_debug(self):
        if self.debug_dir and os.path.isdir(self.debug_dir) and hasattr(os, "startfile"):
            os.startfile(self.debug_dir)  # type: ignore[attr-defined]

    def _open_output(self):
        if self.output_dir and os.path.isdir(self.output_dir) and hasattr(os, "startfile"):
            os.startfile(self.output_dir)  # type: ignore[attr-defined]

    def stop_run(self):
        if self.worker and self.worker.is_alive():
            self.stop_event.set()

    def _run_event(self, kind, d):
        if kind == "log":
            color = {"ok": OK, "warn": "#B26B00", "error": BAD}.get(d.get("level"), "#222222")
            self.log(d["msg"], color)
        elif kind == "step":
            if d["status"] == "done" and d["key"] in ("find_attach", "upload"):
                self.lbl_ready.configure(text="")
            el = d.get("elapsed")
            icon = {"running": "▶  running", "done": "✔  done", "failed": "✖  failed",
                    "skipped": "–  skipped"}[d["status"]]
            self.tree.item(d["key"], values=(dict(STEPS)[d["key"]], icon, f"{el:.1f}s" if el is not None else "",
                                             d.get("detail", "")), tags=(d["status"],))
        elif kind == "jd":
            self._set_text(self.txt_jd, d["text"])
            info = d["info"]
            cut = f" · cut at “{info.cut_at}”" if info.cut_at else ""
            warn = "" if info.looks_like_jd else "  ⚠ does not look like a job description"
            self.lbl_jd_info.configure(text=f"{len(info.text):,} of {info.original_chars:,} characters kept{cut}{warn}",
                                       fg=MUTED if info.looks_like_jd else BAD)
        elif kind == "prompt":
            self._set_text(self.txt_prompt, d["text"])
        elif kind == "copy_button":
            self.copy_rect = tuple(d["rect"])
            self._show_detection()
        elif kind == "form":
            self.form_tree.delete(*self.form_tree.get_children())
            for r in d["rows"]:
                st = r["status"]
                tag = ("failed" if "FAILED" in st or "✖" in st else "ok" if st.startswith("✔")
                       else "req_missing" if r["required"] and not r["answer"] else "")
                q = ("* " if r["required"] else "") + r["question"]
                self.form_tree.insert("", "end", values=(q, r["type"], r["answer"], r["source"], st), tags=(tag,))
            self.inner_nb.select(self.form_tab)
        elif kind == "ocr_text":
            mark = "  ← resume button found here" if d["found"] else ""
            self.txt_ocr.configure(state="normal")
            self.txt_ocr.insert("end", f"──── screen {d['screen']} ({d['source']}){mark} ────\n{d['text']}\n\n")
            self.txt_ocr.see("end")
            self.txt_ocr.configure(state="disabled")
        elif kind == "need_user":
            self.lbl_ready.configure(text="➜ " + d["msg"], fg=ATTACH_COLOR)
            self.bell()
        elif kind == "files":
            self.output_dir = d["folder"]
            self.last_resume = d["files"][0] if d["files"] else ""
            names = ", ".join(os.path.basename(f) for f in d["files"])
            self.lbl_files.configure(text=f"✔ {names} ({d['profile']}) → {d['folder']}")
            self.btn_folder.configure(state="normal")
            for f in d["files"]:
                self.log(f"Created {f}", OK)
        elif kind == "json":
            self._set_text(self.txt_json, d["pretty"])
            self.inner_nb.select(2)
        elif kind == "urls_changed":
            self.urls_refresh()
        elif kind == "reset_steps":
            self._reset_steps()
            self.form_tree.delete(*self.form_tree.get_children())
        elif kind == "job_done":
            r = d["result"]
            self.after(200, self.history_refresh)
            text = (f"✔ Applied ({d['counts']['applied']} so far)" if r.get("submitted")
                    else f"✖ {r.get('error') or r.get('status')}")
            self.lbl_ready.configure(text=text, fg=OK if r.get("submitted") else BAD)
        elif kind == "done" and d["result"].get("hunt"):
            r = d["result"]
            self.worker = None
            self.run_started = None
            for b in (self.btn_run, self.btn_attach, self.btn_upload, self.btn_fill, self.btn_hunt):
                b.configure(state="normal")
            self.btn_stop.configure(state="disabled")
            what = "URL list finished" if r.get("status") == "finished" else "Stopped"
            self.lbl_ready.configure(text=f"{what}: {r.get('applied', 0)} applied, {r.get('failed', 0)} not finished, "
                                          f"{r.get('linkedin', 0)} LinkedIn skipped", fg=OK if r.get("status") == "finished" else MUTED)
            self.log(f"──── {what}: {r.get('error') or r.get('status')} ────", MUTED)
            self.urls_refresh()
            self.after(200, self.history_refresh)
        elif kind == "done":
            r = d["result"]
            self.worker = None
            self.after(200, self.history_refresh)
            self.run_started = None
            self.btn_run.configure(state="normal")
            self.btn_attach.configure(state="normal")
            self.btn_upload.configure(state="normal")
            self.btn_fill.configure(state="normal")
            self.btn_hunt.configure(state="normal")
            self.btn_stop.configure(state="disabled")
            if r.get("debug_dir"):
                self.debug_dir = r["debug_dir"]
                self.btn_debug.configure(state="normal")
            if r["status"] == "diagnosed":
                self.lbl_ready.configure(text="✔ Resume / CV button found and outlined (not clicked)", fg=OK)
                self.log(f"──── {r.get('diagnosis', '')} ────", OK)
            elif r["status"] == "success":
                done = ("Application submitted" if r.get("submitted")
                        else "Form filled - review it and submit yourself" if r.get("form")
                        else "Resume attached on the job page" if r.get("attached")
                        else "PDFs created" if r.get("files") else "Done")
                self.lbl_ready.configure(text=f"✔ {done} in {r['duration']:.1f}s", fg=OK)
                self.log(f"──── Done in {r['duration']:.1f}s ────", OK)
            else:
                self.lbl_ready.configure(text=f"✖ {r['error']}", fg=BAD if r["status"] == "failed" else MUTED)
            self.bell()

    # --------------------------------------------------------------------- tick
    def _show_ext(self):
        if not self.bridge_ok:
            state = ("✖ " + self.bridge.error, BAD)
        elif self.bridge.connected():
            now = time.time()
            vers = {f.get("v") or "old" for f in list(self.bridge.frames.values()) if now - f.get("seen", 0) < 6}
            need = "1.4.0"
            if vers and all(v == "old" or tuple(map(int, v.split(".")[:3])) < tuple(map(int, need.split("."))) for v in vers):
                state = ("⚠ an OLD Autobid Fill is running – chrome://extensions → Reload “Autobid Fill”, "
                         "then refresh your tabs (F5)", "#B26B00")
            else:
                state = ("✔ connected" + (f" (Autobid Fill {max(v for v in vers if v != 'old')})"
                                         if any(v != "old" for v in vers) else "") +
                         " - forms are read and filled from the page itself", OK)
        else:
            state = ("not connected - in Chrome open chrome://extensions, turn on Developer mode, click "
                     "“Load unpacked” and choose the chrome_extension folder (then reload the job page)", "#B26B00")
        if state != self._ext_state:
            self._ext_state = state
            self.lbl_ext.configure(text=state[0], fg=state[1])

    def _tick(self):
        self._show_ext()
        while not self.run_events.empty():
            kind, d = self.run_events.get_nowait()
            self._run_event(kind, d)
        if self.run_started and not self.lbl_ready.cget("text").startswith("➜"):
            self.lbl_ready.configure(text=f"Running… {time.time() - self.run_started:.1f}s", fg="#0B63C5")
        while not self.results.empty():
            det, announce, rect = self.results.get_nowait()
            self._detected(det, announce, rect)
        skip = self._overlay_hwnds()
        for info, attr, lbl in ((self.jd, "jd", self.lbl_jd), (self.gpt, "gpt", self.lbl_gpt)):
            if info and not W.is_window(info.hwnd):
                self.log(f"The {'job description' if attr == 'jd' else 'ChatGPT'} browser was closed.", BAD)
                self.clear(attr)
        for ov in (self.ov_jd, self.ov_gpt):
            try:
                ov.update(skip)
            except Exception:  # noqa: BLE001
                pass
        if self.gpt and W.is_showing(self.gpt.hwnd):
            try:
                geom = W.visible_rect(self.gpt.hwnd)
            except RuntimeError:
                geom = None
            now = time.time()
            if geom != self.last_geom:
                self.last_geom = geom
                self.geom_changed_at = now
                self._show_detection()            # locked boxes follow the window
            settled = now - self.geom_changed_at > 0.6
            if (not self._fully_locked() and settled and now - self.last_detect > 2.0
                    and W.foreground() == self.gpt.hwnd):
                self.detect()
        self.after(120, self._tick)


def main():
    W.enable_dpi_awareness()
    App().mainloop()
