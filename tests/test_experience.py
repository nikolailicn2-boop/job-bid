import json
import unittest

from autobid2.experience import from_profile_text, from_resume_json, parse_month_year, split_range, summary


class ExperienceTests(unittest.TestCase):
    def test_month_year(self):
        self.assertEqual(parse_month_year("Sep 2024"), ("09/2024", False))
        self.assertEqual(parse_month_year("2022-01"), ("01/2022", False))
        self.assertEqual(parse_month_year("3/2020"), ("03/2020", False))
        self.assertEqual(parse_month_year("Present")[1], True)

    def test_range(self):
        self.assertEqual(split_range("01/2022 – 08/2024"), ("01/2022", "08/2024", False))
        start, _, current = split_range("Sep 2024 - Present")
        self.assertEqual((start, current), ("09/2024", True))

    def test_resume_json(self):
        text = json.dumps({"name": "Jane", "experience": [
            {"title": "Senior Software Engineer", "company": "Mercor", "location": "Remote",
             "start_date": "Sep 2024", "end_date": "Present", "bullets": ["Built agent systems.", "Led a migration."]},
            {"position": "Software Engineer", "employer": "Hint Health", "dates": "01/2022 - 08/2024",
             "description": "Developed services."}]})
        jobs = from_resume_json(text)
        self.assertEqual([(j["title"], j["company"], j["start"], j["end"], j["current"]) for j in jobs],
                         [("Senior Software Engineer", "Mercor", "09/2024", "", True),
                          ("Software Engineer", "Hint Health", "01/2022", "08/2024", False)])
        self.assertIn("Built agent systems.", jobs[0]["description"])
        self.assertIn("Mercor", summary(jobs))

    def test_bad_json(self):
        self.assertEqual(from_resume_json("not json"), [])

    def test_profile_text(self):
        jobs = from_profile_text(open("profile.example.txt").read())
        self.assertEqual([(j["title"], j["company"], j["location"], j["start"], j["end"], j["current"]) for j in jobs],
                         [("Senior Software Engineer", "Mercor", "Remote", "09/2024", "", True),
                          ("Software Engineer", "Hint Health", "San Francisco, CA", "01/2022", "08/2024", False)])
        self.assertEqual(jobs[1]["description"], "Developed healthcare platform services.")


if __name__ == "__main__":
    unittest.main()
