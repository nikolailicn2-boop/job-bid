"""Application history and mistake learning.

After every run Autobid saves what the application form asked and what it answered:
  history/applications.jsonl          one line per application (all fields, answers, results, errors)
  history/<date>_<site>_<job>.html    a readable report of that application (mistakes highlighted)
  history/mistakes.json               what Autobid learned: per question, the answers a site REJECTED
                                      (with its error message) and the answer that WORKED after a fix

The next time the same question comes up (same site first, then any site), Autobid answers with the
answer that worked, and never repeats an answer that was rejected.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import threading
from pathlib import Path
from typing import Any, Optional


def norm_label(label: str) -> str:
    t = re.sub(r"\(\s*(required|optional)\s*\)|\*", " ", str(label or "").lower())
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:200]


def _val(v: Any) -> str:
    if isinstance(v, (list, dict, bool)):
        return json.dumps(v, sort_keys=True)
    return str(v if v is not None else "").strip()


class History:
    def __init__(self, folder: str | Path):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.mistakes_path = self.dir / "mistakes.json"
        self.runs_path = self.dir / "applications.jsonl"
        self.lock = threading.Lock()
        self.data: dict[str, dict] = {}
        if self.mistakes_path.is_file():
            try:
                self.data = json.loads(self.mistakes_path.read_text(encoding="utf-8")) or {}
            except Exception:  # noqa: BLE001 - a broken file must not stop a run
                self.data = {}

    # ------------------------------------------------------------------ learned answers
    @staticmethod
    def _keys(site: str, kind: str, label: str) -> list[str]:
        n = norm_label(label)
        return [f"{site or '*'}|{kind}|{n}", f"*|{kind}|{n}"]

    def lookup(self, site: str, kind: str, label: str) -> Optional[dict]:
        """What is known about this question: {"good": value|None, "bad": [values], "errors": [...]}.
        The site's own entry first, then what was learned on any site."""
        site_e, any_e = (self.data.get(k) for k in self._keys(site, kind, label))
        if not site_e and not any_e:
            return None
        good = (site_e or {}).get("good")
        if good in (None, ""):
            good = (any_e or {}).get("good")
        bad = list(dict.fromkeys(((site_e or {}).get("bad") or []) + ((any_e or {}).get("bad") or [])))
        errors = list(dict.fromkeys(((site_e or {}).get("errors") or []) + ((any_e or {}).get("errors") or [])))
        if good is not None and _val(good) in bad:          # it worked later: no longer "bad"
            bad = [b for b in bad if b != _val(good)]
        return {"good": good, "bad": bad, "errors": errors[-5:]}

    def _touch(self, key: str, label: str, site: str, kind: str) -> dict:
        e = self.data.setdefault(key, {"label": label, "site": site or "*", "kind": kind, "good": None,
                                       "bad": [], "errors": [], "count": 0})
        e["count"] = int(e.get("count", 0)) + 1
        e["updated"] = dt.datetime.now().isoformat(timespec="seconds")
        return e

    def bad(self, site: str, kind: str, label: str, value: Any, error: str = "") -> None:
        """The site rejected this answer (red error / not accepted / not confirmed)."""
        v = _val(value)
        with self.lock:
            for k in self._keys(site, kind, label):
                e = self._touch(k, label, site if not k.startswith("*|") else "*", kind)
                if v and v not in e["bad"]:
                    e["bad"] = (e["bad"] + [v])[-12:]
                if _val(e.get("good")) == v:
                    e["good"] = None
                if error and error not in e["errors"]:
                    e["errors"] = (e["errors"] + [error[:300]])[-8:]
            self._save()

    def good(self, site: str, kind: str, label: str, value: Any) -> None:
        """This answer was accepted after a mistake: use it next time."""
        v = _val(value)
        if not v:
            return
        with self.lock:
            for k in self._keys(site, kind, label):
                e = self._touch(k, label, site if not k.startswith("*|") else "*", kind)
                e["good"] = value
                e["bad"] = [b for b in e["bad"] if b != v]
            self._save()

    def forget(self) -> None:
        with self.lock:
            self.data = {}
            self._save()

    def _save(self) -> None:
        tmp = self.mistakes_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.mistakes_path)

    # ------------------------------------------------------------------ run records
    def save_run(self, record: dict) -> Path:
        """Append the application to applications.jsonl and write its HTML report; returns the report."""
        record = dict(record)
        record.setdefault("time", dt.datetime.now().isoformat(timespec="seconds"))
        rows = record.get("form") or []
        record["mistakes"] = sum(1 for r in rows if is_mistake(r))
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{record.get('site') or 'site'}_{record.get('job') or ''}")[:60].strip("_")
        report = self.dir / f"{record['time'][:19].replace(':', '').replace('T', '_')}_{name}.html"
        record["report"] = str(report)
        with self.lock:
            with self.runs_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        report.write_text(render_report(record), encoding="utf-8")
        return report

    def runs(self, limit: int = 200) -> list[dict]:
        if not self.runs_path.is_file():
            return []
        out = []
        for line in self.runs_path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
            try:
                out.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
        return list(reversed(out))


def is_mistake(row: dict) -> bool:
    st = str(row.get("status", ""))
    return bool(row.get("error")) or st.startswith("✖") or "not confirmed" in st or \
        (row.get("required") and not str(row.get("answer", "")).strip())


def render_report(rec: dict) -> str:
    rows = rec.get("form") or []
    esc = lambda s: html.escape(str(s if s is not None else ""))  # noqa: E731
    trs = []
    for r in rows:
        bad = is_mistake(r)
        opts = r.get("options") or []
        trs.append(
            f"<tr class='{'bad' if bad else ''}'><td>{esc(r.get('page', 1))}</td><td>{esc(r.get('question'))}"
            f"{' <b>*</b>' if r.get('required') else ''}</td><td>{esc(r.get('type'))}</td>"
            f"<td class='opts'>{esc(' | '.join(map(str, opts[:25])) + (' …' if len(opts) > 25 else ''))}</td>"
            f"<td><b>{esc(r.get('answer'))}</b></td><td>{esc(r.get('source'))}</td><td>{esc(r.get('status'))}</td>"
            f"<td class='err'>{esc(r.get('error'))}</td></tr>")
    status = "SUBMITTED" if rec.get("submitted") else str(rec.get("status", "")).upper()
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Autobid - {esc(rec.get('job'))}</title>
<style>body{{font:14px Segoe UI,Arial,sans-serif;margin:24px;color:#222}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ddd;padding:6px 8px;vertical-align:top;text-align:left}}th{{background:#f3f4f6}}
tr.bad td{{background:#fff1f0}}.err{{color:#b42318}}.opts{{color:#666;font-size:12px;max-width:320px}}
.pill{{display:inline-block;padding:2px 10px;border-radius:12px;background:#e8f0fe;margin-right:6px}}</style></head><body>
<h2>{esc(rec.get('job') or 'Application')}</h2>
<p><span class="pill">{esc(rec.get('site'))}</span><span class="pill">{esc(rec.get('time'))}</span>
<span class="pill">{esc(status)}</span><span class="pill">{len(rows)} fields</span>
<span class="pill" style="background:{'#fde8e8' if rec.get('mistakes') else '#e7f6ec'}">{esc(rec.get('mistakes', 0))} mistakes</span></p>
<p>{esc(rec.get('url'))}</p>{f"<p class='err'>{esc(rec.get('error'))}</p>" if rec.get('error') else ''}
<table><tr><th>Page</th><th>Question</th><th>Type</th><th>Options</th><th>Answer</th><th>From</th><th>Result</th><th>Site error</th></tr>
{''.join(trs)}</table></body></html>"""
