import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from autobid2.bridge import Bridge
from autobid2.config import Settings
from autobid2.jobhunt import JobHunter, Seen, UrlList, UrlRunner, is_it, is_linkedin, pick_jobs, urls_in_text

WEB = os.path.join(os.path.dirname(__file__), "web")


class PickTests(unittest.TestCase):
    def test_it_titles(self):
        for t in ("Senior Software Engineer", "Backend Developer (Go)", "Data Engineer", "DevOps Engineer",
                  "Machine Learning Engineer", "IT Support Specialist", "Full Stack Developer", "QA Automation Engineer",
                  "Cloud Architect", "Cybersecurity Analyst", "Salesforce Developer"):
            self.assertTrue(is_it(t), t)
        for t in ("Registered Nurse", "Truck Driver CDL", "Retail Sales Associate", "Accountant", "HVAC Technician"):
            self.assertFalse(is_it(t), t)

    def test_linkedin(self):
        self.assertTrue(is_linkedin("https://www.linkedin.com/jobs/view/1"))
        self.assertTrue(is_linkedin("https://lnkd.in/abc"))
        self.assertFalse(is_linkedin("https://boards.greenhouse.io/x"))
        self.assertFalse(is_linkedin("https://notlinkedin.com.example.org/"))

    def test_pick_newest_recent_remote_it(self):
        jobs = [{"id": "a", "title": "Software Engineer", "age_min": 300, "remote": True},
                {"id": "b", "title": "Software Engineer", "age_min": 30, "remote": True},
                {"id": "c", "title": "Software Engineer", "age_min": 25 * 60, "remote": True},
                {"id": "d", "title": "Software Engineer", "age_min": 10, "remote": False},
                {"id": "e", "title": "Nurse", "age_min": 10, "remote": True},
                {"id": "f", "title": "Software Engineer", "age_min": None, "remote": True},
                {"id": "g", "title": "Data Engineer", "age_min": 5, "remote": True}]
        out, why = pick_jobs(jobs, {"g"})
        self.assertEqual([j["id"] for j in out], ["b", "a"])
        self.assertEqual(why, {"seen": 1, "old": 1, "no_time": 1, "not_remote": 1, "not_it": 1})

    def test_seen_file(self):
        with tempfile.TemporaryDirectory() as d:
            s = Seen(Path(d) / "seen.json")
            s.add({"id": "x", "title": "T", "apply": "https://a.example/1"}, "applied")
            again = Seen(Path(d) / "seen.json")
            self.assertEqual(again.keys(), {"x", "https://a.example/1"})


class UrlListTests(unittest.TestCase):
    def test_urls_from_text(self):
        text = ("https://boards.greenhouse.io/acme/jobs/1\n\n  https://jobs.ashbyhq.com/x/123,  \n"
                "Senior Dev - https://acme.wd1.myworkdayjobs.com/en-US/careers/job/Remote/SWE_R1.\n"
                "https://boards.greenhouse.io/acme/jobs/1\nnot a url")
        self.assertEqual(urls_in_text(text), ["https://boards.greenhouse.io/acme/jobs/1", "https://jobs.ashbyhq.com/x/123",
                                              "https://acme.wd1.myworkdayjobs.com/en-US/careers/job/Remote/SWE_R1"])

    def test_repeats_are_not_added(self):
        from autobid2.jobhunt import url_key
        with tempfile.TemporaryDirectory() as d:
            ul = UrlList(Path(d) / "urls.json")
            ul.add(["https://boards.greenhouse.io/acme/jobs/4012345"])
            n = ul.add(["http://job-boards.greenhouse.io/acme/jobs/4012345?gh_src=li",            # same job
                        "https://acme.wd1.myworkdayjobs.com/en-US/Careers/job/Remote/SWE_R12345-1/apply",
                        "https://acme.wd1.myworkdayjobs.com/Careers/job/Remote/SWE_R12345",         # same as above
                        "https://www.acme.com/careers/job/9/?utm_source=x", "https://acme.com/careers/job/10"])
            self.assertEqual(n, 3)
            self.assertEqual(ul.last_add, {"new": 3, "in_list": 1, "in_file": 1})
            self.assertEqual(len(ul.items), 4)
        self.assertNotEqual(url_key("https://acme.com/careers?id=1"), url_key("https://acme.com/careers?id=2"))

    def test_list_keeps_status(self):
        with tempfile.TemporaryDirectory() as d:
            ul = UrlList(Path(d) / "urls.json")
            self.assertEqual(ul.add(["https://a.example/1", "https://a.example/2"], "x.txt"), 2)
            self.assertEqual(ul.add(["https://a.example/2", "https://a.example/3"]), 1)
            ul.set("https://a.example/1", "applied", "ok")
            ul.set("https://a.example/2", "failed", "error")
            again = UrlList(Path(d) / "urls.json")
            self.assertEqual(again.next()["url"], "https://a.example/3")
            self.assertEqual(again.counts(), {"pending": 1, "applied": 1, "failed": 1, "skipped": 0})
            self.assertEqual(again.retry_failed(), 1)
            self.assertEqual(again.next()["url"], "https://a.example/2")


class JobrightLiveTests(unittest.TestCase):
    def test_url_list(self):
        """▶ Run: each URL in a new tab; applied -> tab closed; failed -> tab kept; LinkedIn -> skipped."""
        b = Bridge(port=0)
        self.assertTrue(b.start())
        port = b.port
        done, title_file = f"/tmp/jr_done_{port}", f"/tmp/jr_title_{port}"
        proc = subprocess.Popen(["node", "run_jobright.js", str(port), "240"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        runs = []
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            s = Settings(jobright_page_settle=0.5)

            def jd_title():
                try:
                    return Path(title_file).read_text()
                except OSError:
                    return ""

            def run_job(job):
                runs.append((job["url"], jd_title()))
                ok = job["url"].endswith("/good")
                return {"status": "success" if ok else "failed", "submitted": ok, "error": "" if ok else "form error",
                        "job": jd_title().replace(" - Google Chrome", "")}
            with tempfile.TemporaryDirectory() as d:
                ul = UrlList(Path(d) / "urls.json")
                ul.add(["https://careers.acme-example.com/jobs/good", "https://www.linkedin.com/jobs/view/9",
                        "https://careers.acme-example.com/jobs/bad"])
                changes = []
                r = UrlRunner(s, b, jd_title, run_job, lambda m, level="info": None, threading.Event(), ul,
                              on_change=lambda: changes.append(1)).run()
                items = {x["url"]: (x["status"], x["title"]) for x in ul.items}
            open(done, "w").close()
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err[-2000:])
            st = json.loads(out.strip().splitlines()[-1])
        finally:
            proc.kill()
            b.stop()
            for f in (done, title_file):
                if os.path.exists(f):
                    os.remove(f)
        self.assertEqual(r, {"status": "finished", "applied": 1, "failed": 1, "linkedin": 1})
        self.assertEqual([u for u, _ in runs], ["https://careers.acme-example.com/jobs/good",
                                                "https://careers.acme-example.com/jobs/bad"])
        self.assertTrue(runs[0][1].startswith("Careers good"))          # the new tab is the one shown
        self.assertEqual(items, {"https://careers.acme-example.com/jobs/good": ("applied", "Careers good"),
                                 "https://www.linkedin.com/jobs/view/9": ("skipped", ""),
                                 "https://careers.acme-example.com/jobs/bad": ("failed", "Careers bad")})
        self.assertEqual(st["open"], ["https://careers.acme-example.com/jobs/bad",      # failed: kept open
                                      "https://careers.acme-example.com/jobs/start"])
        self.assertTrue(changes)

    def test_hunt(self):
        b = Bridge(port=0)
        self.assertTrue(b.start())
        port = b.port
        done = f"/tmp/jr_done_{port}"
        title_file = f"/tmp/jr_title_{port}"
        proc = subprocess.Popen(["node", "run_jobright.js", str(port), "240"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        stop = threading.Event()
        runs, logs = [], []
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            self.assertTrue(b.connected())
            s = Settings(jobright_idle_wait=1.0, jobright_settle=1.0, jobright_scrolls=0, jobright_page_settle=0.5)

            def jd_title():
                try:
                    return Path(title_file).read_text()
                except OSError:
                    return ""

            def run_job(job):
                runs.append((job["id"], jd_title()))
                return {"status": "success" if job["id"] == "j-site" else "failed",
                        "submitted": job["id"] == "j-site", "error": "" if job["id"] == "j-site" else "form error"}

            def log(msg, level="info"):
                logs.append(msg)
                if msg.startswith("No new jobs"):
                    stop.set()
            with tempfile.TemporaryDirectory() as d:
                h = JobHunter(s, b, jd_title, run_job, log, stop, Path(d) / "seen.json")
                r = h.run()
                seen = json.loads((Path(d) / "seen.json").read_text())
            open(done, "w").close()
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err[-2000:])
            st = json.loads(out.strip().splitlines()[-1])
        finally:
            proc.kill()
            b.stop()
            for f in (done, title_file):
                if os.path.exists(f):
                    os.remove(f)
        # newest first: LinkedIn (2 h) skipped, DevOps (3 h, Apply opens a new tab) failed, Backend (5 h) applied
        self.assertEqual([x[0] for x in runs], ["j-click", "j-site"], logs)
        self.assertTrue(runs[0][1].startswith("Careers clicked-j-click"), runs)   # the job tab is the one shown
        self.assertTrue(runs[1][1].startswith("Careers backend"), runs)
        self.assertEqual(r, {"status": "stopped", "applied": 1, "failed": 1, "linkedin": 1})
        self.assertEqual(st["open"], ["https://careers.acme-example.com/jobs/clicked-j-click",   # failed: kept
                                      "https://careers.acme-example.com/jobs/start",
                                      "https://jobright.ai/jobs/recommend"], st)
        self.assertEqual({k: v["outcome"] for k, v in seen.items()},
                         {"j-li": "linkedin", "j-click": "failed: form error", "j-site": "applied"})


if __name__ == "__main__":
    unittest.main()
