"""Reading a form from the screen: the user's real Greenhouse screenshot + a radio/checkbox panel."""
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from autobid2.form_vision import read_screen
from autobid2.ocr import Line, Word

HERE = Path(__file__).resolve().parent


def L(x, y, *words):
    out, cx = [], x
    for t in words:
        out.append(Word(t, (cx, y, cx + 9 * len(t), y + 14)))
        cx += 9 * len(t) + 6
    return Line(out)


# what Windows OCR reads on tests/greenhouse_form.png (it usually drops the red "*")
GH_LINES = [L(17, 20, "Apply", "for", "this", "job"), L(17, 58, "indicates", "a", "required", "field"),
            L(17, 108, "First", "Name"), L(17, 186, "Last", "Name"), L(17, 264, "Preferred", "First", "Name"),
            L(17, 342, "Email"), L(17, 420, "Country"), L(168, 420, "Phone"), L(17, 498, "Location", "(City)"),
            L(17, 562, "Locate", "me")]


class GreenhouseScreenshotTests(unittest.TestCase):
    def test_all_seven_fields(self):
        got = [(f.kind, f.label, f.required) for f in read_screen(Image.open(HERE / "greenhouse_form.png"), GH_LINES)]
        self.assertEqual(got, [("text", "First Name", True), ("text", "Last Name", True),
                               ("text", "Preferred First Name", False), ("text", "Email", True),
                               ("select", "Country", True), ("text", "Phone", True),
                               ("text", "Location (City)", True)])


class ChoiceTests(unittest.TestCase):
    def test_radio_group_and_checkbox(self):
        im = Image.new("RGB", (600, 260), "white")
        d = ImageDraw.Draw(im)
        d.ellipse((20, 60, 38, 78), outline=(120, 120, 120), width=2)
        d.ellipse((20, 100, 38, 118), outline=(120, 120, 120), width=2)
        d.ellipse((25, 105, 33, 113), fill=(30, 30, 30))
        d.rectangle((20, 180, 38, 198), outline=(120, 120, 120), width=2)
        lines = [L(20, 20, "Are", "you", "authorized", "to", "work", "in", "the", "US?", "*"), L(50, 62, "Yes"),
                 L(50, 102, "No"), L(50, 182, "I", "acknowledge", "the", "Privacy", "Policy", "for", "applicants")]
        f1, f2 = read_screen(im, lines)
        self.assertEqual((f1.kind, f1.label, f1.options, f1.value, f1.required),
                         ("radio", "Are you authorized to work in the US?", ["Yes", "No"], "No", True))
        self.assertEqual((f2.kind, f2.value), ("checkbox", False))


if __name__ == "__main__":
    unittest.main()
