import json
import threading
import time
import unittest
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from autobid2.bridge import Bridge


class FakeFrame:
    """Plays the extension: polls the bridge like content.js + background.js do."""

    def __init__(self, port, tab_title, active=True, fields=1, token=None):
        self.port, self.tab_title, self.active, self.fields = port, tab_title, active, fields
        self.token = token or f"tok-{tab_title}"
        self.got = []
        self.stop = False

    def loop(self):
        last = None
        while not self.stop:
            q = urlencode({"token": self.token, "url": "https://x", "tab_title": self.tab_title,
                           "tab_active": "1" if self.active else "0", "frame_id": "0"})
            cmd = json.load(urlopen(f"http://127.0.0.1:{self.port}/command?{q}", timeout=2))
            if cmd.get("id") and cmd["id"] != last:
                last = cmd["id"]
                self.got.append(cmd)
                body = json.dumps({"cmd_id": cmd["id"], "token": self.token, "top": True,
                                   "result": {"fields": [{"id": "0"}] * self.fields, "echo": cmd.get("answers")}})
                urlopen(Request(f"http://127.0.0.1:{self.port}/result", body.encode(),
                                {"Content-Type": "application/json"}), timeout=2)
            time.sleep(0.05)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.b = Bridge(port=0)
        self.assertTrue(self.b.start())
        self.frames = []

    def tearDown(self):
        for f in self.frames:
            f.stop = True
        self.b.stop()

    def frame(self, *a, **kw):
        f = FakeFrame(self.b.port, *a, **kw)
        self.frames.append(f)
        threading.Thread(target=f.loop, daemon=True).start()
        return f

    def test_only_the_job_window_active_tab_gets_commands(self):
        job = self.frame("Apply - Livefront", fields=7)
        other_window = self.frame("Inbox (3) - Gmail")
        background_tab = self.frame("Apply - Livefront", active=False, token="bg")
        time.sleep(0.3)
        self.assertTrue(self.b.connected())
        res = self.b.send("scan", window_title="Apply - Livefront - Google Chrome", timeout=5, settle=0.5)
        self.assertEqual([r["token"] for r in res], [job.token])
        self.assertEqual(len(res[0]["result"]["fields"]), 7)
        self.assertEqual(other_window.got, [])
        self.assertEqual(background_tab.got, [])

    def test_targeted_command_reaches_one_frame(self):
        a = self.frame("Apply", token="A")
        b = self.frame("Apply", token="B")
        time.sleep(0.3)
        res = self.b.send("fill", target="B", timeout=5, answers={"0": "Jane"})
        self.assertEqual(res[0]["token"], "B")
        self.assertEqual(res[0]["result"]["echo"], {"0": "Jane"})
        self.assertEqual(a.got, [])

    def test_stop_withdraws_the_command(self):
        def boom():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.b.send("scan", timeout=5, check=boom)
        self.assertIsNone(self.b.cmd)

    def test_not_connected_without_polls(self):
        self.assertFalse(self.b.connected())


if __name__ == "__main__":
    unittest.main()
