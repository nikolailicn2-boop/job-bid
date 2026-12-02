"""The Chrome extension's form engine in a real (headless) Chromium against a real React form.
Skipped when Node.js + Playwright are not available."""
import json
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path

from autobid2.bridge import Bridge

WEB = Path(__file__).resolve().parent / "web"


def _node_ok():
    if not shutil.which("node"):
        return False
    r = subprocess.run(["node", "-e", "try{require('playwright')}catch(e){require('/opt/npm-tools/node_modules/playwright')}"],
                       capture_output=True, cwd=WEB)
    return r.returncode == 0


@unittest.skipUnless(_node_ok(), "Node.js + Playwright not installed")
class ExtensionTests(unittest.TestCase):
    def test_scan_fill_attach_in_react(self):
        r = subprocess.run(["node", "run_form_test.js"], capture_output=True, text=True, cwd=WEB, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        scan = {f["question"]: f for f in out["scan"]}
        self.assertEqual(len(out["scan"]), 12)
        self.assertEqual(out["scan"][0]["question"], "First Name")                 # page order
        self.assertEqual((scan["Are you willing to work onsite in Austin?"]["kind"],
                          scan["Are you willing to work onsite in Austin?"]["options"]), ("radio", ["Yes", "No"]))
        self.assertNotIn("Submit application", [o for f in out["scan"] for o in f.get("options") or []])
        self.assertEqual(len(scan["Country"]["options"]), 30)                  # whole custom dropdown read
        self.assertEqual(scan["How did you hear about us?"]["options"], ["LinkedIn", "Referral", "Company website"])
        self.assertEqual(scan["Are you legally authorized to work in the United States?"]["kind"], "radio")
        self.assertTrue(scan["First Name"]["required"] and scan["Country"]["required"])
        self.assertFalse(scan["Phone"]["required"])
        self.assertEqual(out["state"], {"first": "Jane", "last": "Doe", "email": "jane@example.com",
                                        "phone": "+1 555 0100", "country": "United States", "hear": "li",
                                        "auth": "Yes", "langs": ["Python", "Go"], "ack": True,
                                        "why": "Because I build agents.", "resume": "Jane_Doe_Resume.pdf",
                                        "cover": "", "onsite": "Yes", "exp": "6+"})  # React really got every value
        self.assertEqual(out["attach"], {"attached": True, "shown": True})

    def test_live_protocol_with_the_bridge(self):
        b = Bridge(port=0)
        self.assertTrue(b.start())
        proc = subprocess.Popen(["node", "run_live.js", str(b.port)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        try:
            end = time.time() + 40
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            self.assertTrue(b.connected(), "the page scripts never polled the bridge")
            frames = b.send("scan", window_title="Apply - Livefront - Google Chrome", timeout=60, settle=1.5)
            self.assertEqual(len(frames), 1)
            f = {x["question"]: x["id"] for x in frames[0]["result"]["fields"]}
            tok = frames[0]["token"]
            res = b.send("fill", target=tok, timeout=60, answers={f["First Name"]: "Jane", f["Country"]: "Canada",
                                                                   f["I acknowledge the privacy policy"]: True})
            self.assertEqual(res[0]["result"]["report"][f["Country"]], 'chose "Canada"')
            res = b.send("attach", target=tok, timeout=30, b64="JVBERi0xLjQ=", name="Jane_Doe_Resume.pdf",
                         mime="application/pdf")
            self.assertTrue(res[0]["result"]["attached"])
            out, err = proc.communicate(timeout=60)
            state = json.loads(out.strip().splitlines()[-1])
            self.assertEqual((state["first"], state["country"], state["ack"], state["resume"]),
                             ("Jane", "Canada", True, "Jane_Doe_Resume.pdf"))
        finally:
            if proc.poll() is None:
                proc.kill()
            b.stop()


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(_node_ok(), "Node.js + Playwright not installed")
class OutlookWebTests(unittest.TestCase):
    def test_reads_inbox_and_junk_in_chrome(self):
        from autobid2.mail import WebOutlook, find_verification, recent_mails
        b = Bridge(port=0)
        self.assertTrue(b.start())
        proc = subprocess.Popen(["node", "run_owa.js", str(b.port)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=WEB)
        try:
            end = time.time() + 30
            while not b.connected() and time.time() < end:
                time.sleep(0.2)
            box = WebOutlook(b)
            mails = recent_mails(box)
            self.assertEqual(box.account(), "Mail - Jane Doe")
            self.assertEqual(sorted(m.folder for m in mails), ["Inbox", "Inbox", "Inbox", "Junk"])   # + "Other"
            best = find_verification(mails, since=__import__("datetime").datetime.now(
                __import__("datetime").timezone.utc) - __import__("datetime").timedelta(minutes=10))
            self.assertEqual(best[0].value, "Hk7pQ2xa")                   # read from the opened mail in Junk
            self.assertNotIn("111111", [f.value for f in best])          # 5 days old
            from autobid2.mail import verification_link                  # the "Other" tab of the Inbox is read too
            link = verification_link(mails, None, "acme.wd1.myworkdayjobs.com", exclude=set())
            self.assertEqual(link.value, "https://acme.wd1.myworkdayjobs.com/en-US/careers/activate/abc123")
        finally:
            proc.kill()
            b.stop()


class SubmitButtonTests(unittest.TestCase):
    def test_finds_the_submit_button(self):
        import json
        import os
        import subprocess
        web = os.path.join(os.path.dirname(__file__), "web")
        out = subprocess.run(["node", "run_submit_finder.js"], cwd=web, capture_output=True, text=True, timeout=120)
        got = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(got, {"footer": "Submit Application →", "arrow": "Submit application ›",
                               "inputSubmit": "Submit Application", "link": "Submit Your Application",
                               "applyBtn": "Apply", "divRole": "Send application", "notThese": None,
                               "twoSubmits": "Submit"})


class ChatGptPageTests(unittest.TestCase):
    def test_put_send_and_read_the_latest_answer(self):
        """The extension's ChatGPT script on a ChatGPT-like page: the prompt goes into the box, Send is pressed,
        and the LATEST answer is read (code block or plain text) - not the older one on the page."""
        import json
        import os
        import subprocess
        web = os.path.join(os.path.dirname(__file__), "web")
        out = subprocess.run(["node", "run_gpt_fake.js"], cwd=web, capture_output=True, text=True, timeout=120)
        got = json.loads(out.stdout.strip().splitlines()[-1])
        want = '{"name": "Jane Doe", "experience": [{"title": "SWE", "company": "Mercor"}], "skills": ["Go", "Python"]}'
        for mode in ("code", "text", "virt"):              # virt: a long chat drops old messages (count stays 1)
            r = got[mode]
            self.assertTrue(r["sent"], mode)
            self.assertEqual(r["prompt"], "PROMPT line 1\nJOB_DESCRIPTION: build agents")
            self.assertTrue(r["afterUser"], mode)
            self.assertTrue(r["lastUser"].startswith("PROMPT line 1"), mode)
            self.assertEqual((r["before"], r["answers"]), (1, 1 if mode == "virt" else 2))
            self.assertIn(want, r["text"])
            self.assertNotIn("OLD ANSWER", r["text"])
        self.assertEqual(got["code"]["code"], [want])
        self.assertTrue(got["no-role"]["freshFallback"])
        self.assertEqual(got["no-role"]["code"], [want])
        self.assertNotIn("OLD ANSWER", got["no-role"]["text"])
