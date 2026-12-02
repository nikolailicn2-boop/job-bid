"""Turn the text copied from a job page (Ctrl+A, Ctrl+C) into a clean job description.

Conservative on purpose: it never cuts the top of the page (the job title and company usually
sit there and the resume needs them). It only removes noise and the "similar jobs" / footer
part that job sites append after the description.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# lines that start the clutter after the actual job description (lower-case, line starts with)
END_MARKERS = (
    "similar jobs", "more jobs like this", "people also viewed", "people you can reach out to",
    "jobs you may be interested in", "recommended jobs", "set alert for similar jobs",
    "show more jobs", "explore more jobs", "related jobs", "other jobs at", "more jobs from",
    "looking for talent?", "report this job", "report job", "similar searches",
    "about the company",           # LinkedIn's company box after the description
)
FOOTER_RE = re.compile(r"^(©|copyright\b|\(c\) ?\d{4}|privacy policy|cookie (policy|settings)|terms of (use|service)"
                       r"|user agreement|accessibility\b|all rights reserved)", re.I)
JD_WORDS = ("responsibilit", "requirement", "qualification", "experience", "skills", "about the",
            "you will", "you'll", "we are looking", "what you", "role", "benefits", "salary", "apply")
INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)


@dataclass
class JobDescription:
    text: str
    original_chars: int
    cut_at: str = ""            # marker where the clutter was cut ("" = nothing cut)
    jd_score: int = 0           # how many typical job-description words were seen

    @property
    def looks_like_jd(self) -> bool:
        return self.jd_score >= 3 and len(self.text) >= 300


def clean(text: str) -> str:
    text = (text or "").translate(INVISIBLE).replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    out: list[str] = []
    for line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if out and line and line == out[-1]:          # repeated line (sites often duplicate titles)
            continue
        out.append(line)
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_job_description(page_text: str, trim: bool = True, max_chars: int = 20000) -> JobDescription:
    original = len(page_text or "")
    text = clean(page_text)
    cut_at = ""
    if trim and text:
        lines = text.split("\n")
        min_line = int(len(lines) * 0.35)               # never cut in the first third
        for i, line in enumerate(lines):
            if i < min_line or len(line) > 80:
                continue
            low = line.lower()
            if low.startswith(END_MARKERS) or FOOTER_RE.match(line):
                kept = "\n".join(lines[:i]).strip()
                if len(kept) >= 400:
                    text, cut_at = kept, line[:40]
                break
    if len(text) > max_chars:
        text, cut_at = text[:max_chars].rsplit("\n", 1)[0], cut_at or f"length limit ({max_chars} chars)"
    low = text.lower()
    score = sum(1 for w in JD_WORDS if w in low)
    return JobDescription(text=text, original_chars=original, cut_at=cut_at, jd_score=score)
