import unittest

from autobid2.form_logic import (Answer, Field, answer_by_rules, best_option, chatgpt_prompt,
                                 parse_chatgpt_answers)
from autobid2.profile import parse_profile

PROFILE = parse_profile("""## CANDIDATE PROFILE
Name: Kevin Patrick Willet
Email: kevin@example.com
Phone: +1 555 010 0100
Location: Austin, TX, United States
LinkedIn: linkedin.com/in/kevinwillet
Authorized to work in the US: Yes
Require sponsorship: No
Years of experience: 8
Willing to relocate: No
Experience: Built agent workflows at Globex for 3 years.
""")


class ProfileTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual((PROFILE.first_name, PROFILE.last_name), ("Kevin", "Willet"))

    def test_get_contains(self):
        self.assertEqual(PROFILE.get("authorized to work"), "Yes")


class OptionTests(unittest.TestCase):
    def test_yes_no(self):
        self.assertEqual(best_option(["Yes", "No"], "yes"), "Yes")
        self.assertEqual(best_option(["Yes, I am authorized", "No, I am not"], "No"), "No, I am not")
        self.assertEqual(best_option(["Yes", "No"], True), "Yes")

    def test_decline(self):
        self.assertEqual(best_option(["Male", "Female", "Decline To Self Identify"], "prefer not to say"),
                         "Decline To Self Identify")

    def test_ranges(self):
        self.assertEqual(best_option(["0-2 years", "3-5 years", "6-10 years", "10+ years"], "8"), "6-10 years")
        self.assertEqual(best_option(["Less than 1", "1-3", "4+"], "12"), "4+")

    def test_contains_and_overlap(self):
        self.assertEqual(best_option(["United States", "Canada"], "United States of America"), "United States")
        self.assertIsNone(best_option(["Red", "Blue"], "Green"))


class RuleTests(unittest.TestCase):
    def ans(self, label, kind="text", options=None, required=False):
        return answer_by_rules(Field(1, kind, label, options or [], required), PROFILE)

    def test_text_fields(self):
        self.assertEqual(self.ans("First Name *").value, "Kevin")
        self.assertEqual(self.ans("Last Name").value, "Willet")
        self.assertEqual(self.ans("Email").value, "kevin@example.com")
        self.assertEqual(self.ans("Phone").value, "+1 555 010 0100")
        self.assertEqual(self.ans("LinkedIn Profile").value, "linkedin.com/in/kevinwillet")
        self.assertEqual(self.ans("City").value, "Austin")

    def test_choices(self):
        a = self.ans("Are you legally authorized to work in the United States?", "radio", ["Yes", "No"])
        self.assertEqual((a.value, a.source), ("Yes", "profile"))
        a = self.ans("Will you now or in the future require sponsorship?", "select", ["Yes", "No"])
        self.assertEqual(a.value, "No")

    def test_eeo_declines(self):
        a = self.ans("Gender", "select", ["Male", "Female", "Decline To Self Identify"])
        self.assertEqual((a.value, a.source), ("Decline To Self Identify", "decline"))

    def test_consent(self):
        a = self.ans("I acknowledge the privacy policy", "checkbox", required=True)
        self.assertEqual((a.value, a.source), (True, "consent"))

    def test_unknown_goes_to_chatgpt(self):
        self.assertIsNone(self.ans("Why do you want to work at Livefront?", "textarea"))
        self.assertEqual(self.ans("How did you hear about us?", "select", ["LinkedIn", "Referral"]).value, "LinkedIn")


class ChatGptTests(unittest.TestCase):
    FIELDS = [Field(4, "textarea", "Why Livefront?"), Field(5, "select", "Years with Python", ["0-2", "3-5", "6+"]),
              Field(6, "checkbox_group", "Languages", ["Python", "Go", "Rust"]), Field(7, "checkbox", "Remote OK?")]

    def test_prompt_has_everything(self):
        p = chatgpt_prompt(PROFILE, self.FIELDS, "Agentic Engineer at Livefront")
        self.assertIn("Kevin Patrick Willet", p)
        self.assertIn('"options": [', p)
        self.assertIn("Agentic Engineer at Livefront", p)

    def test_parse_snaps_options(self):
        got = parse_chatgpt_answers({"answers": {"4": "Because ...", "5": "6+ years", "6": ["python", "Go"],
                                                 "7": "yes", "99": "x"}}, self.FIELDS)
        self.assertEqual(got[4].value, "Because ...")
        self.assertEqual(got[5].value, "6+")
        self.assertEqual(got[6].value, ["Python", "Go"])
        self.assertIs(got[7].value, True)
        self.assertNotIn(99, got)


if __name__ == "__main__":
    unittest.main()


class AtsRuleTests(unittest.TestCase):
    P = None

    def setUp(self):
        from autobid2.profile import parse_profile
        self.p = parse_profile("Name: Jane Doe\nPhone: +1 555 0100\nCountry: United States\nState: Texas\n"
                               "Authorized to work in the US: Yes\nHow did you hear: LinkedIn\n"
                               "Years of Python experience: 7\n")

    def ans(self, label, kind="text", options=(), refs=None, required=True):
        from autobid2.form_logic import Field, answer_by_rules
        a = answer_by_rules(Field(1, kind, label, list(options), required, "", refs), self.p)
        return a.value if a else None

    def test_country_inside_a_yes_no_question(self):
        q = "Are you legally authorized to work in the country in which this job is located?"
        self.assertEqual(self.ans(q, "select", ["Yes", "No"]), "Yes")

    def test_workday_phone_fields(self):
        self.assertEqual(self.ans("Phone Device Type", "select", ["Home", "Mobile", "Work"]), "Mobile")
        self.assertEqual(self.ans("Phone Number"), "+1 555 0100")
        self.assertEqual(self.ans("Country Phone Code", "select", ["United States of America (+1)", "Canada (+1)"]),
                         "United States of America (+1)")
        self.assertIsNone(self.ans("Phone Extension", required=False))

    def test_previously_worked_defaults_to_no(self):
        self.assertEqual(self.ans("Have you previously worked for Acme?", "radio", ["Yes", "No"]), "No")

    def test_prompt_lists_take_the_profile_value(self):
        refs = {"mode": "ext", "fid": "0", "custom": "prompt", "search": False}
        self.assertEqual(self.ans("How Did You Hear About Us?", "select", ["Job Board", "Social Media"], refs),
                         "LinkedIn || Other")                          # LinkedIn in the folders, else Other

    def test_facts_matched_by_question_words(self):
        self.assertEqual(self.ans("How many years of Python experience do you have?", "radio", ["0-2", "3-5", "6+"]), "6+")

    def test_state_only_for_state_fields(self):
        self.assertEqual(self.ans("State", "select", ["Arizona", "Texas"]), "Texas")
        self.assertIsNone(self.ans("Please state your motivation", required=False))

    def test_device_type_mobile_else_work(self):
        self.assertEqual(self.ans("Phone Device Type", "select", ["Home", "Landline", "Mobile Phone", "Work"]), "Mobile Phone")
        self.assertEqual(self.ans("Phone Device Type", "select", ["Home", "Work"]), "Work")

    def test_national_number(self):
        from autobid2.form_logic import national_number
        self.assertEqual(national_number("+1 417 281 4480"), "417 281 4480")
        self.assertEqual(national_number("+1 (417) 281-4480"), "(417) 281-4480")
        self.assertEqual(national_number("417 281 4480"), "417 281 4480")

    def test_how_did_you_hear_defaults_to_linkedin(self):
        from autobid2.profile import parse_profile
        from autobid2.form_logic import Field, answer_by_rules
        a = answer_by_rules(Field(1, "select", "How Did You Hear About Us?", [], True, "",
                                  {"custom": "prompt"}), parse_profile("Name: Jane Doe"))
        self.assertEqual(a.value, "LinkedIn || Other")



class ProfileOnlyTests(unittest.TestCase):
    def setUp(self):
        from autobid2.profile import parse_profile
        self.p = parse_profile("Name: Kevin Willet\nEmail address: k@x.com\nPhone: +1 417 281 4480\n"
                               "Address: 1234 Elm Street, Apt 5, Springfield, MO 65804, USA\n")

    def ans(self, label, kind="text", options=()):
        from autobid2.form_logic import Field, answer_by_rules
        a = answer_by_rules(Field(1, kind, label, list(options), True, "", None), self.p)
        return a.value if a else None

    def test_address_split_from_one_line(self):
        self.assertEqual(self.ans("Address Line 1"), "1234 Elm Street")
        self.assertEqual(self.ans("Address Line 2"), "Apt 5")
        self.assertEqual(self.ans("City"), "Springfield")
        self.assertEqual(self.ans("Postal Code"), "65804")
        self.assertEqual(self.ans("State", "select", ["Minnesota", "Mississippi", "Missouri"]), "Missouri")
        self.assertNotEqual(self.ans("Address Line 1"), "k@x.com")          # never the email address

    def test_country_is_united_states_of_america(self):
        opts = ["United Kingdom", "United States Minor Outlying Islands", "United States of America"]
        self.assertEqual(self.ans("Country", "select", opts), None)          # no country in this profile
        from autobid2.form_logic import best_option
        self.assertEqual(best_option(opts, "United States"), "United States of America")
        self.assertEqual(best_option(opts, "USA"), "United States of America")

    def test_today_for_date(self):
        import time
        self.assertEqual(self.ans("Date"), time.strftime("%m/%d/%Y"))

    def test_chatgpt_only_for_unknown_questions(self):
        from autobid2.form_logic import Field, needs_chatgpt
        q = lambda label, kind="text", req=False: needs_chatgpt(Field(1, kind, label, [], req, "", None))  # noqa: E731
        self.assertTrue(q("Why are you interested in this role?", "textarea"))
        self.assertTrue(q("What excites you about Acme?"))
        self.assertFalse(q("Address Line 1", req=True))                    # profile question: never ChatGPT
        self.assertFalse(q("Phone Number", req=True))
        self.assertFalse(q("Middle Name"))                                  # optional + unknown: left alone
        self.assertFalse(q("Gender", "select", req=True))
        self.assertTrue(q("Do you have a non-compete agreement?", "radio", req=True))

    def test_source_question_variants(self):
        from autobid2.profile import parse_profile
        from autobid2.form_logic import Field, answer_by_rules
        p = parse_profile("Name: K W")
        a = lambda label, opts: answer_by_rules(Field(1, "select", label, opts, True, "", None), p).value  # noqa: E731
        self.assertEqual(a("How do you find this job?", ["Company website", "Indeed", "Other"]), "Other")
        self.assertEqual(a("How did you hear about us?", ["LinkedIn Job Posting", "Other"]), "LinkedIn Job Posting")
        self.assertEqual(a("Where did you first see this job posting?", ["Glassdoor", "Other (please specify)"]),
                         "Other (please specify)")
        self.assertEqual(a("Job source", ["Linkedin", "Referral"]), "Linkedin")



class YesNoAndTimezoneTests(unittest.TestCase):
    def setUp(self):
        import os
        import time
        from autobid2.profile import parse_profile
        self._tz = os.environ.get("TZ")
        os.environ["TZ"] = "America/Los_Angeles"
        time.tzset()
        self.p = parse_profile("Name: Kevin Willet\nAddress: 1 Elm St, Springfield, MO 65804")

    def tearDown(self):
        import os
        import time
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()

    def ans(self, label, kind="select", options=(), required=True):
        from autobid2.form_logic import Field, answer_by_rules
        a = answer_by_rules(Field(1, kind, label, list(options), required, "", None), self.p)
        return a.value if a else None

    def test_unknown_yes_no_questions_get_yes(self):
        self.assertEqual(self.ans("Are you willing to work onsite?", "radio", ["Yes", "No"]), "Yes")
        self.assertEqual(self.ans("Are you comfortable with on-call shifts?", "text"), "Yes")
        self.assertEqual(self.ans("Can you commute to our office? (Yes/No)", "text"), "Yes")
        self.assertTrue(self.ans("I am willing to travel up to 25%", "checkbox"))

    def test_yes_would_hurt_so_no(self):
        self.assertEqual(self.ans("Do you have a non-compete agreement?", "radio", ["Yes", "No"]), "No")
        self.assertEqual(self.ans("Have you ever been convicted of a felony?", "select", ["Yes", "No"]), "No")
        self.assertFalse(self.ans("Do you have a relative working at Acme?", "checkbox"))

    def test_open_questions_are_not_yes(self):
        self.assertIsNone(self.ans("Why do you want this job?", "textarea"))

    def test_time_zone_from_this_computer(self):
        opts = ["(GMT-05:00) Eastern Time (US & Canada)", "(GMT-06:00) Central Time (US & Canada)",
                "(GMT-08:00) Tijuana", "(GMT-08:00) Pacific Time (US & Canada)"]
        self.assertEqual(self.ans("Time Zone", "select", opts), "(GMT-08:00) Pacific Time (US & Canada)")
        self.assertEqual(self.ans("Timezone", "select", ["America/Chicago", "America/Los_Angeles"]), "America/Los_Angeles")

    def test_time_zone_neutral_when_missing(self):
        self.assertEqual(self.ans("Timezone", "select", ["Europe/London", "Asia/Tokyo", "UTC"]), "UTC")
        self.assertEqual(self.ans("Time zone", "select", ["Europe/London", "Prefer not to say"]), "Prefer not to say")


class SourceQuestionTests(unittest.TestCase):
    def a(self, label, kind, opts=()):
        from autobid2.profile import parse_profile
        from autobid2.form_logic import Field, answer_by_rules
        r = answer_by_rules(Field(1, kind, label, list(opts), True, "", None), parse_profile("Name: K W"))
        return r.value if r else None

    def test_linkedin_first_then_other(self):
        q = "How did you hear about this opportunity?"
        self.assertEqual(self.a(q, "select", ["Indeed", "LinkedIn", "Referral"]), "LinkedIn")
        self.assertEqual(self.a(q, "radio", ["Company website", "Referral", "Other"]), "Other")
        self.assertEqual(self.a(q, "checkbox_group", ["Glassdoor", "LinkedIn", "Friend"]), ["LinkedIn"])
        self.assertEqual(self.a(q, "text"), "LinkedIn")
        self.assertEqual(self.a(q, "select"), "LinkedIn || Other")          # search list: tried in this order

    def test_other_wordings(self):
        for q in ("How did you come to know about this role?", "Where have you heard about us?", "What brought you to us?",
                  "Recruitment source", "How did you learn of this position?", "Source of hire"):
            self.assertEqual(self.a(q, "radio", ["LinkedIn", "Twitter"]), "LinkedIn", q)

    def test_neither_linkedin_nor_other(self):
        self.assertEqual(self.a("How did you find this job?", "select", ["Employee referral", "Online job board", "Career fair"]),
                         "Online job board")



class CitizenAndHumanTests(unittest.TestCase):
    def setUp(self):
        from autobid2.profile import parse_profile
        self.p = parse_profile("Name: Kevin Willet\nPhone: +1 (417) 281-4480\nCountry: United States\n"
                               "Authorized to work in the US: Yes\n\nI am a US citizen who is currently living in the US.\n")

    def a(self, label, kind="radio", opts=("Yes", "No")):
        from autobid2.form_logic import Field, answer_by_rules
        r = answer_by_rules(Field(1, kind, label, list(opts), True, "", None), self.p)
        return r.value if r else None

    def test_us_person_and_citizenship(self):
        for q in ("Are you a US person?", "Are you a U.S. person as defined by export control regulations (ITAR/EAR)?",
                  "Are you a U.S. citizen?", "Are you a U.S. citizen or lawful permanent resident?",
                  "Do you currently live in the United States?"):
            self.assertEqual(self.a(q), "Yes", q)
        self.assertEqual(self.a("Citizenship status", "select", ["U.S. Citizen", "Permanent Resident", "Visa Holder"]),
                         "U.S. Citizen")

    def test_not_a_citizen_is_not_guessed(self):
        from autobid2.profile import parse_profile
        self.assertFalse(parse_profile("Name: A\nAuthorized to work in the US: Yes").us_citizen())

    def test_workday_phone_without_country_code(self):
        from autobid2.form_logic import national_number
        self.assertEqual(national_number("+1 (417) 281-4480"), "(417) 281-4480")

    def test_robotic_answers_are_caught(self):
        from autobid2.form_logic import robotic
        for t in ("The detail was not provided in the profile.", "I can't verify my exact number of years.", "N/A",
                  "Based on my resume, yes.", "I'm excited to join [Company]."):
            self.assertTrue(robotic(t), t)
        for t in ("I have 5 years of Kubernetes experience.", "Yes", "I love building reliable systems."):
            self.assertFalse(robotic(t), t)

    def test_prompt_asks_for_human_answers(self):
        from autobid2.form_logic import Field, chatgpt_prompt
        pr = chatgpt_prompt(self.p, [Field(1, "textarea", "Why do you want to work here?", [], True, "", None)])
        self.assertIn("first person", pr)
        self.assertIn("NEVER mention the profile", pr)


class HispanicTests(unittest.TestCase):
    """"Are you Hispanic/Latino?" and lists that offer it: always Yes / Hispanic or Latino (never Decline)."""

    def test_answers(self):
        p = parse_profile("Name: Jane\nGender: Female\n")
        cases = [
            (Field(1, "radio", "Are you Hispanic/Latino?", ["Yes", "No", "Decline To Self Identify"]), "Yes"),
            (Field(2, "select", "Ethnicity", ["Hispanic or Latino", "Not Hispanic or Latino", "I do not wish to answer"]),
             "Hispanic or Latino"),
            (Field(3, "select", "Please identify your race",
                   ["White", "Hispanic or Latino (United States of America)", "Asian", "Decline"]),
             "Hispanic or Latino (United States of America)"),
            (Field(4, "checkbox_group", "Race/Ethnicity", ["Asian", "Hispanic or Latino", "White"]), ["Hispanic or Latino"]),
            (Field(5, "text", "Are you Hispanic or Latino?"), "Yes"),
            (Field(6, "radio", "Do you identify as Latinx?", ["Yes", "No"]), "Yes"),
        ]
        for f, want in cases:
            self.assertEqual(answer_by_rules(f, p).value, want, f.label)

    def test_other_eeo_unchanged(self):
        p = parse_profile("Name: Jane\n")
        a = answer_by_rules(Field(1, "select", "Race", ["White", "Asian", "Decline to self identify"]), p)
        self.assertEqual(a.value, "Decline to self identify")


class AcknowledgementTests(unittest.TestCase):
    """Acknowledgement / Confirm fields: always ticked / Yes / I agree - required or not."""

    def test_answers(self):
        p = parse_profile("Name: Jane\nRequire sponsorship: No\nAuthorized to work in the US: Yes\nEmail: j@x.com\n")
        cases = [
            (Field(1, "checkbox", "I confirm that I am authorized to work in US"), True),
            (Field(2, "checkbox", "I confirm that I will not require visa sponsorship now or in the future"), True),
            (Field(3, "checkbox", "Acknowledgement"), True),
            (Field(4, "radio", "I acknowledge that the information provided is accurate", ["Yes", "No"]), "Yes"),
            (Field(5, "select", "Please confirm you have read the privacy notice", ["I do not acknowledge", "I acknowledge"]),
             "I acknowledge"),
            (Field(6, "checkbox_group", "Acknowledgement", ["I have read and agree to the terms"]),
             ["I have read and agree to the terms"]),
            (Field(7, "text", "Please confirm you are able to work Pacific hours"), "Yes"),
            (Field(8, "checkbox", "By checking this box, I agree to the Terms and Conditions"), True),
            (Field(9, "select", "Certification", ["Decline", "I certify"]), "I certify"),
        ]
        for f, want in cases:
            self.assertEqual(answer_by_rules(f, p).value, want, f.label)

    def test_data_fields_are_not_yes(self):
        p = parse_profile("Name: Jane\nEmail: j@x.com\n")
        self.assertEqual(answer_by_rules(Field(1, "text", "Confirm Email"), p).value, "j@x.com")
        a = answer_by_rules(Field(2, "text", "Please confirm your expected start date"), p)
        self.assertTrue(a is None or a.value != "Yes")
