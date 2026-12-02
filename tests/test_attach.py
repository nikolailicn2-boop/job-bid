import unittest

from autobid2.attach_logic import find_attach_button, shows_attached

B, T, L, G = "ButtonControl", "TextControl", "HyperlinkControl", "GroupControl"


def pick(nodes):
    c = find_attach_button(nodes)
    return None if c is None else nodes[c.index][1]


class AttachTests(unittest.TestCase):
    def test_greenhouse_resume_not_cover(self):
        nodes = [(T, "First Name"), (T, "Resume/CV *"), (B, "Attach"), (B, "Dropbox"), (B, "Google Drive"),
                 (B, "Enter manually"), (T, "Accepted file types: pdf, doc"), (T, "Cover Letter"), (B, "Attach")]
        c = find_attach_button(nodes)
        self.assertEqual(c.index, 2)                       # the FIRST Attach (resume), not the cover-letter one

    def test_greenhouse_cover_letter_first(self):
        nodes = [(T, "Cover Letter"), (B, "Attach"), (T, "Resume/CV"), (B, "Attach")]
        self.assertEqual(find_attach_button(nodes).index, 3)

    def test_lever(self):
        self.assertEqual(pick([(T, "Submit your application"), (G, "ATTACH RESUME/CV"), (T, "Full name")]),
                         "ATTACH RESUME/CV")

    def test_linkedin_easy_apply(self):
        self.assertEqual(pick([(T, "Resume"), (T, "Be sure to include an updated resume"),
                               (B, "Upload resume"), (T, "DOC, DOCX, PDF (2 MB)")]), "Upload resume")

    def test_workday(self):
        self.assertEqual(pick([(T, "My Experience"), (T, "Resume/CV"), (T, "Drop file here"), (B, "Select files")]),
                         "Select files")

    def test_plain_file_input(self):
        self.assertEqual(pick([(T, "Résumé"), (B, "Choose File"), (T, "No file chosen")]), "Choose File")

    def test_only_cover_letter_upload(self):
        self.assertIsNone(pick([(T, "Cover letter"), (B, "Attach"), (B, "Upload cover letter")]))

    def test_nothing(self):
        self.assertIsNone(pick([(B, "Apply"), (L, "Save job"), (B, "Upload")]))

    def test_prefers_explicit(self):
        self.assertEqual(pick([(T, "Resume"), (B, "Attach"), (B, "Upload your resume")]), "Upload your resume")

    def test_standalone_attach(self):
        self.assertEqual(pick([(T, "Documents"), (B, "Attach")]), "Attach")
        self.assertIsNone(pick([(B, "Attach"), (B, "Attach")]))
        self.assertIsNone(pick([(T, "Cover Letter"), (B, "Attach")]))

    def test_attached(self):
        self.assertTrue(shows_attached(["Resume/CV", "Jane_Doe_Resume.pdf", "Remove"], "Jane_Doe_Resume.pdf"))
        self.assertTrue(shows_attached(["Jane_Doe_Resum…pdf"], "Jane_Doe_Resume.pdf"))
        self.assertFalse(shows_attached(["Resume/CV", "Attach"], "Jane_Doe_Resume.pdf"))


if __name__ == "__main__":
    unittest.main()


# ------------------------------------------------------------------ on-screen (OCR lines)
from autobid2.attach_logic import find_attach_on_screen  # noqa: E402
from autobid2.ocr import Line, Word  # noqa: E402


def L(y, *words, x=100):
    out, cx = [], x
    for t in words:
        out.append(Word(t, (cx, y, cx + 10 * len(t), y + 16)))
        cx += 10 * len(t) + 8
    return Line(out)


class ScreenTests(unittest.TestCase):
    def test_greenhouse_row(self):
        lines = [L(100, "First", "Name"), L(300, "Resume/CV", "*"),
                 L(330, "Attach", "Dropbox", "Google", "Drive", "Enter", "manually"),
                 L(420, "Cover", "Letter"), L(450, "Attach", "Dropbox")]
        hit = find_attach_on_screen(lines)
        self.assertEqual(hit.rect[1], 330)              # the resume row, not the cover-letter row
        self.assertEqual(hit.rect[0], 100)              # the word "Attach" itself

    def test_lever(self):
        hit = find_attach_on_screen([L(200, "Full", "name"), L(260, "ATTACH", "RESUME/CV")])
        self.assertEqual(hit.score, 100)

    def test_linkedin(self):
        hit = find_attach_on_screen([L(200, "Resume"), L(230, "Be", "sure", "to", "include", "an", "updated", "resume"),
                                     L(270, "Upload", "resume"), L(300, "DOC,", "DOCX,", "PDF", "(2", "MB)")])
        self.assertEqual(hit.rect[1], 270)

    def test_label_and_button_same_line(self):
        hit = find_attach_on_screen([L(200, "Resume", "Choose", "File", "No", "file", "chosen")])
        self.assertEqual(hit.reason, "“Choose File” under a Resume/CV label")

    def test_label_too_far_above(self):
        self.assertIsNone(find_attach_on_screen([L(100, "Resume", "tips"), L(600, "Upload")]))

    def test_standalone_attach_ocr(self):
        self.assertEqual(find_attach_on_screen([L(100, "Attach")]).score, 45)
        self.assertIsNone(find_attach_on_screen([L(100, "Attach"), L(200, "Attach")]))

    def test_cover_only(self):
        self.assertIsNone(find_attach_on_screen([L(100, "Cover", "Letter"), L(130, "Attach")]))

    def test_ocr_underscores(self):
        from autobid2.attach_logic import shows_attached
        self.assertTrue(shows_attached(["Jane Doe Resume.pdf  Remove"], "Jane_Doe_Resume.pdf"))


class OcrMisreadTests(unittest.TestCase):
    def test_rn_for_m(self):
        self.assertIsNotNone(find_attach_on_screen([L(100, "Upload", "Resurne")]))

    def test_icon_glyph_before_word(self):
        hit = find_attach_on_screen([L(100, "Resume"), L(130, "@Attach", "Dropbox")])
        self.assertIsNotNone(hit)

    def test_add_resume(self):
        self.assertEqual(find_attach_on_screen([L(100, "Add", "resume")]).score, 100)

    def test_label_far_but_within_section(self):
        self.assertIsNotNone(find_attach_on_screen([L(100, "Resume/CV"), L(400, "Upload", "File")]))

    def test_resumes_word_not_a_button(self):
        # "resumes" in a sentence with no action is not a button
        self.assertIsNone(find_attach_on_screen([L(100, "We", "read", "all", "resumes", "carefully")]))
