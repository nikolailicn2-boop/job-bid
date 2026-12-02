"""Settings saved in config.json next to main.py."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"


@dataclass
class Settings:
    # Blake integration (Alt+Q is done with Blake's own code: Blake ignores simulated Alt+keys)
    blake_mode: bool = True
    blake_dir: str = ""
    blake_output_root: str = r"D:\@Profiles"
    alt_q_keys: str = "alt+q"               # only used when blake_mode is off
    alt_1_keys: str = "alt+1"               # only used when blake_mode is off

    # Job hunt on Jobright (the Run button): runs until Stop
    jobright_url: str = "https://jobright.ai/jobs/recommend"
    jobright_max_age_hours: float = 24.0    # only jobs posted in the last 24 hours
    jobright_remote_only: bool = True
    jobright_it_only: bool = True
    jobright_idle_wait: float = 120.0       # no new jobs: look again after this many seconds
    jobright_settle: float = 4.0            # after reloading the Jobright list
    jobright_scrolls: int = 3               # scroll the list this many times to load more jobs
    jobright_page_settle: float = 4.0       # after opening a job page, before the normal steps

    # No real mouse: ChatGPT, the job page's text and every "real" click / key press go through the extension
    chatgpt_via_extension: bool = True      # write the prompt, press Send, read the latest answer in the page
    jd_text_via_extension: bool = True      # the job description is read from the page (no Ctrl+A / Ctrl+C)
    real_mouse_fallback: bool = False       # never move the real mouse (True: old screen + mouse ways as backup)

    # Forms are read and filled ONLY through the Chrome extension (never from the screen / Windows UI tree)
    form_ext_only: bool = True
    form_wait: float = 25.0                 # the form may still be loading: look again for this long

    # ChatGPT wrote the JSON as text (no Copy code button): drag-select it, holding at the top this long
    drag_hold_secs: tuple = (1.0, 2.0, 3.5, 5.0, 7.0, 10.0, 14.0, 20.0, 28.0)   # short first: only the newest answer

    # Job description
    trim_jd: bool = True
    jd_click: list = field(default_factory=list)   # optional safe click spot in the JD window (fractions)
    min_jd_chars: int = 200

    # Timing (seconds)
    action_delay: float = 0.35
    copy_timeout: float = 3.0
    paste_confirm_timeout: float = 10.0
    send_ready_timeout: float = 120.0       # long pastes upload as a document first
    send_ready_checks: int = 2              # blue arrow must be seen this many checks in a row
    send_confirm_secs: float = 5.0          # after clicking, wait this long for "sent"
    send_attempts: int = 4
    poll_interval: float = 0.4
    answer_timeout: float = 300.0           # max time ChatGPT may take to write the answer
    done_checks: int = 3                    # basic button seen this many checks in a row = finished
    copy_threshold: float = 0.90

    # Bid: attach the resume on the job page
    bid_attach: bool = True                 # click the resume button and attach the PDF (False = find + outline only)
    rename_upload: bool = True              # upload a copy named <First>_<Last>_Resume.pdf
    dialog_timeout: float = 10.0            # wait for the Windows "Open" file window
    manual_attach_timeout: float = 90.0     # if the button is not found: wait for YOU to click it
    verify_timeout: float = 20.0            # wait for the page to show the uploaded file
    # Profile + autofill
    profile_path: str = ""
    form_use_chatgpt: bool = True           # ask ChatGPT the questions profile.txt cannot answer
    eeo_decline: bool = True                # voluntary demographic questions: decline unless the profile says
    form_overwrite: bool = False            # also change fields the page already filled
    form_field_delay: float = 0.25
    # job-site account (Workday): created / signed in automatically
    site_email: str = ""                    # empty = the email from profile.txt
    site_password: str = ""
    site_flow_timeout: float = 420.0
    icims_flow_timeout: float = 120.0
    icims_parse_wait: float = 90.0          # iCIMS: longest wait for it to read the uploaded resume
    icims_parse_min: float = 5.0            # ... and at least this long (it starts a moment after the upload)
    site_form_settle: float = 4.0           # the application form must stay put this long (no password field)
    mail_auto_refresh: float = 60.0         # seconds between automatic mailbox reads (0 = off)
    form_next_pages: bool = True            # multi-page forms: click Save and Continue / Next up to the Submit page
    form_max_pages: int = 8
    answer_all: bool = True                 # answer every question (optional ones too), not only required ones
    auto_submit: bool = True                # press Submit when the form is filled (and confirm it went through)
    submit_timeout: float = 30.0
    max_submits: int = 15                   # Submit presses in one application (multi-page iCIMS ...)
    fix_attempts: int = 3                   # rounds of fixing a page's errors before giving up
    next_page_timeout: float = 25.0
    # Outlook (verification codes)
    mail_method: str = "web"                # web (Outlook tab in Chrome) | graph | outlook
    graph_client_id: str = ""
    graph_authority: str = "https://login.microsoftonline.com/common"
    code_wait: float = 420.0                # keep checking the newest mail this long (emails can be late)
    code_resend_after: float = 100.0        # still nothing: press "Resend code" (when the page has it)
    code_lookback_min: float = 2.0          # also accept codes that arrived shortly before the run (not older: an
                                            # earlier application's code must never be typed)
    dropdown_max_scrolls: int = 40          # how far to scroll inside a dropdown list while reading it
    scroll_notches: int = 5                 # mouse-wheel notches per scroll step while searching
    max_scrolls: int = 40                   # screens to read before giving up
    browser_top_px: int = 110               # tab strip + address bar height (if UI Automation is unavailable)


def load_settings(path: Path = CONFIG_PATH) -> Settings:
    s = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return s
    names = {f.name for f in fields(Settings)}
    for k, v in data.items():
        if k in names:
            setattr(s, k, v)
    s.code_lookback_min = min(float(s.code_lookback_min or 2.0), 2.0)   # old configs: 10 min picked up old codes
    s.auto_submit = True                    # always press Submit (old configs may have it off)
    s.code_wait = max(float(s.code_wait or 0), 420.0)   # late verification emails: wait long enough
    return s


def save_settings(s: Settings, path: Path = CONFIG_PATH) -> None:
    try:
        path.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    except OSError:
        pass
