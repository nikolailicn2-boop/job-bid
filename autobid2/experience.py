"""Your work history, for forms that ask for it job by job (Workday's "My Experience" page).

Source, in this order:
  1. the resume JSON generated for this application (so the form matches the tailored resume)
  2. the last generated resume JSON (last_resume.json, when you only click "Autofill form")
  3. a work-experience section in profile.txt, one job per line:
         Senior Software Engineer | Mercor | Remote | 09/2024 - Present | Built ...
     or  Senior Software Engineer, Mercor, Remote, 09/2024, 11/2026, Developed ...
Each job: title, company, location, start "MM/YYYY", end "MM/YYYY" (empty when current), current, description.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Optional

MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
PRESENT = re.compile(r"^\s*(present|current(ly)?|now|today|ongoing|till date|to date|-)\s*$", re.I)

TITLE_KEYS = ("title", "job_title", "jobtitle", "position", "role", "designation", "job")
COMPANY_KEYS = ("company", "company_name", "companyname", "employer", "organization", "organisation", "org", "firm")
LOCATION_KEYS = ("location", "city", "place", "work_location")
START_KEYS = ("start", "start_date", "startdate", "from", "begin", "started", "date_start")
END_KEYS = ("end", "end_date", "enddate", "to", "until", "finished", "date_end")
DATES_KEYS = ("dates", "date", "period", "duration", "date_range", "daterange", "tenure", "years")
DESC_KEYS = ("description", "summary", "details", "responsibilities", "bullets", "highlights", "achievements",
             "points", "accomplishments", "duties", "impact", "tasks")


def parse_month_year(s: str) -> tuple[str, bool]:
    """'Jan 2020' / '01/2020' / '2020-01' / '2020' / 'Present' -> ('01/2020', current?)."""
    s = str(s or "").strip()
    if not s:
        return "", False
    if PRESENT.match(s):
        return "", True
    m = re.search(r"\b(\d{1,2})\s*[/.\-]\s*((?:19|20)\d\d)\b", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{int(m.group(1)):02d}/{m.group(2)}", False
    m = re.search(r"\b((?:19|20)\d\d)\s*[/.\-]\s*(\d{1,2})\b", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(2)):02d}/{m.group(1)}", False
    m = re.search(r"\b([A-Za-z]{3,9})\.?,?\s*((?:19|20)\d\d)\b", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return f"{MONTHS[m.group(1)[:3].lower()]:02d}/{m.group(2)}", False
    m = re.search(r"\b((?:19|20)\d\d)\b", s)
    if m:
        return f"01/{m.group(1)}", False
    return "", False


def split_range(s: str) -> tuple[str, str, bool]:
    """'Jan 2020 – Present' -> ('01/2020', '', True)."""
    parts = re.split(r"\s+(?:-|–|—|to|until)\s+|\s*[–—]\s*|(?<=\d)\s*-\s*(?=[A-Za-z]|\d)", str(s or ""), maxsplit=1)
    start, _ = parse_month_year(parts[0])
    end, cur = parse_month_year(parts[1]) if len(parts) > 1 else ("", False)
    return start, end, cur


def _pick(d: dict, keys: tuple) -> Any:
    low = {re.sub(r"[^a-z]", "", str(k).lower()): v for k, v in d.items()}
    for k in keys:
        v = low.get(re.sub(r"[^a-z]", "", k))
        if v not in (None, "", []):
            return v
    return None


def _text(v: Any) -> str:
    if isinstance(v, list):
        items = [(_text(x)) for x in v]
        return " ".join(i.rstrip(".") + "." for i in items if i).strip()
    if isinstance(v, dict):
        return _text(_pick(v, DESC_KEYS) or " ".join(str(x) for x in v.values() if isinstance(x, str)))
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _job(d: dict) -> Optional[dict]:
    title, company = _pick(d, TITLE_KEYS), _pick(d, COMPANY_KEYS)
    if not isinstance(title, str) or not isinstance(company, str) or not title.strip() or not company.strip():
        return None
    start_raw, end_raw = _pick(d, START_KEYS), _pick(d, END_KEYS)
    start, _ = parse_month_year(start_raw) if start_raw else ("", False)
    end, current = parse_month_year(end_raw) if end_raw else ("", False)
    if not start:
        rng = _pick(d, DATES_KEYS)
        if isinstance(rng, str):
            start, end2, cur2 = split_range(rng)
            end, current = end or end2, current or cur2
    if not end_raw and start and not end and not current:
        rng = _pick(d, DATES_KEYS)
        current = not rng or bool(re.search(r"present|current|now", str(rng), re.I))
    if isinstance(d.get("current"), bool):
        current = d["current"]
    loc = _pick(d, LOCATION_KEYS)
    return {"title": title.strip(), "company": company.strip(), "location": _text(loc) if loc else "",
            "start": start, "end": "" if current else end, "current": bool(current),
            "description": _text(_pick(d, DESC_KEYS))[:2000]}


def from_resume_json(text: str) -> list[dict]:
    """Find the list of jobs anywhere in the resume JSON (experience / work / employment …)."""
    try:
        data = json.loads(text) if isinstance(text, str) else text
    except Exception:  # noqa: BLE001
        m = re.search(r"\{.*\}", str(text or ""), re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except Exception:  # noqa: BLE001
            return []
    best: list[dict] = []

    def walk(node: Any, key: str = "") -> None:
        nonlocal best
        if isinstance(node, list) and node and all(isinstance(x, dict) for x in node):
            jobs = [j for j in (_job(x) for x in node) if j]
            score = len(jobs) + (5 if re.search(r"experience|work|employment|career|jobs|positions", key, re.I) else 0)
            best_score = len(best) + (5 if getattr(walk, "_best_key", "") else 0)
            if jobs and score > best_score:
                best = jobs
                walk._best_key = bool(re.search(r"experience|work|employment|career|jobs|positions", key, re.I))
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, str(k))
        elif isinstance(node, list):
            for v in node:
                walk(v, key)

    walk._best_key = ""
    walk(data)
    return best


DATE_TOKEN = re.compile(r"(?:\b\d{1,2}\s*/\s*(?:19|20)\d\d\b|\b(?:19|20)\d\d\s*-\s*\d{1,2}\b|"
                        r"\b[A-Za-z]{3,9}\.?\s+(?:19|20)\d\d\b|\b(?:19|20)\d\d\b|\bpresent\b|\bcurrent\b|\bnow\b)", re.I)


def from_profile_text(text: str) -> list[dict]:
    """Jobs written in profile.txt under a WORK EXPERIENCE / EXPERIENCE heading."""
    lines = (text or "").splitlines()
    jobs, on = [], False
    for raw in lines:
        line = raw.strip()
        if re.match(r"^##+\s*|^[A-Z][A-Z /&]{4,}$", line):          # a heading ("# …" alone is a comment)
            on = bool(re.search(r"experience|employment|work history|career", line, re.I)) and \
                not re.search(r"summary", line, re.I)
            continue
        if not on or not line or line.startswith("#"):
            continue
        line = line.lstrip("-*• ").strip()
        if "|" in line:
            parts = [p.strip() for p in line.split("|")]
        else:
            parts = [p.strip() for p in line.split(",")]
        dates = [i for i, p in enumerate(parts) if DATE_TOKEN.fullmatch(p.strip()) or re.fullmatch(
            r".*\d.*\s*(-|–|—|to)\s*.*", p) and DATE_TOKEN.search(p)]
        if len(parts) < 3 or not dates:
            if jobs and on and not re.search(r"^[A-Za-z ]+:\s", line):    # a description line of the job above
                jobs[-1]["description"] = (jobs[-1]["description"] + " " + line).strip()[:2000]
            continue
        d0 = dates[0]
        head = parts[:d0]
        if len(head) < 2:
            continue
        title, company = head[0], head[1]
        location = ", ".join(head[2:])
        if len(dates) >= 2 and dates[1] == d0 + 1:
            start, _ = parse_month_year(parts[d0])
            end, current = parse_month_year(parts[d0 + 1])
            rest = parts[d0 + 2:]
        else:
            start, end, current = split_range(parts[d0])
            rest = parts[d0 + 1:]
        jobs.append({"title": title, "company": company, "location": location, "start": start,
                     "end": "" if current else end, "current": current,
                     "description": (", " if "|" not in line else " | ").join(rest).strip()[:2000]})
    return jobs


def summary(jobs: list[dict]) -> str:
    return "; ".join(f"{j['title']} @ {j['company']} ({j['start']}–{'now' if j['current'] else j['end']})" for j in jobs)
