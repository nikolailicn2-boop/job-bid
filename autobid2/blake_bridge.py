"""Run Blake's Alt+Q / Alt+1 actions directly, using Blake's own code and state.

Why not just press Alt+Q / Alt+1?  Blake listens with the `keyboard` library, whose
Windows hook silently drops every *synthetic* key event that arrives while Alt is
held (flags LLKHF_INJECTED | LLKHF_ALTDOWN).  Keys pressed by any automation tool
(pyautogui, keyboard.send, SendInput, AutoHotkey...) therefore never reach Blake.

Instead, Autobid loads Blake's script and html_export.py from the Blake folder and
performs exactly what Blake's hotkeys do:

  Alt+Q  ->  clipboard = <active profile prompt.txt> + "\n\nJOB_DESCRIPTION:\n" + page
             then Ctrl+V into ChatGPT
  Alt+1  ->  parse the JSON, then write resume.pdf (+ cover_letter.pdf) to
             <output root>\\<name>\\<company>_<role>\\ with Blake's own exporter

The active profile is read from Blake's .blake_state.json on every bid, so
switching the profile card in Blake takes effect immediately.
"""
from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

_MODULES: dict[str, object] = {}


class BlakeError(Exception):
    pass


def find_blake_script(blake_dir: Path) -> Path | None:
    for path in sorted(blake_dir.glob("*.py")):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "def parse_resume_json" in text and "def discover_profiles" in text:
            return path
    return None


class BlakeBridge:
    def __init__(self, blake_dir: str, output_root: str = r"D:\@Profiles"):
        self.blake_dir = Path(blake_dir or "").expanduser()
        self.output_root = output_root or r"D:\@Profiles"
        self.script: Path | None = None
        self.mod = None

    # ------------------------------------------------------------------ loading
    def load(self):
        if self.mod is not None:
            return self.mod
        d = self.blake_dir
        if not str(d) or not d.is_dir():
            raise BlakeError(f"Blake folder not found: {d or '(not set)'} - set it in the Blake section.")
        if not (d / "html_export.py").is_file():
            raise BlakeError(f"html_export.py is missing in {d}")
        script = find_blake_script(d)
        if not script:
            raise BlakeError(f"Could not find Blake's main .py script in {d}")
        key = str(script.resolve())
        if key not in _MODULES:
            if str(d) not in sys.path:
                sys.path.append(str(d))
            # Load *this* folder's html_export (Blake does `from html_export import ...`).
            exp_spec = importlib.util.spec_from_file_location("html_export", d / "html_export.py")
            exporter = importlib.util.module_from_spec(exp_spec)
            exp_spec.loader.exec_module(exporter)
            sys.modules["html_export"] = exporter
            _MODULES[key + "|html_export"] = exporter
            spec = importlib.util.spec_from_file_location("blake_app", script)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except ImportError as e:
                raise BlakeError(f"Could not load Blake ({e}). Install Blake's packages for this Python: "
                                 f"pip install keyboard pystray plyer pyperclip pillow") from e
            except SystemExit as e:
                raise BlakeError(f"Could not load Blake: {e}") from e
            for name in ("discover_profiles", "load_state", "parse_resume_json",
                         "prepare_document_json", "sanitize", "normalize"):
                if not hasattr(mod, name):
                    raise BlakeError(f"{script.name} has no {name}() - is this the Blake script?")
            _MODULES[key] = mod
        self.mod = _MODULES[key]
        self.script = script
        return self.mod

    # ----------------------------------------------------------------- profiles
    def active_profile(self) -> dict:
        mod = self.load()
        profiles = mod.discover_profiles()
        if not profiles:
            raise BlakeError("Blake has no profiles - add one in Blake first.")
        pid = (mod.load_state() or {}).get("profile_id")
        prof = next((p for p in profiles if p.get("id") == pid), None)
        if not prof:
            raise BlakeError("No active profile in Blake - click a profile card in Blake first.")
        return prof

    # ------------------------------------------------------------------- Alt+Q
    def build_prompt(self, page_text: str) -> tuple[dict, str]:
        prof = self.active_profile()
        try:
            prompt = Path(prof["txt_path"]).read_text(encoding="utf-8")
        except OSError as e:
            raise BlakeError(f"Cannot read {prof['txt_path']}: {e}") from e
        return prof, prompt + "\n\n" + "JOB_DESCRIPTION:\n" + page_text

    # ------------------------------------------------------------------- Alt+1
    def check_json(self, json_text: str) -> tuple[dict, str, str, str]:
        mod = self.load()
        try:
            data = mod.parse_resume_json(json_text)
        except ValueError as e:
            raise BlakeError(str(e)) from e
        company = mod.sanitize(str(data.get("target_company") or "").strip())
        role = mod.sanitize(str(data.get("target_role") or "").strip())
        name = str(data.get("name") or "").strip()
        if not company or not role:
            raise BlakeError("JSON must include target_company and target_role.")
        if not name:
            raise BlakeError("JSON must include name.")
        return data, company, role, name

    def export(self, json_text: str) -> tuple[dict, Path, list[Path]]:
        mod = self.load()
        prof = self.active_profile()
        data, company, role, name = self.check_json(json_text)
        out_dir = Path(self.output_root) / mod.normalize(name) / f"{company}_{role}"
        out_dir.mkdir(parents=True, exist_ok=True)

        html_export = _MODULES[str(self.script.resolve()) + "|html_export"]
        sys.modules["html_export"] = html_export
        export_document = html_export.make_exporter(prof["folder"])

        files = []
        resume = out_dir / "resume.pdf"
        export_document(data, str(resume), "resume")
        files.append(resume)
        cover = data.get("cover_letter")
        if isinstance(cover, dict) and cover:
            cover_path = out_dir / "cover_letter.pdf"
            export_document(mod.prepare_document_json(data, "cover-letter"), str(cover_path), "cover-letter")
            files.append(cover_path)
        return prof, out_dir, files

    def describe(self) -> str:
        prof = self.active_profile()
        return f"{self.script.name} · active profile: {prof['name']} ({Path(prof['folder']).name})"
