"""Read your Outlook mailbox (Inbox + Junk) and find verification codes / links.

Three ways to connect:
  * Outlook on the web in Chrome  (easiest; no setup)
      - keep outlook.live.com (or outlook.office.com) open and signed in, in Chrome with the
        "Autobid Fill" extension; Autobid reads the Inbox and Junk folders through the extension
  * Microsoft Graph  (recommended; Outlook.com / Hotmail / Live and work or school accounts)
      - needs a free "app registration" once (its Application (client) ID goes into Autobid)
      - you sign in in the browser with a short code (device code sign-in); the sign-in is
        remembered in mail_token.json next to main.py (keep that file private)
  * Classic Outlook desktop app (COM) - no registration, but only the CLASSIC Outlook for
    Windows (the new Outlook does not allow it) and Outlook must be set up with the account.
Microsoft no longer allows passwords / app passwords for mail programs, so there is no
username/password option.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Mail.Read", "User.Read"]
FOLDERS = {"inbox": "Inbox", "junkemail": "Junk"}


@dataclass
class Mail:
    folder: str
    sender: str
    address: str
    subject: str
    received: dt.datetime                  # timezone-aware (UTC)
    preview: str = ""
    body: str = ""
    id: str = ""

    @property
    def text(self) -> str:
        return f"{self.subject}\n{self.body or self.preview}"


def _utc(s: str) -> dt.datetime:
    s = s.replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(s[:26] + s[-6:] if "." in s and len(s) > 32 else s)
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h or "")
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    h = html.unescape(h)
    return re.sub(r"[ \t ]+", " ", re.sub(r"\n\s*\n+", "\n", h)).strip()


# ------------------------------------------------------------------------- Microsoft Graph
class GraphMailbox:
    name = "Microsoft Graph"

    def __init__(self, client_id: str, cache_path: str, authority: str = "https://login.microsoftonline.com/common"):
        try:
            import msal
        except ImportError as e:
            raise RuntimeError("the 'msal' package is not installed (run install.bat)") from e
        if not client_id.strip():
            raise RuntimeError("enter the Application (client) ID of your app registration first")
        self.cache_path = Path(cache_path)
        self.cache = msal.SerializableTokenCache()
        if self.cache_path.is_file():
            self.cache.deserialize(self.cache_path.read_text(encoding="utf-8"))
        self.app = msal.PublicClientApplication(client_id.strip(), authority=authority, token_cache=self.cache)

    def _save(self):
        if self.cache.has_state_changed:
            self.cache_path.write_text(self.cache.serialize(), encoding="utf-8")

    def account(self) -> str:
        accs = self.app.get_accounts()
        return accs[0].get("username", "") if accs else ""

    def _token(self) -> str:
        accs = self.app.get_accounts()
        res = self.app.acquire_token_silent(SCOPES, account=accs[0]) if accs else None
        self._save()
        if not res or "access_token" not in res:
            raise RuntimeError("not signed in - click “Sign in to Outlook” on the Email tab")
        return res["access_token"]

    def start_sign_in(self) -> dict:
        """Returns {'user_code', 'verification_uri', 'message', ...}; then call finish_sign_in(flow)."""
        flow = self.app.initiate_device_flow(scopes=SCOPES)
        if "user_code" not in flow:
            raise RuntimeError(flow.get("error_description") or "could not start the sign-in")
        return flow

    def finish_sign_in(self, flow: dict) -> str:
        res = self.app.acquire_token_by_device_flow(flow)      # waits until you finish in the browser
        self._save()
        if "access_token" not in res:
            raise RuntimeError(res.get("error_description") or "sign-in failed")
        return self.account()

    def sign_out(self):
        for a in self.app.get_accounts():
            self.app.remove_account(a)
        self._save()

    def _get(self, path: str, params: dict) -> dict:
        url = f"{GRAPH}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self._token()}",
                                                   "Prefer": 'outlook.body-content-type="text"'})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))

    def messages(self, folder: str = "inbox", top: int = 25) -> list[Mail]:
        data = self._get(f"/me/mailFolders/{folder}/messages",
                         {"$top": str(top), "$orderby": "receivedDateTime desc",
                          "$select": "id,subject,from,receivedDateTime,bodyPreview,body"})
        return [parse_graph_message(m, FOLDERS.get(folder, folder)) for m in data.get("value", [])]


def parse_graph_message(m: dict, folder: str) -> Mail:
    frm = (m.get("from") or {}).get("emailAddress") or {}
    body = (m.get("body") or {})
    text = body.get("content") or ""
    if (body.get("contentType") or "").lower() == "html":
        text = html_to_text(text)
    return Mail(folder, frm.get("name") or "", frm.get("address") or "", m.get("subject") or "",
                _utc(m.get("receivedDateTime") or "1970-01-01T00:00:00Z"), m.get("bodyPreview") or "", text,
                m.get("id") or "")


# ------------------------------------------------------------------- classic Outlook (COM)
class OutlookDesktop:
    name = "Classic Outlook"
    _FOLDER_IDS = {"inbox": 6, "junkemail": 23}

    def __init__(self):
        try:
            import win32com.client  # noqa: F401
        except ImportError as e:
            raise RuntimeError("the 'pywin32' package is not installed (run install.bat)") from e

    def _ns(self):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            return win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("classic Outlook is not available (the NEW Outlook cannot be automated)") from e

    def account(self) -> str:
        try:
            return self._ns().CurrentUser.Name
        except Exception:  # noqa: BLE001
            return ""

    def messages(self, folder: str = "inbox", top: int = 25) -> list[Mail]:
        items = self._ns().GetDefaultFolder(self._FOLDER_IDS[folder]).Items
        items.Sort("[ReceivedTime]", True)
        out = []
        for i, it in enumerate(items):
            if i >= top:
                break
            try:
                rt = it.ReceivedTime
                received = dt.datetime(rt.year, rt.month, rt.day, rt.hour, rt.minute, rt.second).astimezone(dt.timezone.utc)
                body = it.Body or ""
                out.append(Mail(FOLDERS[folder], it.SenderName or "", getattr(it, "SenderEmailAddress", "") or "",
                                it.Subject or "", received, body[:200], body, getattr(it, "EntryID", "")))
            except Exception:  # noqa: BLE001 - meeting requests etc.
                continue
        return out


# ------------------------------------------------------------ Outlook on the web (Chrome)
OUTLOOK_URL = r"^https://outlook\.(live|office|office365)\.com/"


class WebOutlook:
    """Reads the Outlook tab in Chrome through the Autobid Fill extension."""
    name = "Outlook in Chrome"

    def __init__(self, bridge):
        if bridge is None:
            raise RuntimeError("the Autobid Fill Chrome extension link is not running")
        self.bridge = bridge
        self._account = ""

    def account(self) -> str:
        return self._account

    since: Optional[dt.datetime] = None          # only mails newer than this are opened to read their text

    def _read(self, folders: list[str], top: int) -> list[Mail]:
        import time as _t
        seen = [f for f in list(self.bridge.frames.values())
                if re.search(OUTLOOK_URL, f.get("url") or "", re.I) and _t.time() - f.get("seen", 0) < 75]
        if not seen:
            raise RuntimeError("no Outlook tab found - open outlook.live.com in Chrome (signed in) and keep that "
                               "tab open; reload it once after installing/reloading the extension")
        since = self.since.isoformat() if self.since else ""
        res = self.bridge.send("mail", url_re=OUTLOOK_URL, timeout=120, settle=1.0, folders=folders, max=top, open=6,
                               since=since)
        if not res:
            raise RuntimeError("no Outlook tab answered - open outlook.live.com in Chrome (signed in) and keep "
                               "that tab open; reload it once after installing/reloading the extension")
        r = res[0].get("result") or {}
        if r.get("error"):
            raise RuntimeError(r["error"])
        self._account = re.sub(r"\s*[-–|]\s*Outlook.*$", "", r.get("account") or "").strip()
        return [parse_web_mail(m) for f in r.get("folders", []) for m in f.get("mails", [])]

    def messages(self, folder: str = "inbox", top: int = 25) -> list[Mail]:
        return self._read([folder], top)

    def recent(self, top: int = 15) -> list[Mail]:
        return self._read(["inbox", "junkemail"], top)


def parse_web_mail(m: dict) -> Mail:
    when = _utc(m["received"]) if m.get("received") else dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    preview = m.get("preview") or ""
    subject = m.get("subject") or ""
    return Mail(m.get("folder") or "Inbox", "", "", subject or preview[:80], when, preview, m.get("body") or "")


def recent_mails(box, top: int = 15) -> list[Mail]:
    """Newest mails of Inbox + Junk, newest first (one round trip when the mailbox can do both)."""
    ms = box.recent(top) if hasattr(box, "recent") else box.messages("inbox", top) + box.messages("junkemail", top)
    return sorted(ms, key=lambda m: m.received, reverse=True)


# ----------------------------------------------------------------------- codes and links
KEYWORD = re.compile(r"(verification|verify|security|confirmation|one[- ]?time|passcode|pass code|otp|"
                     r"\bpin\b|\bcode\b|authenticat|sign[- ]?in|log[- ]?in|activat|confirm|validat|"
                     r"candidate account|complete your registration|magic link)", re.I)
TOKEN = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9]{4,10})(?![A-Za-z0-9])")
LINK = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
LINK_WORDS = re.compile(r"verif|confirm|activat|validat|magic|token|auth|login|signin|sign-in|register|"
                        r"emailconfirm|candidate.{0,20}(account|email)|passwordless|otp", re.I)

# codes and links already used in this session: never typed / opened twice (the next job gets a new one)
USED: set = set()
ATS = re.compile(r"greenhouse|lever|workday|myworkday|ashby|smartrecruiters|icims|jobvite|bamboohr|"
                 r"workable|taleo|successfactors|recruitee|teamtailor|rippling|gem\.com|dover|wellfound", re.I)
NOT_CODES = {"code", "your", "this", "that", "with", "from", "here", "below", "above", "please", "enter", "verify",
             "email", "address", "security", "click", "button", "login", "valid", "minutes", "hours", "expire",
             "expires", "application", "account", "thanks", "thank", "regards", "team", "hello", "dear", "following",
             "confirm", "confirmation", "verification", "password", "subject", "copy", "paste", "field", "into"}


@dataclass
class Found:
    kind: str                              # code | link
    value: str
    mail: Mail
    score: float
    context: str = ""


def _code_candidates(text: str):
    """(token, score, context) for every plausible code in the text."""
    lines = [ln.strip() for ln in text.splitlines()]
    out = []
    for i, ln in enumerate(lines):
        near = " ".join(lines[max(0, i - 2):i + 1])
        kw_here = bool(KEYWORD.search(ln))
        kw_near = bool(KEYWORD.search(near))
        for m in TOKEN.finditer(ln):
            tok = m.group(1)
            low = tok.lower()
            if low in NOT_CODES:
                continue
            digits = sum(c.isdigit() for c in tok)
            has_upper, has_lower = any(c.isupper() for c in tok), any(c.islower() for c in tok)
            if re.fullmatch(r"(19|20)\d\d", tok):                    # a year
                continue
            if digits == 0 and not (has_upper and (has_lower or len(tok) >= 6) and len(tok) >= 6):
                continue                                             # plain words are not codes
            if digits == 0 and tok.isalpha() and tok[0].isupper() and tok[1:].islower():
                continue                                             # Capitalised words
            alone = ln == tok or re.fullmatch(rf"[^A-Za-z0-9]*{re.escape(tok)}[^A-Za-z0-9]*", ln) is not None
            score = 0.0
            score += 3 if alone else 0
            score += 2 if kw_here else (1 if kw_near else 0)
            score += 1 if 6 <= len(tok) <= 8 else 0
            score += 1 if digits and (has_upper or has_lower) else 0
            score += 0.5 if digits == len(tok) else 0
            if score >= 2.5:
                out.append((tok, score, ln[:120]))
    return out


def unwrap_link(url: str) -> str:
    """Outlook "Safe Links" (…safelinks.protection.outlook.com/?url=REAL&…) -> the real link."""
    if "safelinks.protection.outlook.com" in url.lower():
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if q.get("url"):
            return q["url"][0]
    return url


def verification_link(mails: list[Mail], since: Optional[dt.datetime], site_host: str = "",
                      exclude: Optional[set] = None) -> Optional[Found]:
    """The verification / activation link of the NEWEST verification mail, preferring links to the job site
    itself; links already opened are skipped (they are usually single-use)."""
    used = exclude if exclude is not None else USED
    host = (site_host or "").lower()
    parts = host.split(".")
    base = ".".join(parts[-2:]) if len(parts) >= 2 else host      # myworkdayjobs.com
    tenant = parts[0] if parts else ""
    scored = []
    for f in find_verification(mails, since):
        if f.kind != "link" or f.value in used:
            continue
        lh = urllib.parse.urlparse(f.value).hostname or ""
        score = f.score + (6 if host and lh == host else 0) + (4 if base and lh.endswith(base) else 0) + \
            (2 if tenant and tenant in lh else 0) + (2 if re.search(r"workday", lh) and "workday" in host else 0) + \
            (1 if re.search(r"activat|verif|confirm", f.value, re.I) else 0)
        scored.append((score, f))
    if not scored:
        return None
    top = max(sc for sc, _ in scored)
    good = [(sc, f) for sc, f in scored if sc >= top - 3]          # the site's own links, any mail
    newest = max(f.mail.received for _, f in good)
    return max((x for x in good if x[1].mail.received == newest), key=lambda x: x[0])[1]


def best_code(mails: list[Mail], since: Optional[dt.datetime], hint: str = "",
              exclude: Optional[set] = None) -> Optional[Found]:
    """The code to type: from the NEWEST mail that carries one (the last code the site sent), never a used one."""
    used = exclude if exclude is not None else USED
    codes = [f for f in find_verification(mails, since, hint) if f.kind == "code" and f.value not in used]
    if not codes:
        return None
    newest = max(f.mail.received for f in codes)
    fresh = [f for f in codes if (newest - f.mail.received).total_seconds() < 90]
    top = max(f.score for f in fresh)
    good = [f for f in fresh if f.score >= top - 0.5]
    # a conversation shows several mails in one: Outlook puts the newest message first - take the first code
    def pos(f):
        p = (f.mail.body or f.mail.preview or "").find(f.value)
        return p if p >= 0 else 10 ** 9
    return min(good, key=lambda f: (-(f.mail.received.timestamp()), pos(f)))


def find_verification(mails: list[Mail], since: Optional[dt.datetime] = None, hint: str = "") -> list[Found]:
    """Best verification codes / links in mails received after `since`, best first.
    `hint`: e.g. the company name - mails mentioning it rank higher."""
    found: list[Found] = []
    for m in mails:
        if since and m.received < since:
            continue
        text = m.text
        if not KEYWORD.search(text):
            continue
        bonus = (2 if ATS.search(f"{m.address} {m.sender} {text[:2000]}") else 0) + \
                (2 if hint and hint.lower() in text.lower() else 0)
        for tok, score, ctx in _code_candidates(LINK.sub(" ", text)):     # never a piece of a link
            found.append(Found("code", tok, m, score + bonus, ctx))
        for url in LINK.findall(text):
            url = unwrap_link(url.rstrip(".,;"))
            if LINK_WORDS.search(url) and not re.search(r"unsubscribe|privacy|terms|preferences", url, re.I):
                found.append(Found("link", url, m, 3 + bonus, ""))
    newest = {id(m): i for i, m in enumerate(sorted(mails, key=lambda x: x.received, reverse=True))}
    found.sort(key=lambda f: (-(f.kind == "code"), -f.score, newest.get(id(f.mail), 99)))
    out, seen = [], set()
    for f in found:
        if (f.kind, f.value) not in seen:
            seen.add((f.kind, f.value))
            out.append(f)
    return out
