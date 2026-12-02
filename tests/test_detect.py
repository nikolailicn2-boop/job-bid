"""Detection tests built from a real ChatGPT composer screenshot (tests/composer_dark.png)."""
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from autobid2.detect import detect_chatgpt, detect_near

ROOT = Path(__file__).resolve().parent.parent
TPL = {"ready": Image.open(ROOT / "templates/send_ready.png"), "idle": Image.open(ROOT / "templates/send_idle.png")}
COMPOSER = Image.open(ROOT / "tests/composer_dark.png")
OX, OY = 420, 760                       # where the composer screenshot is placed
BOX = (OX + 16, OY + 12, 768, 87)       # its real chat box (measured)
BTN_CENTER = (OX + 757, OY + 72)


def fake_window(size=(1400, 900)):
    win = Image.new("RGB", size, (14, 14, 14))
    d = ImageDraw.Draw(win)
    d.rectangle((0, 0, 259, size[1]), fill=(23, 23, 23))                 # sidebar
    for i in range(12):                                                  # conversation text
        d.rectangle((400, 100 + i * 40, 1100, 112 + i * 40), fill=(200, 200, 200))
    win.paste(COMPOSER, (OX, OY))
    return win


def center(r):
    return r[0] + r[2] / 2, r[1] + r[3] / 2


class DetectTests(unittest.TestCase):
    def assertNear(self, a, b, tol):
        for x, y in zip(a, b):
            self.assertLessEqual(abs(x - y), tol, f"{a} vs {b}")

    def test_dark_idle(self):
        det = detect_chatgpt(fake_window(), TPL)
        self.assertEqual(det.chat_box, BOX)
        self.assertNear(center(det.send_button), BTN_CENTER, 4)
        self.assertEqual(det.button_state, "idle")

    def test_dark_ready_arrow(self):
        win = fake_window()
        r = TPL["ready"]
        win.paste(r, (BTN_CENTER[0] - r.width // 2, BTN_CENTER[1] - r.height // 2))
        det = detect_chatgpt(win, TPL)
        self.assertEqual(det.button_state, "ready")
        self.assertEqual(det.chat_box, BOX)

    def test_without_pictures_uses_shapes(self):
        det = detect_chatgpt(fake_window(), {})
        self.assertEqual(det.chat_box, BOX)
        self.assertNear(center(det.send_button), BTN_CENTER, 4)

    def test_scaled_display(self):                        # 125 % scaling: everything 1.25x bigger
        win = fake_window().resize((1750, 1125))
        det = detect_chatgpt(win, TPL)
        self.assertTrue(det.ok, det.notes)
        self.assertNear(center(det.send_button), (BTN_CENTER[0] * 1.25, BTN_CENTER[1] * 1.25), 6)

    def test_light_theme(self):
        win = Image.new("RGB", (1400, 900), "white")
        d = ImageDraw.Draw(win)
        d.rounded_rectangle((400, 760, 1220, 860), radius=28, fill="white", outline=(220, 220, 220))
        d.text((430, 780), "Ask anything", fill=(140, 140, 140))
        d.ellipse((1160, 800, 1196, 836), fill=(10, 10, 10))
        det = detect_chatgpt(win, TPL)
        self.assertEqual(det.chat_box, (400, 760, 821, 101))
        self.assertNear(center(det.send_button), (1178, 818), 3)

    def test_nothing_there(self):
        det = detect_chatgpt(Image.new("RGB", (1200, 800), (14, 14, 14)), TPL)
        self.assertFalse(det.ok)

    def test_manual_picks(self):
        win = fake_window()
        self.assertEqual(detect_near(win, (700, OY + 50), "chat_box"), BOX)
        self.assertNear(center(detect_near(win, BTN_CENTER, "send_button")), BTN_CENTER, 3)


if __name__ == "__main__":
    unittest.main()
