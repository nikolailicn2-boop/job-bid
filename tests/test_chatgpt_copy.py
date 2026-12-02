import unittest
from pathlib import Path

from PIL import Image, ImageOps

from autobid2.detect import find_scroll_down
from autobid2.json_extract import complete_json

TPL = Path(__file__).resolve().parent.parent / "templates" / "scroll_down.png"


class ScrollDownButtonTests(unittest.TestCase):
    def test_dark_and_light_theme(self):
        tpl = Image.open(TPL)
        box = (300, 760, 600, 100)                       # the chat box
        for bg, pic in (((33, 33, 33), tpl), ((255, 255, 255), ImageOps.invert(tpl.convert("RGB")))):
            page = Image.new("RGB", (1200, 900), bg)
            page.paste(pic.resize((58, 54)), (571, 690))   # just above the chat box, centred
            self.assertEqual(find_scroll_down(page, tpl, box), (571, 690, 58, 54))

    def test_not_there(self):
        self.assertIsNone(find_scroll_down(Image.new("RGB", (1200, 900), (33, 33, 33)), Image.open(TPL),
                                           (300, 760, 600, 100)))


class SelectedTextTests(unittest.TestCase):
    FULL = ('Sure - here it is:\n{"name": "Kevin", "experience": [{"title": "SWE", "company": "Mercor"}], '
            '"skills": ["Go"]}\nGood luck!')

    def test_whole_json(self):
        self.assertEqual(complete_json(self.FULL).obj["name"], "Kevin")
        hit = complete_json('My prompt with an example {"name": "x", "a": [1]}\n' + self.FULL)
        self.assertEqual(hit.obj["name"], "Kevin")      # the answer, not the prompt's example

    def test_newest_of_several_answers(self):
        older = '{"name": "Older answer", "experience": [{"title": "A", "company": "B"}], "skills": ["x", "y", "z"]}'
        hit = complete_json("first chat:\n" + older + "\nnext job prompt...\n" + self.FULL)
        self.assertEqual(hit.obj["name"], "Kevin")      # the last one, even though the older one is longer

    def test_selection_that_starts_inside_the_json(self):
        self.assertIsNone(complete_json(self.FULL[self.FULL.index("[{") + 1:]))
        self.assertIsNone(complete_json("nothing here"))


if __name__ == "__main__":
    unittest.main()
