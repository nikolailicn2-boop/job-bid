"""Decide which element on a job page is the RESUME / CV upload button, and whether the
upload shows up on the page afterwards. Pure logic, so it can be tested without a browser.

A node is (control_type, name) in document order, as read through UI Automation, e.g.
("TextControl", "Resume/CV *"), ("ButtonControl", "Attach").

Handles the common shapes:
  * one element says it all ............ LinkedIn "Upload resume", Lever "ATTACH RESUME/CV",
                                          Indeed "Upload a resume"
  * generic button under a resume label .. Greenhouse "Resume/CV" → "Attach",
                                          Workday "Resume/CV" → "Select files",
                                          plain <input type=file> "Choose File"
and never picks the cover-letter one (Greenhouse repeats "Attach" under "Cover Letter").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

RESUME = re.compile(r"(r[eé]su(m|rn|nn|n)[eé]?s?\b|\bc\.?v\.?\b|curriculum vitae)", re.I)
COVER = re.compile(r"cover\s*letter|motivation", re.I)
ACTION = re.compile(r"\b(upload|attach|choose|select|browse|add|replace|drop|import)", re.I)
GENERIC_BUTTONS = re.compile(r"^(attach|upload|browse|choose files?|select files?|add files?|upload files?|"
                             r"upload file|choose file|select file|add|upload a file|attach file)\b", re.I)
NOT_UPLOAD = re.compile(r"dropbox|google drive|onedrive|enter manually|paste|type|linkedin profile|build|"
                        r"create|remove|delete|download|view|preview", re.I)
CLICKABLE = {"ButtonControl", "HyperlinkControl", "SplitButtonControl", "MenuItemControl", "CustomControl",
             "GroupControl", "TextControl", "EditControl"}
LABELS = {"TextControl", "GroupControl", "HeaderControl", "CustomControl", "PaneControl", "ListItemControl"}


@dataclass
class Candidate:
    index: int
    score: int
    reason: str


def _context(nodes: Sequence[tuple[str, str]], i: int, back: int = 10) -> Optional[str]:
    """Nearest preceding label that mentions a resume or a cover letter."""
    for j in range(i - 1, max(-1, i - 1 - back), -1):
        t, name = nodes[j]
        name = (name or "").strip()
        if not name or t not in LABELS | CLICKABLE:
            continue
        if COVER.search(name):
            return "cover"
        if RESUME.search(name):
            return "resume"
    return None


def find_attach_button(nodes: Sequence[tuple[str, str]]) -> Optional[Candidate]:
    best: Optional[Candidate] = None
    for i, (t, name) in enumerate(nodes):
        name = (name or "").strip()
        if not name or len(name) > 80 or t not in CLICKABLE:
            continue
        if NOT_UPLOAD.search(name) and not ACTION.search(name):
            continue
        score, reason = 0, ""
        if RESUME.search(name) and ACTION.search(name) and not COVER.search(name):
            score = 100 if t in {"ButtonControl", "HyperlinkControl", "SplitButtonControl"} else 85
            reason = f"“{name}”"
        elif GENERIC_BUTTONS.match(name) and t != "TextControl":
            ctx = _context(nodes, i)
            if ctx == "resume":
                score, reason = 70, f"“{name}” under a Resume/CV label"
        if score and (best is None or score > best.score):
            best = Candidate(i, score, reason)
    if best is None:
        # Some sites expose only an Attach button, without a resume label.
        # Accept a unique bare Attach only when there is no cover-letter context.
        bare = [i for i, (t, name) in enumerate(nodes)
                if t in {"ButtonControl", "HyperlinkControl", "SplitButtonControl", "CustomControl"}
                and re.fullmatch(r"attach(?: files?)?", (name or "").strip(), re.I)
                and _context(nodes, i) != "cover"]
        if len(bare) == 1 and not any(COVER.search(name or "") for _, name in nodes):
            return Candidate(bare[0], 45, "standalone Attach button")
    return best


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def shows_attached(names: Sequence[str], filename: str) -> bool:
    """True if the page shows the uploaded file's name. Ignores punctuation (OCR often reads
    "_" as a space) and accepts shortened names ("Jane_Doe_Resum…")."""
    stem = _alnum(filename.rsplit(".", 1)[0])
    short = stem[:12]
    for name in names:
        n = _alnum(name)
        if n and (stem in n or (len(short) >= 8 and short in n)):
            return True
    return False


# ------------------------------------------------------------------------------- on screen (OCR)
ACTION_WORD = re.compile(r"^[^A-Za-z]{0,2}(attach|upload|browse|choose|select|add)", re.I)


@dataclass
class ScreenHit:
    rect: tuple[int, int, int, int]
    score: int
    reason: str


def _union(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def find_attach_on_screen(lines) -> Optional[ScreenHit]:
    """`lines`: OCR lines (objects with .words, each word with .text and .rect), top to bottom.
    Returns where to click for the RESUME / CV upload, or None."""
    best: Optional[ScreenHit] = None

    def offer(hit):
        nonlocal best
        if best is None or hit.score > best.score:
            best = hit

    for li, line in enumerate(lines):
        words = line.words
        texts = [w.text for w in words]
        full = " ".join(texts)
        if COVER.search(full) and not RESUME.search(full):
            continue
        # 1. one phrase says it all: "Upload resume", "ATTACH RESUME/CV", "Upload a resume"
        if RESUME.search(full) and ACTION.search(full) and len(words) <= 8:
            acts = [i for i, t in enumerate(texts) if ACTION.search(t)]
            res_after = [i for i, t in enumerate(texts) if RESUME.search(t) and acts and i > acts[0]]
            if acts and not COVER.search(full):
                start = acts[0]
                if res_after:                                  # "Upload resume", "ATTACH RESUME/CV"
                    end = res_after[0]
                elif start + 1 < len(words) and re.match(r"^(files?)$", texts[start + 1], re.I):
                    end = start + 1                            # "Resume  Choose File"
                else:
                    end = start
                span = words[start:end + 1]
                label = " ".join(texts[start:end + 1])
                score = (100 if len(words) <= 5 else 85) if res_after else 75
                offer(ScreenHit(_union([w.rect for w in span]), score,
                                f"“{label}”" if res_after else f"“{label}” under a Resume/CV label"))
                continue
        # 2. a generic button ("Attach", "Upload", "Choose File", "Select files") under a resume label
        for wi, w in enumerate(words):
            if not ACTION_WORD.match(w.text):
                continue
            ctx = None
            before = " ".join(texts[:wi])
            if COVER.search(before):
                ctx = "cover"
            elif RESUME.search(before):
                ctx = "resume"
            if ctx is None:
                top = w.rect[1]
                for prev in reversed(lines[max(0, li - 4):li]):
                    if top - prev.rect[3] > 350:              # too far above to be its label
                        break
                    if COVER.search(prev.text):
                        ctx = "cover"
                        break
                    if RESUME.search(prev.text):
                        ctx = "resume"
                        break
            if ctx == "resume":
                span = [w]
                if wi + 1 < len(words) and re.match(r"^(files?|a|your|document)$", words[wi + 1].text, re.I):
                    span.append(words[wi + 1])                 # "Choose File", "Select files"
                offer(ScreenHit(_union([x.rect for x in span]), 70,
                                f"“{' '.join(x.text for x in span)}” under a Resume/CV label"))
                break
    if best is None and not any(COVER.search(line.text) for line in lines):
        bare = [line for line in lines if re.fullmatch(r"[^A-Za-z]{0,2}attach(?: files?)?", line.text.strip(), re.I)]
        if len(bare) == 1:
            return ScreenHit(bare[0].rect, 45, "standalone Attach button")
    return best
