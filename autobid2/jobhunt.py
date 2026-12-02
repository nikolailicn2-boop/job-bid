"""Job hunt on Jobright: find new remote IT jobs (posted in the last 24 hours, newest first),
open each one in a new tab of the job description browser and run the normal Autobid steps on it.

Loop (until Stop):
  1. the Jobright tab (opened in the job description window when there is none) lists jobs;
  2. jobs already seen, older than 24 h, not remote or not IT are left out; the newest is taken;
  3. it opens in a new tab: the employer's page, or the Jobright job page whose "Apply" leads there;
  4. LinkedIn: that tab is closed and the next job is taken;
  5. otherwise the normal steps run (job description → ChatGPT → Blake PDFs → apply → submit);
  6. the site said "Thank you for applying" → the tab is closed; a failed run leaves its tab open.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

IT_RX = re.compile(
    r"\b(software|developer|develop(ment)?|programmer|engineer(ing)?\b.{0,30}\b(software|data|ml|ai|cloud|platform|"
    r"backend|back[- ]end|frontend|front[- ]end|full[- ]?stack|web|mobile|ios|android|devops|site reliability|"
    r"infrastructure|security|systems?|network|qa|test|automation|integration|application|solutions?|sales engineer)|"
    r"full[- ]?stack|front[- ]?end|back[- ]?end|web (developer|engineer)|mobile|ios|android|devops|dev ops|sre\b|"
    r"site reliability|cloud|aws|azure|gcp|kubernetes|platform engineer|infrastructure|data (engineer|scientist|"
    r"analyst|architect)|machine learning|\bml\b|\bai\b|artificial intelligence|llm|nlp|computer vision|deep learning|"
    r"analytics engineer|bi (developer|engineer|analyst)|business intelligence|database|dba\b|sql|etl|"
    r"cyber|security (engineer|analyst|architect)|infosec|penetration|soc analyst|network (engineer|administrator)|"
    r"system(s)? (administrator|engineer|analyst)|sysadmin|it (support|specialist|manager|analyst|administrator|"
    r"technician|director)|help ?desk|service desk|desktop support|technical support|qa\b|quality assurance|sdet|"
    r"test (engineer|automation)|automation engineer|salesforce|servicenow|sap\b|erp|crm (developer|admin)|"
    r"solutions? architect|software architect|technical architect|tech lead|engineering manager|cto\b|"
    r"python|java\b|javascript|typescript|react|node|golang|\bgo\b developer|rust|c\+\+|c#|\.net|php|ruby|scala|"
    r"blockchain|web3|embedded|firmware|game developer|ui engineer|ux engineer|technical program manager|"
    r"product engineer|prompt engineer|scrum master|it\b)", re.I)
NOT_IT_RX = re.compile(r"\b(nurse|nursing|physician|therapist|pharmac|dental|driver|cdl|warehouse|cashier|"
                       r"retail|sales (associate|representative)|account executive|recruiter|teacher|tutor|"
                       r"accountant|bookkeep|lawyer|attorney|paralegal|chef|cook|janitor|electrician|plumber|"
                       r"mechanic|hvac|caregiver|veterinar)", re.I)
LINKEDIN_RX = re.compile(r"(^|\.)linkedin\.com$|(^|\.)lnkd\.in$", re.I)


def is_it(title: str) -> bool:
    return bool(IT_RX.search(title or "")) and not NOT_IT_RX.search(title or "")


def is_linkedin(url: str) -> bool:
    try:
        return bool(LINKEDIN_RX.search(urlparse(url or "").hostname or ""))
    except ValueError:
        return False


def is_jobright(url: str) -> bool:
    try:
        return bool(re.search(r"(^|\.)jobright\.ai$", urlparse(url or "").hostname or "", re.I))
    except ValueError:
        return False


def pick_jobs(jobs: list[dict], seen: set, max_age_h: float = 24.0, remote_only: bool = True,
              it_only: bool = True) -> tuple[list[dict], dict]:
    """The jobs to apply to, newest first, and why the others were left out."""
    why = {"seen": 0, "old": 0, "no_time": 0, "not_remote": 0, "not_it": 0}
    out, ids = [], set()
    for j in jobs:
        jid = str(j.get("id") or "")
        if not jid or jid in ids:
            continue
        ids.add(jid)
        if jid in seen or (j.get("apply") and j["apply"] in seen):
            why["seen"] += 1
            continue
        age = j.get("age_min")
        if age is None:
            why["no_time"] += 1
            continue
        if age > max_age_h * 60:
            why["old"] += 1
            continue
        if remote_only and not j.get("remote"):
            why["not_remote"] += 1
            continue
        if it_only and not is_it(j.get("title", "")):
            why["not_it"] += 1
            continue
        out.append(j)
    out.sort(key=lambda j: j.get("age_min") or 0)
    return out, why


class Seen:
    """Jobs already taken (kept for 14 days in history/jobright_seen.json)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        cut = time.time() - 14 * 86400
        self.data = {k: v for k, v in self.data.items() if v.get("t", 0) > cut}

    def keys(self) -> set:
        out = set(self.data)
        out |= {v.get("apply") for v in self.data.values() if v.get("apply")}
        return out

    def add(self, job: dict, outcome: str) -> None:
        self.data[str(job.get("id"))] = {"t": time.time(), "title": job.get("title", ""),
                                         "apply": job.get("apply", ""), "outcome": outcome}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        except OSError:
            pass


class StopHunt(Exception):
    pass


class JobHunter:
    def __init__(self, settings, bridge, jd_title: Callable[[], str], run_job: Callable[[dict], dict],
                 log: Callable[[str, str], None], stop, seen_path: Path, sleep: Callable[[float], None] = None):
        self.s = settings
        self.bridge = bridge
        self.jd_title = jd_title                  # the job description window's title right now
        self.run_job = run_job                    # runs the normal Autobid steps, returns the result
        self.log = log
        self.stop = stop
        self.seen = Seen(seen_path)
        self.jobright_tab = ""
        self.window_id = ""
        self.counts = {"applied": 0, "failed": 0, "linkedin": 0}
        self._sleep_fn = sleep

    # ------------------------------------------------------------------ helpers
    def _check(self):
        if self.stop.is_set():
            raise StopHunt()

    def _sleep(self, secs: float):
        end = time.time() + secs
        while time.time() < end:
            self._check()
            time.sleep(min(0.2, max(0.0, end - time.time())))

    def _active(self) -> Optional[dict]:
        """The active tab of the job description window (its top frame)."""
        title = self.jd_title() or ""
        for f in self.bridge.live_frames(6.0):
            tab = (f.get("tab_title") or "").strip()
            if f.get("tab_active") == "1" and f.get("frame_id") in ("0", 0) and tab and title.startswith(tab):
                return f
        return None

    def _tab_frame(self, tab_id: str, within: float = 8.0) -> Optional[dict]:
        for f in self.bridge.live_frames(within):
            if f.get("tab_id") == tab_id and f.get("frame_id") in ("0", 0):
                return f
        return None

    def _tab(self, op: str, via: str = "", **kw) -> dict:
        """A tab operation done by the extension (through the tab whose frame token is `via`)."""
        if via:
            res = self.bridge.send("tab", target=via, timeout=10, check=self._check, op=op, **kw)
        else:
            res = self.bridge.send("tab", window_title=self.jd_title(), timeout=10, settle=0.3,
                                   check=self._check, op=op, **kw)
        r = (res[0].get("result") if res else None) or {}
        if r.get("error"):
            raise RuntimeError(r["error"])
        return r

    def _wait_tab(self, tab_id: str, secs: float = 25.0, url_ok: Callable[[str], bool] = None) -> Optional[dict]:
        end = time.time() + secs
        while time.time() < end:
            self._check()
            f = self._tab_frame(tab_id, 4.0)
            if f and (url_ok is None or url_ok(f.get("url", ""))):
                return f
            time.sleep(0.4)
        return None

    def _via(self) -> str:
        """Any frame of the job description window that can carry a tab command."""
        a = self._active()
        if a:
            self.window_id = a.get("window_id") or self.window_id
            return a["token"]
        for f in self.bridge.live_frames(8.0):
            if f.get("window_id") == self.window_id and f.get("frame_id") in ("0", 0):
                return f["token"]
        return ""

    # ------------------------------------------------------------------ Jobright
    def _jobright(self) -> dict:
        """The Jobright list tab of the job description window, opened (and shown) when needed."""
        f = self._tab_frame(self.jobright_tab) if self.jobright_tab else None
        if f is None:
            for x in self.bridge.live_frames(8.0):
                if is_jobright(x.get("url", "")) and "/jobs/info/" not in x.get("url", "") and \
                        x.get("frame_id") in ("0", 0) and (not self.window_id or x.get("window_id") == self.window_id):
                    f = x
                    break
        if f is None:
            via = self._via()
            if not via:
                raise RuntimeError("the job description browser is not connected to Autobid Fill - "
                                   "open any page in it (and reload it once after updating the extension)")
            r = self._tab("open", via=via, url=self.s.jobright_url, active=True)
            self.log(f"Opened Jobright: {self.s.jobright_url}", "info")
            f = self._wait_tab(r["tab_id"], 40.0)
            if f is None:
                raise RuntimeError("Jobright did not load (is the extension reloaded? are you signed in to Jobright?)")
        self.jobright_tab = f["tab_id"]
        self.window_id = f.get("window_id") or self.window_id
        return f

    def find_jobs(self, refresh: bool) -> list[dict]:
        f = self._jobright()
        self._tab("activate", via=f["token"])                     # a shown tab works at full speed
        if refresh:
            self._tab("reload", via=f["token"])
            self._sleep(2.0)
            f = self._wait_tab(self.jobright_tab, 40.0) or f
            self._sleep(self.s.jobright_settle)
        res = self.bridge.send("jobs", target=f["token"], timeout=60, check=self._check,
                               scrolls=self.s.jobright_scrolls)
        r = (res[0].get("result") if res else None) or {}
        if r.get("error"):
            raise RuntimeError("Jobright: " + r["error"])
        if r.get("signedOut"):
            self.log("Jobright shows no jobs and a Sign in button - sign in to Jobright in that tab.", "warn")
        jobs, why = pick_jobs(r.get("jobs") or [], self.seen.keys(), self.s.jobright_max_age_hours,
                              self.s.jobright_remote_only, self.s.jobright_it_only)
        left = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in why.items() if v)
        self.log(f"Jobright: {len(r.get('jobs') or [])} job(s) on the page, {len(jobs)} new remote IT job(s) "
                 f"from the last {self.s.jobright_max_age_hours:g} h" + (f" (left out: {left})" if left else ""), "info")
        return jobs

    def open_job(self, job: dict) -> tuple[str, str]:
        """Open the job in a new tab; returns (tab_id, url) of the employer's page, or ("", "") to skip."""
        via = self._tab_frame(self.jobright_tab)
        via = via["token"] if via else self._via()
        url = job.get("apply") or job["url"]
        if is_linkedin(url):                                         # known already: no need to open it
            return "", url
        r = self._tab("open", via=via, url=url, active=True)
        tab = r["tab_id"]
        f = self._wait_tab(tab, 40.0)
        if f is None:
            self.log("The job page did not answer (the extension cannot run there) - going on with it anyway.", "warn")
            return tab, url
        if is_jobright(f.get("url", "")) and "/jobs/info/" in f.get("url", ""):
            res = self.bridge.send("jobright_apply", target=f["token"], timeout=30, check=self._check)
            a = (res[0].get("result") if res else None) or {}
            if a.get("apply"):
                job["apply"] = a["apply"]
                if is_linkedin(a["apply"]):
                    self._tab("close", via=f["token"])
                    return "", a["apply"]
                self._tab("go", via=f["token"], url=a["apply"])
                f2 = self._wait_tab(tab, 40.0, url_ok=lambda u: not is_jobright(u))
                return tab, (f2 or {}).get("url", a["apply"])
            if a.get("clicked"):                                     # Jobright opens the employer's page in a new tab
                end = time.time() + 30
                while time.time() < end:
                    self._check()
                    for x in self.bridge.live_frames(4.0):
                        if x.get("opener_id") == tab and x.get("frame_id") in ("0", 0) and not is_jobright(x.get("url", "")):
                            self._tab("close", via=f["token"])       # the Jobright job page is no longer needed
                            self._sleep(0.8)
                            self._tab("activate", via=x["token"])
                            return x["tab_id"], x.get("url", "")
                    g = self._tab_frame(tab, 4.0)
                    if g and not is_jobright(g.get("url", "")):     # it went there in the same tab
                        return tab, g.get("url", "")
                    time.sleep(0.5)
            self.log(f"Could not find where “Apply” leads on Jobright for {job.get('title')} - tab left open.", "warn")
            return "", ""
        return tab, f.get("url", url)

    def close_tab(self, tab_id: str) -> None:
        f = self._tab_frame(tab_id, 15.0)
        if f:
            self._tab("close", via=f["token"])

    # ------------------------------------------------------------------ loop
    def run(self) -> dict:
        refresh = False
        try:
            while True:
                self._check()
                try:
                    jobs = self.find_jobs(refresh)
                except StopHunt:
                    raise
                except Exception as e:  # noqa: BLE001
                    self.log(f"Jobright: {e} - trying again in {self.s.jobright_idle_wait:g} s.", "warn")
                    self.jobright_tab = ""
                    self._sleep(self.s.jobright_idle_wait)
                    continue
                refresh = True
                if not jobs:
                    self.log(f"No new jobs - looking again in {self.s.jobright_idle_wait:g} s.", "info")
                    self._sleep(self.s.jobright_idle_wait)
                    continue
                for job in jobs:
                    self._check()
                    name = f"{job.get('title')}" + (f" @ {job['company']}" if job.get("company") else "")
                    age = job.get("age_min")
                    self.log(f"──── Job: {name} (posted {age // 60} h {age % 60} min ago) ────" if age is not None
                             else f"──── Job: {name} ────", "ok")
                    try:
                        tab, url = self.open_job(job)
                    except StopHunt:
                        raise
                    except Exception as e:  # noqa: BLE001
                        self.log(f"Could not open the job: {e}", "warn")
                        self.seen.add(job, f"open failed: {e}"[:120])
                        continue
                    if not tab:
                        if url and is_linkedin(url):
                            self.counts["linkedin"] += 1
                            self.log("It applies on LinkedIn - skipped (tab closed).", "info")
                            self.seen.add(job, "linkedin")
                        else:
                            self.seen.add(job, "no apply link")
                        continue
                    if is_linkedin(url):
                        self.close_tab(tab)
                        self.counts["linkedin"] += 1
                        self.log("It applies on LinkedIn - skipped (tab closed).", "info")
                        self.seen.add(job, "linkedin")
                        continue
                    self.seen.add(job, "started")
                    self._sleep(self.s.jobright_page_settle)            # let the job page finish loading
                    result = self.run_job(job)
                    if result.get("status") == "stopped":
                        raise StopHunt()
                    if result.get("submitted"):
                        self.counts["applied"] += 1
                        self.seen.add(job, "applied")
                        self.log(f"✔ Applied: {name} - closing its tab.", "ok")
                        try:
                            self.close_tab(tab)
                        except Exception as e:  # noqa: BLE001
                            self.log(f"Could not close the tab: {e}", "warn")
                    else:
                        self.counts["failed"] += 1
                        self.seen.add(job, "failed: " + str(result.get("error") or result.get("status"))[:120])
                        self.log(f"✖ Not finished: {name} - its tab stays open. {result.get('error') or ''}", "warn")
                    self._sleep(1.0)
                    break                                     # newest first: read the list again
        except StopHunt:
            return {"status": "stopped", **self.counts}


# ====================================================================== URL list (the ▶ Run button)
URL_RX = re.compile(r"https?://[^\s<>\"'`,;]+", re.I)


def urls_in_text(text: str) -> list[str]:
    """Every job URL in a .txt file (one per line, or mixed with other text), in order, no duplicates."""
    out, seen = [], set()
    for m in URL_RX.finditer(text or ""):
        u = m.group(0).rstrip(".,;:)]}>\"'")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


TRACKING = re.compile(r"^(utm_.*|gh_src|source|src|ref|referrer|refid|ref_id|lever-source|lever-origin|lever-via|trk|"
                      r"trackingid|tracking_id|fbclid|gclid|msclkid|mc_cid|mc_eid|_hs.*|iis|iisn|jobpipeline|"
                      r"codes|rx_.*|bid|sid|campaign|medium|channel|from|via|origin|share|shared|"
                      r"refererurl|referer|lang|locale|hl)$", re.I)


def url_key(url: str) -> str:
    """The same job always gets the same key, however its URL is written: http/https, www., letter case,
    tracking tags (?utm_source=…, gh_src, lever-source …), #anchors, a trailing / or /apply, the language part
    of Workday links, job-boards vs boards.greenhouse.io …"""
    from urllib.parse import parse_qsl, urlsplit
    u = (url or "").strip()
    try:
        p = urlsplit(u if "://" in u else "https://" + u)
    except ValueError:
        return u.lower()
    host = (p.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    path = re.sub(r"/+", "/", p.path or "/")
    q = dict((k.lower(), v) for k, v in parse_qsl(p.query, keep_blank_values=False))
    m = re.search(r"/jobs/(\d{4,})", path)
    if "greenhouse.io" in host and m:
        return f"greenhouse:{m.group(1)}"
    if q.get("gh_jid"):                                  # Greenhouse job on a company's own career page
        return f"greenhouse:{q['gh_jid']}"
    m = re.match(r"/[^/]+/([0-9a-f-]{36})", path, re.I)
    if host.endswith("lever.co") and m:
        return f"lever:{m.group(1).lower()}"
    if host.endswith("ashbyhq.com") and m:
        return f"ashby:{m.group(1).lower()}"
    if "myworkdayjobs.com" in host or "myworkdaysite.com" in host:
        m = re.search(r"_((?:jr|r|req)?[-_]?\d{3,}[-_a-z0-9]*?)(?:-\d+)?(?:/apply.*)?/?$", path, re.I)
        tenant = host.split(".")[0]
        if m:
            return f"workday:{tenant}:{m.group(1).lower()}"
    if "icims.com" in host:
        m = re.search(r"/jobs/(\d+)", path)
        if m:
            return f"icims:{host}:{m.group(1)}"
    if host.endswith("linkedin.com"):
        m = re.search(r"/jobs/view/(?:[^/]*?-)?(\d{6,})", path) or (
            re.match(r"(\d{6,})$", q.get("currentjobid", "")) and re.match(r"(\d{6,})$", q["currentjobid"]))
        if m:
            return f"linkedin:{m.group(1)}"
    if host.endswith("jobright.ai"):
        m = re.search(r"/jobs/info/([^/]+)", path)
        if m:
            return f"jobright:{m.group(1).lower()}"
    path = re.sub(r"/(apply|application|apply-now|applynow)(/.*)?$", "", path, flags=re.I)
    path = re.sub(r"^/[a-z]{2}(-[a-z]{2})?(?=/)", "", path, flags=re.I) if "myworkday" in host else path
    path = path.rstrip("/").lower() or "/"
    keep = sorted((k, v) for k, v in q.items() if not TRACKING.match(k))
    return host + path + ("?" + "&".join(f"{k}={v}" for k, v in keep) if keep else "")


class UrlList:
    """The imported job URLs and how each one went (kept in history/url_list.json).
    status: pending · running · applied · failed · skipped (LinkedIn / no page) · stopped (Stop pressed: runs again)"""
    TODO = ("pending", "stopped", "running")

    def __init__(self, path: Path):
        import threading
        self.path = Path(path)
        self.lock = threading.Lock()
        try:
            self.items = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.items, list):
                self.items = []
        except (OSError, ValueError):
            self.items = []

    def save(self) -> None:
        with self.lock:
            data = json.dumps(self.items, indent=1)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(data, encoding="utf-8")
        except OSError:
            pass

    def add(self, urls: list[str], source: str = "") -> int:
        """Adds only the jobs not in the list yet (the same job written another way is a repeat too);
        returns how many were new. self.last_add tells how many were repeats and why."""
        with self.lock:
            have = {url_key(x["url"]) for x in self.items}
            new, in_file, in_list = [], 0, 0
            batch = set()
            for u in urls:
                k = url_key(u)
                if k in have:
                    in_list += 1
                elif k in batch:
                    in_file += 1
                else:
                    batch.add(k)
                    new.append(u)
            self.last_add = {"new": len(new), "in_list": in_list, "in_file": in_file}
            for u in new:
                self.items.append({"url": u, "status": "pending", "time": "", "note": "", "title": "",
                                   "tries": 0, "source": source})
        self.save()
        return len(new)

    def next(self) -> Optional[dict]:
        with self.lock:
            return next((x for x in self.items if x["status"] in self.TODO), None)

    def set(self, url: str, status: str, note: str = "", title: str = "") -> None:
        with self.lock:
            for x in self.items:
                if x["url"] == url:
                    x["status"] = status
                    x["time"] = time.strftime("%Y-%m-%d %H:%M")
                    x["note"] = note[:300]
                    if title:
                        x["title"] = title[:120]
                    if status == "running":
                        x["tries"] = int(x.get("tries") or 0) + 1
        self.save()

    def retry_failed(self) -> int:
        n = 0
        with self.lock:
            for x in self.items:
                if x["status"] in ("failed", "skipped"):
                    x["status"], x["note"], n = "pending", "", n + 1
        self.save()
        return n

    def remove(self, urls: list[str]) -> None:
        with self.lock:
            self.items = [x for x in self.items if x["url"] not in set(urls)]
        self.save()

    def clear(self) -> None:
        with self.lock:
            self.items = []
        self.save()

    def counts(self) -> dict:
        c = {"pending": 0, "applied": 0, "failed": 0, "skipped": 0}
        with self.lock:
            for x in self.items:
                k = "pending" if x["status"] in self.TODO else x["status"]
                c[k] = c.get(k, 0) + 1
        return c


class UrlRunner(JobHunter):
    """▶ Run: open the imported job URLs one by one in a new tab of the job description browser and apply.
    Applied -> the tab is closed. Failed -> the tab stays open. LinkedIn -> skipped (tab closed)."""

    def __init__(self, settings, bridge, jd_title, run_job, log, stop, urls: UrlList,
                 on_change: Callable[[], None] = lambda: None):
        super().__init__(settings, bridge, jd_title, run_job, log, stop, Path(urls.path).with_name("url_seen.json"))
        self.urls = urls
        self.on_change = on_change

    def _set(self, url, status, note="", title=""):
        self.urls.set(url, status, note, title)
        self.on_change()

    def open_url(self, url: str) -> tuple[str, str]:
        """New tab with the URL in the job description window -> (tab_id, url it ended on)."""
        if is_jobright(url) and "/jobs/info/" in url:            # a Jobright job page: follow its Apply
            return self.open_job({"id": url, "url": url, "apply": "", "title": url})
        via = self._via()
        if not via:
            raise RuntimeError("the job description browser is not connected to Autobid Fill - show any normal "
                               "web page in it (press F5 once) and run again")
        r = self._tab("open", via=via, url=url, active=True)
        tab = r["tab_id"]
        f = self._wait_tab(tab, 45.0)
        if f is None:
            return tab, url                                         # the page did not answer: try the steps anyway
        self.window_id = f.get("window_id") or self.window_id
        return tab, f.get("url", url)

    def run(self) -> dict:
        try:
            while True:
                self._check()
                item = self.urls.next()
                if item is None:
                    self.log("All URLs of the list are done.", "ok")
                    return {"status": "finished", **self.counts}
                url = item["url"]
                left = self.urls.counts()["pending"]
                self.log(f"──── URL ({left} left): {url} ────", "ok")
                if is_linkedin(url):
                    self.counts["linkedin"] += 1
                    self._set(url, "skipped", "LinkedIn job - skipped")
                    self.log("It is a LinkedIn job - skipped.", "info")
                    continue
                self._set(url, "running", "opening the page")
                try:
                    tab, now = self.open_url(url)
                except StopHunt:
                    raise
                except Exception as e:  # noqa: BLE001
                    self.counts["failed"] += 1
                    self._set(url, "failed", f"could not open the page: {e}")
                    self.log(f"Could not open it: {e}", "warn")
                    if "not connected" in str(e):
                        return {"status": "failed", "error": str(e), **self.counts}
                    continue
                if not tab:
                    self.counts["failed"] += 1
                    self._set(url, "skipped" if is_linkedin(now) else "failed",
                              "applies on LinkedIn - skipped" if is_linkedin(now) else "no Apply link found")
                    continue
                if is_linkedin(now):
                    self.close_tab(tab)
                    self.counts["linkedin"] += 1
                    self._set(url, "skipped", "applies on LinkedIn - skipped (tab closed)")
                    self.log("It applies on LinkedIn - skipped (tab closed).", "info")
                    continue
                self._set(url, "running", "applying")
                self._sleep(self.s.jobright_page_settle)             # let the job page finish loading
                result = self.run_job({"id": url, "url": url, "title": url})
                if result.get("status") == "stopped":
                    self._set(url, "stopped", "Stop pressed - runs again next time")
                    raise StopHunt()
                if result.get("submitted"):
                    self.counts["applied"] += 1
                    self._set(url, "applied", "submitted - the site confirmed it", result.get("job") or "")
                    self.log("✔ Applied - closing its tab.", "ok")
                    try:
                        self.close_tab(tab)
                    except Exception as e:  # noqa: BLE001
                        self.log(f"Could not close the tab: {e}", "warn")
                else:
                    self.counts["failed"] += 1
                    why = str(result.get("error") or result.get("status") or "not submitted")
                    self._set(url, "failed", why, result.get("job") or "")
                    self.log(f"✖ Not finished - its tab stays open. {why}", "warn")
                self._sleep(1.0)
        except StopHunt:
            return {"status": "stopped", **self.counts}
