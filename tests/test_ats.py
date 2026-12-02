"""End to end on replicas of Greenhouse, Ashby, Workday and iCIMS application forms:
profile.txt -> Autobid's answer rules -> bridge -> the real extension scripts in headless Chromium,
including react-select dropdowns, Workday prompts, hidden iCIMS selects and multi-page forms."""
import contextlib
import json
import os
import subprocess
import threading
import time
import unittest

try:                                            # same module name as unittest discovery uses
    import test_runner as TR                    # noqa: F401  (installs the fake pyautogui / pyperclip)
    from test_extension import WEB, _node_ok
except ImportError:
    from tests import test_runner as TR         # noqa: F401
    from tests.test_extension import WEB, _node_ok
from autobid2 import runner as R
from autobid2 import winapi as W
from autobid2.bridge import Bridge
from autobid2.config import Settings
from autobid2.profile import parse_profile

PROFILE = """Name: Jane Doe
Email: jane@example.com
Phone: +1 555 0100
Location: Austin, TX, United States
City: Austin
State: Texas
Country: United States
LinkedIn: https://linkedin.com/in/janedoe
Years of experience: 8
Salary expectation: $160,000
Authorized to work in the US: Yes
Require sponsorship: No
Willing to relocate: Yes
How did you hear: LinkedIn
Pronouns: she/her
Years of Python experience: 7
Address: 1234 Elm Street, Austin, TX 78701
Education: B.S. Computer Science, University of Texas at Austin, 2012 - 2016
"""


@unittest.skipUnless(_node_ok(), "Node.js + Playwright not installed")
class ATSTests(unittest.TestCase):
    def setUp(self):
        __import__("autobid2.mail", fromlist=["USED"]).USED.clear()   # codes used by earlier tests
        __import__("autobid2.runner", fromlist=["COPIED"]).COPIED.clear()   # JSONs copied by earlier tests
        _lr = __import__("autobid2.runner", fromlist=["LAST_RESUME"]).LAST_RESUME
        if _lr.is_file():
            _lr.unlink()
        import tempfile
        from pathlib import Path
        self._last = R.LAST_RESUME                       # no "last generated resume" from other tests
        R.LAST_RESUME = Path(tempfile.mkdtemp()) / "last_resume.json"
        self._tz = os.environ.get("TZ")                # "this computer" is in Pacific time for these tests
        os.environ["TZ"] = "America/Los_Angeles"
        time.tzset()
        self.saved = (W.is_window, W.activate, R.uia.thread_init)
        W.is_window = lambda h: True
        W.activate = lambda h, timeout=2.0: True
        R.uia.thread_init = lambda: contextlib.nullcontext()

    def tearDown(self):
        R.LAST_RESUME = self._last
        W.is_window, W.activate, R.uia.thread_init = self.saved
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()

    def run_site(self, site, title, **kw):
        b = Bridge(port=0)
        self.assertTrue(b.start())
        done = f"/tmp/ats_done_{b.port}"
        port = b.port
        gui = __import__("sys").modules["pyautogui"]
        saved = (getattr(gui, "click", None), getattr(gui, "write", None), W.visible_rect, R.uia.document_rect)
        gui.click = lambda x, y, *a, **k: open(f"/tmp/ats_click_{port}", "w").write(f"{x} {y}")
        gui.write = lambda text, *a, **k: (time.sleep(0.8), open(f"/tmp/ats_keys_{port}", "w").write(text))
        W.visible_rect = lambda h: (0, 0, 1200, 900)
        R.uia.document_rect = lambda h: None
        self.addCleanup(lambda: (setattr(gui, "click", saved[0]), setattr(gui, "write", saved[1]),
                                 setattr(W, "visible_rect", saved[2]), setattr(R.uia, "document_rect", saved[3])))
        proc = subprocess.Popen(["node", "run_ats_live.js", site, str(b.port), "150", title], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            self.assertTrue(b.connected())
            events = []
            s = Settings(action_delay=0, poll_interval=0.01, form_use_chatgpt=False, next_page_timeout=15,
                         site_email="jane@example.com", site_password="123qwe!@#QWE")
            r = R.Runner(s, W.WindowInfo(1, f"{title} - Google Chrome"), None, {}, lambda k, **d: events.append((k, d)),
                         threading.Event(), start_at=kw.get("start_at", "form_read"), profile=parse_profile(PROFILE), bridge=b,
                         upload_file=kw.get("upload_file"), mailbox=kw.get("mailbox"), history=kw.get("history"))
            r.json_text = kw.get("json_text", "")
            r.run()
            result = [d for k, d in events if k == "done"][0]["result"]
            open(done, "w").close()
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err[-2000:])
            return result, json.loads(out.strip().splitlines()[-1]), events
        finally:
            proc.kill()
            b.stop()
            if os.path.exists(done):
                os.remove(done)

    def test_success_page_ends_the_run(self):
        """Ashby after Submit: only "Your application was successfully submitted" - that is success, not
        "no form fields found"."""
        result, _, _ = self.run_site("thanks", "Apply")
        self.assertEqual(result["status"], "success", result["error"])
        self.assertTrue(result["submitted"])

    def test_greenhouse(self):
        import datetime as dt
        from autobid2.mail import Mail

        class Box:                                  # the security code email arrives after Submit
            name = "fake"

            def recent(self, top=15):
                return [Mail("Junk", "Greenhouse", "no-reply@us.greenhouse-mail.io", "Security code for your application",
                             dt.datetime.now(dt.timezone.utc), "",
                             "Copy and paste this code into the security code field on your application:\n\nHk7pQ2xa")]
        result, st, _ = self.run_site("greenhouse", "Apply", mailbox=Box())
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual({k: st[k] for k in ("first_name", "last_name", "email", "phone", "country", "location",
                                             "auth", "sponsor", "hear", "gender", "linkedin")},
                         {"first_name": "Jane", "last_name": "Doe", "email": "jane@example.com", "phone": "+1 555 0100",
                          "country": "United States", "location": "Austin, Texas, United States", "auth": "Yes",
                          "sponsor": "No", "hear": ["LinkedIn"], "gender": "Decline To Self Identify",
                          "linkedin": "https://linkedin.com/in/janedoe"})
        self.assertEqual(st["found"], "Other")                       # "How did you find this job?": no LinkedIn
        self.assertEqual({k: st[k] for k in ("school", "degree", "discipline", "eduStart", "eduEnd")},
                         {"school": "University of Texas at Austin", "degree": "Bachelor's Degree",
                          "discipline": "Computer Science", "eduStart": "2012", "eduEnd": "2016"})   # Education block
        self.assertTrue(st["submitted"] and result["submitted"])     # Submit pressed, confirmation seen
        self.assertEqual((st["code"], st["codeAsked"]), ("Hk7pQ2xa", 1))   # code asked after Submit, from Outlook

    def test_ashby(self):
        result, st, _ = self.run_site("ashby", "Apply")
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual({k: st[k] for k in ("name", "email", "phone", "location", "relocate", "years", "pronouns")},
                         {"name": "Jane Doe", "email": "jane@example.com", "phone": "+1 555 0100",
                          "location": "Austin, Texas, United States", "relocate": "Yes", "years": "6+",
                          "pronouns": "She/her"})
        self.assertTrue(st["agree"])                                   # required consent ticked
        self.assertEqual(st["relocate"], "Yes")                        # pill not toggled off again
        self.assertTrue(st["where"])                                   # hidden checkbox group ticked
        self.assertTrue(st["team"])                                    # optional question answered too
        self.assertTrue(st["submitted"] and result["submitted"])

    RESUME_JSON = json.dumps({"name": "Jane Doe", "experience": [
        {"title": "Senior Software Engineer", "company": "Mercor", "location": "Remote", "dates": "Sep 2024 - Present",
         "bullets": ["Built agent systems in Python", "Led the migration to Go"]},
        {"title": "Software Engineer", "company": "Hint Health", "location": "San Francisco, CA", "start": "01/2022",
         "end": "08/2024", "description": "Developed healthcare platform services."}]})

    def test_workday_three_pages(self):
        result, st, events = self.run_site("workday", "Apply", json_text=self.RESUME_JSON)
        # My Experience: Workday's two pre-filled jobs deleted, the resume's two jobs added one by one
        self.assertEqual(st["exps"], [
            {"title": "Senior Software Engineer", "company": "Mercor", "location": "Remote", "current": True,
             "from": "09/2024", "to": "", "desc": "Built agent systems in Python. Led the migration to Go."},
            {"title": "Software Engineer", "company": "Hint Health", "location": "San Francisco, CA", "current": False,
             "from": "01/2022", "to": "08/2024", "desc": "Developed healthcare platform services."}])
        self.assertEqual(st["eduAdded"], 0)                         # Education's Add button left alone
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(st["page"], 5)                       # through the empty page to Review, never Submit
        self.assertEqual((st["address1"], st["postal"], st["sname"]), ("1234 Elm Street", "78701", "Jane Doe"))
        self.assertEqual(st["sdate"], time.strftime("%m/%d/%Y"))   # Self Identify date: today, typed with keys
        self.assertTrue(st["submitted"] and result["submitted"])   # Submit on the Review page
        self.assertEqual({k: st[k] for k in ("source", "prev", "country", "first", "last", "city", "state", "device",
                                             "phonecode", "phone", "auth", "sponsor")},
                         {"source": "LinkedIn Job Posting", "prev": "No", "country": "United States of America",
                          "first": "Jane", "last": "Doe", "city": "Austin", "state": "Texas", "device": "Mobile Phone",
                          "phonecode": "United States of America (+1)", "phone": "5550100", "auth": "Yes", "sponsor": "No"})
        self.assertEqual(st["noncompete"], "No")              # empty, optional-looking: fixed after the red error
        logs = [d.get("msg", "") for k, d in events if k == "log"]
        self.assertTrue(any("Fixing the errors" in t for t in logs), logs)
        self.assertGreaterEqual(len(result["form"]), 12)                # rows of both pages

    def test_workday_resume_on_a_later_page(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "Jane_Doe_Resume.pdf"
            pdf.write_bytes(b"%PDF-1.4 test")
            result, st, events = self.run_site("workday", "Apply", start_at="jd_back", upload_file=str(pdf))
        self.assertEqual(result["status"], "success", result["error"])
        self.assertTrue(result["attached"])
        self.assertEqual((st["resume"], st["page"], st["auth"]), ("Jane_Doe_Resume.pdf", 5, "Yes"))
        later = [d["detail"] for k, d in events if k == "step" and d["key"] == "find_attach" and d["status"] == "done"]
        self.assertIn("attached on the page that has one", later[0])

    def test_icims_apply_email_next_then_form(self):
        # job page (in the iCIMS frame) -> "Apply for this job online" -> Email + privacy box -> Next -> form -> Submit
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "Jane_Doe_Resume.pdf"
            pdf.write_bytes(b"%PDF-1.4 test")
            result, st, events = self.run_site("icims_flow", "Careers - Acme | Apply", start_at="jd_back",
                                               upload_file=str(pdf))
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual((st["login"], st["via"]), ("jane@example.com", "job>login"))
        self.assertEqual((st["resume"], st["parsed"]), ("Jane_Doe_Resume.pdf", 1))   # iCIMS read the resume ...
        self.assertTrue(result["attached"])                    # ... and Autobid filled the rest AFTER that
        logs = [d.get("msg", "") for k, d in events if k == "log"]
        self.assertTrue(any("finished reading the resume" in t for t in logs), logs)
        self.assertEqual({k: st[k] for k in ("first", "last", "country", "state", "adult", "sponsor", "page", "submitted",
                                             "pwok", "tz", "gender")},
                         {"first": "Jane", "last": "Doe", "country": "US", "state": "TX", "adult": "Y", "sponsor": "No",
                          "page": 3, "submitted": True, "pwok": True, "tz": "(GMT-08:00) Pacific Time (US & Canada)",
                          "gender": "I decline to self-identify"})       # Submit -> next page -> Submit -> thanks
        self.assertTrue(result["submitted"])
        flow = [d["detail"] for k, d in events if k == "step" and d["key"] == "site_flow" and d["status"] == "done"]
        self.assertIn("application form open", flow[0])
        self.assertNotIn("WRONG", st.get("_title", ""))

    def test_workday_learns_from_mistakes(self):
        # 1st application: Workday rejects "555 0100" (numbers only) -> fixed to "5550100", learned.
        # 2nd application: "5550100" is used right away - no error, no fixing round.
        import tempfile
        from autobid2.history import History
        with tempfile.TemporaryDirectory() as d:
            h = History(d)
            r1, st1, ev1 = self.run_site("workday", "Apply", history=h)
            self.assertEqual(r1["status"], "success", r1["error"])
            logs1 = [x.get("msg", "") for k, x in ev1 if k == "log"]
            self.assertTrue(any("Fixing the errors" in t for t in logs1))
            learned = h.lookup("workday", "text", "Phone Number")
            self.assertEqual((learned["good"], learned["bad"]), ("5550100", ["555 0100"]))
            self.assertTrue(r1.get("history_report", "").endswith(".html"))
            run = h.runs()[0]
            self.assertTrue(run["submitted"])
            self.assertTrue(any(row["question"] == "Phone Number" for row in run["form"]))
            r2, st2, ev2 = self.run_site("workday", "Apply", history=History(d))
            self.assertEqual(r2["status"], "success", r2["error"])
            self.assertEqual(st2["phone"], "5550100")
            logs2 = [x.get("msg", "") for k, x in ev2 if k == "log"]
            self.assertFalse(any("Fixing the errors" in t for t in logs2), logs2)
            row = next(r for r in r2["form"] if r["question"] == "Phone Number")
            self.assertEqual(row["source"], "learned")

    def test_icims_in_frame_two_pages(self):
        result, st, _ = self.run_site("icims", "Careers - Acme | Apply")
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(st, {"first": "Jane", "last": "Doe", "email": "jane@example.com", "country": "US",
                              "state": "TX", "adult": "Y", "sponsor": "No", "page": 3, "submitted": True, "resume": "",
                              "parsed": 0, "pwok": True, "tz": "(GMT-08:00) Pacific Time (US & Canada)",
                              "gender": "I decline to self-identify"})
        self.assertTrue(result["submitted"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(_node_ok(), "Node.js + Playwright not installed")
class WorkdaySignInTests(unittest.TestCase):
    """Apply -> Autofill with Resume -> Create Account -> (verification email) -> Sign In -> upload resume
    -> Continue -> fill every page -> Submit on Review."""
    setUp = ATSTests.setUp
    tearDown = ATSTests.tearDown

    def run_flow(self, verify, trusted=False, existing=False, social=False):
        import datetime as dt
        import tempfile
        from pathlib import Path
        from autobid2.mail import Mail
        b = Bridge(port=0)
        self.assertTrue(b.start())
        port = b.port
        done, tokf = f"/tmp/wd_done_{port}", f"/tmp/wd_token_{port}"

        class FakeMailbox:                      # the verification email arrives (in Junk) once the account exists
            name = "fake"

            def recent(self, top=15):
                tok = open(tokf).read().strip() if os.path.exists(tokf) else ""
                if not tok:
                    return []
                body = ("Please verify your account.\nVerify Account\n\nLinks:\n"
                        "https://www.workday.com/en-us/privacy.html\n"
                        "https://nam12.safelinks.protection.outlook.com/?url=https%3A%2F%2Facme.wd1.myworkdayjobs.com"
                        f"%2Fen-US%2FExternal%2Factivate%2F{tok}&data=x")
                return [Mail("Junk", "Acme", "acme@myworkday.com", "Verify your candidate account",
                             dt.datetime.now(dt.timezone.utc), body[:80], body)]

        gui = __import__("sys").modules["pyautogui"]
        saved = (getattr(gui, "click", None), W.visible_rect, R.uia.document_rect)
        gui.click = lambda x, y, *a, **k: open(f"/tmp/wd_click_{port}", "w").write(f"{x} {y}")
        W.visible_rect = lambda h: (0, 0, 1200, 900)          # the page fills the window (viewport 1200x900)
        R.uia.document_rect = lambda h: None
        self.addCleanup(lambda: (setattr(gui, "click", saved[0]), setattr(W, "visible_rect", saved[1]),
                                 setattr(R.uia, "document_rect", saved[2])))
        proc = subprocess.Popen(["node", "run_wd_site.js", str(port), "200", "1" if verify else "0", "1" if trusted else "0",
                                 "1" if existing else "0", "1" if social else "0"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=WEB)
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            with tempfile.TemporaryDirectory() as d:
                pdf = Path(d) / "Kevin_Willet_Resume.pdf"
                pdf.write_bytes(b"%PDF-1.4 test")
                events = []
                s = Settings(action_delay=0, poll_interval=0.01, form_use_chatgpt=False, next_page_timeout=15,
                             site_email="kevin_willet3220@outlook.com", site_password="123qwe!@#QWE")
                R.Runner(s, W.WindowInfo(1, "Full Stack AI Software Engineer - Google Chrome"), None, {},
                         lambda k, **dd: events.append((k, dd)), threading.Event(), start_at="jd_back",
                         profile=parse_profile(PROFILE), bridge=b, upload_file=str(pdf), mailbox=FakeMailbox()).run()
            result = [dd for k, dd in events if k == "done"][0]["result"]
            open(done, "w").close()
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err[-2000:])
            return result, json.loads(out.strip().splitlines()[-1]), events
        finally:
            proc.kill()
            b.stop()
            for f in (done, tokf):
                if os.path.exists(f):
                    os.remove(f)

    def check(self, result, st, flow):
        self.assertEqual(result["status"], "success", result["error"])
        self.assertEqual(st["flowLog"], flow)
        self.assertEqual(st["resume"], "Kevin_Willet_Resume.pdf")
        self.assertEqual(st["info"], {"first": "Jane", "last": "Doe", "phone": "555 0100", "sponsor": "No"})
        self.assertEqual(st["url"], "/en-US/External/apply/review")
        self.assertTrue(st["submitted"] and result["submitted"])       # Submit pressed on Review, confirmed
        self.assertTrue(result["attached"])

    def test_create_account_then_signed_in(self):
        result, st, _ = self.run_flow(verify=False)
        self.check(result, st, ["apply-script", "autofill", "created"])

    def test_create_account_verify_email_sign_in(self):
        result, st, _ = self.run_flow(verify=True)
        self.check(result, st, ["apply-script", "autofill", "created", "verified", "signin"])

    def test_sign_in_with_email_page(self):
        # Sign in with Google/…/email -> email -> Create Account (under the form) -> create -> email -> sign in
        result, st, _ = self.run_flow(verify=False, social=True)
        self.check(result, st, ["apply-script", "autofill", "email", "created", "email", "signin"])

    def test_account_already_exists_signs_in(self):
        result, st, _ = self.run_flow(verify=False, existing=True)
        self.check(result, st, ["apply-script", "autofill", "signin"])

    def test_apply_ignores_simulated_clicks_real_click_by_extension(self):
        """Apply only reacts to a genuine click: the extension sends one (Chrome's debugger) - no real mouse."""
        result, st, events = self.run_flow(verify=False, trusted=True)
        self.check(result, st, ["apply-mouse", "autofill", "created"])
        logs = [d.get("msg", "") for k, d in events if k == "log"]
        self.assertTrue(any("real click: clicked by the extension" in t for t in logs), logs)


@unittest.skipUnless(_node_ok(), "Node.js + Playwright not installed")
class GenericSiteTests(unittest.TestCase):
    """Any other career site: Apply Now (new window) -> Log In -> Sign up -> create account -> Log In ->
    application form (resume, How did you hear, US person) -> Submit -> Thank you."""
    setUp = ATSTests.setUp
    tearDown = ATSTests.tearDown

    def test_apply_signup_login_form_submit(self):
        self._signup_flow()

    def test_emailed_code_page(self):
        """After logging in the site asks for the 6-digit code it emailed (one box per digit): the code comes
        from the NEWEST mail of the run - not an older application's code - and Verify is pressed."""
        import datetime as dt
        from autobid2.mail import USED, Mail

        class Box:
            since = None

            def recent(self, top=15):
                now = dt.datetime.now(dt.timezone.utc)
                return [Mail("Other", "no-reply@acme-example.com", "Acme Careers", "Your verification code", now,
                             "", "Hello Kevin,\nYour verification code is:\n482913\nIt expires in 10 minutes."),
                        Mail("Inbox", "no-reply@other-example.com", "Other Co", "Your verification code",
                             now - dt.timedelta(minutes=40), "", "Your verification code is:\n111111")]
        USED.discard("482913")
        st, result = self._signup_flow(mode="code", mailbox=Box())
        self.assertEqual(st["flow"], ["apply", "signup", "login", "code"])
        self.assertEqual(st["typedCodes"], ["482913"])

    def _signup_flow(self, mode="", mailbox=None):
        import tempfile
        from pathlib import Path
        b = Bridge(port=0)
        self.assertTrue(b.start())
        port = b.port
        done = f"/tmp/gs_done_{port}"
        gui = __import__("sys").modules["pyautogui"]
        saved = (getattr(gui, "click", None), W.visible_rect, R.uia.document_rect)
        gui.click = lambda x, y, *a, **k: open(f"/tmp/gs_click_{port}", "w").write(f"{x} {y}")
        W.visible_rect = lambda h: (0, 0, 1200, 900)
        R.uia.document_rect = lambda h: None
        self.addCleanup(lambda: (setattr(gui, "click", saved[0]), setattr(W, "visible_rect", saved[1]),
                                 setattr(R.uia, "document_rect", saved[2])))
        proc = subprocess.Popen(["node", "run_generic_site.js", str(port), "240", mode], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            with tempfile.TemporaryDirectory() as d:
                pdf = Path(d) / "Kevin_Willet_Resume.pdf"
                pdf.write_bytes(b"%PDF-1.4 test")
                events = []
                prof = parse_profile("Name: Kevin Willet\nEmail: kevin@example.com\nPhone: +1 (417) 281-4480\n"
                                     "Country: United States\nAuthorized to work in the US: Yes\n\n"
                                     "I am a US citizen who is currently living in the US.\n")
                s = Settings(action_delay=0, poll_interval=0.01, form_use_chatgpt=False, next_page_timeout=15,
                             site_email="kevin_willet3220@outlook.com", site_password="123qwe!@#QWE")
                R.Runner(s, W.WindowInfo(1, "Software Engineer - Acme Careers - Google Chrome"), None, {},
                         lambda k, **dd: events.append((k, dd)), threading.Event(), start_at="jd_back",
                         profile=prof, bridge=b, upload_file=str(pdf), mailbox=mailbox).run()
            result = [dd for k, dd in events if k == "done"][0]["result"]
            open(done, "w").close()
            out, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err[-2000:])
            st = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(result["status"], "success", result["error"])
            if mode:
                return st, result
            self.assertEqual(st["flow"], ["apply", "signup", "login"])
            acc = st["accounts"]["kevin_willet3220@outlook.com"]
            self.assertEqual((acc["pw"], acc["first"], acc["last"]), ("123qwe!@#QWE", "Kevin", "Willet"))
            self.assertTrue(st["submitted"] and result["submitted"])
            self.assertEqual({k: st["app"][k] for k in ("name", "source", "usp", "resume")},
                             {"name": "Kevin Willet", "source": "Other", "usp": "Yes", "resume": "Kevin_Willet_Resume.pdf"})
            self.assertNotRegex(st["app"]["why"], r"(?i)not provided|n/a|verify")
        finally:
            proc.kill()
            b.stop()
            if os.path.exists(done):
                os.remove(done)
