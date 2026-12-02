import tempfile
import unittest
from pathlib import Path

from autobid2.history import History, is_mistake, norm_label


class HistoryTests(unittest.TestCase):
    def test_learn_bad_then_good(self):
        with tempfile.TemporaryDirectory() as d:
            h = History(d)
            h.bad("greenhouse", "text", "Phone *", "+1 555 0100", "Enter numbers only")
            k = h.lookup("greenhouse", "text", "phone")
            self.assertEqual((k["good"], k["bad"], k["errors"]), (None, ["+1 555 0100"], ["Enter numbers only"]))
            h.good("greenhouse", "text", "Phone", "5550100")
            h2 = History(d)                                        # saved on disk
            self.assertEqual(h2.lookup("greenhouse", "text", "Phone")["good"], "5550100")
            self.assertEqual(h2.lookup("ashby", "text", "Phone")["good"], "5550100")   # any site, as a fallback
            self.assertIsNone(h2.lookup("greenhouse", "select", "Phone"))

    def test_save_run_report(self):
        with tempfile.TemporaryDirectory() as d:
            h = History(d)
            rows = [{"page": 1, "question": "Country", "type": "select", "options": ["US", "CA"], "answer": "US",
                     "status": "✔ chose", "required": True},
                    {"page": 1, "question": "Phone", "type": "text", "answer": "x", "status": "✖ not confirmed",
                     "error": "Enter numbers only", "required": True}]
            p = h.save_run({"site": "greenhouse", "job": "Engineer", "status": "success", "submitted": True, "form": rows})
            self.assertTrue(Path(p).is_file())
            html_text = Path(p).read_text(encoding="utf-8")
            self.assertIn("Enter numbers only", html_text)
            self.assertIn("1 mistakes", html_text)
            self.assertEqual(h.runs()[0]["mistakes"], 1)
            self.assertTrue(is_mistake(rows[1]) and not is_mistake(rows[0]))

    def test_norm_label(self):
        self.assertEqual(norm_label("Phone Number *"), norm_label("phone number (required)"))
