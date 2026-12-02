import unittest

from autobid2.jd_extract import clean, extract_job_description

FILLER = "".join(f"Line {i} about the role, the team and the experience needed.\n" for i in range(12))


class JdTests(unittest.TestCase):
    def test_cuts_similar_jobs_keeps_title(self):
        page = "Agentic Engineer\nLivefront\nAbout the job\nResponsibilities\n" + FILLER + "Similar jobs\nX\n© 2026"
        jd = extract_job_description(page)
        self.assertTrue(jd.text.startswith("Agentic Engineer"))
        self.assertNotIn("Similar jobs", jd.text)
        self.assertEqual(jd.cut_at, "Similar jobs")

    def test_no_cut_in_first_third(self):
        page = "Title\nSimilar jobs\n" + FILLER
        self.assertIn("Similar jobs", extract_job_description(page).text)

    def test_trim_off(self):
        page = "Title\n" + FILLER + "Similar jobs\nX"
        self.assertIn("Similar jobs", extract_job_description(page, trim=False).text)

    def test_clean(self):
        self.assertEqual(clean("a​  b\r\n\r\n\r\n\r\nc\nc\n"), "a b\n\nc")

    def test_not_a_jd(self):
        self.assertFalse(extract_job_description("Hello world").looks_like_jd)


if __name__ == "__main__":
    unittest.main()
