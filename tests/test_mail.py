import datetime as dt
import unittest

from autobid2.mail import Mail, find_verification, html_to_text, parse_graph_message

NOW = dt.datetime(2026, 11, 25, 15, 0, tzinfo=dt.timezone.utc)


def mail(subject, body, minutes_ago=1, folder="Inbox", sender="no-reply@us.greenhouse-mail.io"):
    return Mail(folder, "Greenhouse", sender, subject, NOW - dt.timedelta(minutes=minutes_ago), body[:80], body)


GREENHOUSE = mail("Security code for your application to Livefront",
                  "Hi Kevin,\n\nCopy and paste this code into the security code field on your application:\n\n"
                  "Hk7pQ2xa\n\nAfter you enter the code, resubmit your application.\nThe code expires in 10 minutes.")
WORKDAY = mail("Verify your email", "Your verification code is 482913. It expires in 15 minutes.", 2,
               sender="noreply@myworkday.com")
NEWSLETTER = mail("Your weekly digest", "Top 10 jobs in 2026. Use promo code SAVE20 at checkout.", 0, sender="news@x.com")


class CodeTests(unittest.TestCase):
    def test_greenhouse_mixed_case_code(self):
        best = find_verification([GREENHOUSE])[0]
        self.assertEqual((best.kind, best.value), ("code", "Hk7pQ2xa"))

    def test_numeric_code_in_sentence(self):
        self.assertEqual(find_verification([WORKDAY])[0].value, "482913")

    def test_junk_folder_counts(self):
        junk = mail("Verification code", "Your one-time passcode:\n730 115".replace(" ", ""), folder="Junk")
        self.assertEqual(find_verification([junk])[0].value, "730115")

    def test_old_mails_ignored(self):
        self.assertEqual(find_verification([mail("Your code", "Code: 111222", 60)], since=NOW - dt.timedelta(minutes=10)), [])

    def test_prefers_ats_and_newest(self):
        res = find_verification([NEWSLETTER, WORKDAY, GREENHOUSE], hint="Livefront")
        self.assertEqual(res[0].value, "Hk7pQ2xa")
        self.assertNotIn("2026", [f.value for f in res])

    def test_verification_link(self):
        m = mail("Confirm your email", "Click https://boards.greenhouse.io/verify?token=abc123XYZ to confirm. "
                 "Unsubscribe: https://x.com/unsubscribe")
        links = [f.value for f in find_verification([m]) if f.kind == "link"]
        self.assertEqual(links, ["https://boards.greenhouse.io/verify?token=abc123XYZ"])

    def test_no_words_as_codes(self):
        m = mail("Thank you for applying", "Dear Kevin, Thank you for your application. Security team")
        self.assertEqual([f for f in find_verification([m]) if f.kind == "code"], [])


class NewestTests(unittest.TestCase):
    def test_newest_unused_code(self):
        from autobid2.mail import best_code
        old = mail("Your verification code", "Your verification code is:\n111111", 20)
        new = mail("Your verification code", "Your verification code is:\n482913", 1)
        self.assertEqual(best_code([old, new], NOW - dt.timedelta(minutes=30), exclude=set()).value, "482913")
        self.assertEqual(best_code([old, new], NOW - dt.timedelta(minutes=30), exclude={"482913"}).value, "111111")
        self.assertIsNone(best_code([old, new], NOW - dt.timedelta(minutes=10), exclude={"482913"}))

    def test_conversation_takes_the_newest_message(self):
        """Outlook shows a conversation newest-first: the first code in it is the latest one."""
        from autobid2.mail import best_code
        conv = mail("Your verification code", "Your verification code is:\n482913\n\n-----\nFrom: Acme\n"
                    "Your verification code is:\n111111", 1)
        self.assertEqual(best_code([conv], NOW - dt.timedelta(minutes=30), exclude=set()).value, "482913")

    def test_newest_link_and_used_links(self):
        from autobid2.mail import verification_link
        a = mail("Verify your email", "Click https://acme.wd1.myworkdayjobs.com/verify?t=old to verify", 15,
                 sender="noreply@myworkday.com")
        b = mail("Verify your email", "Click https://acme.wd1.myworkdayjobs.com/verify?t=new to verify", 2,
                 sender="noreply@myworkday.com")
        host = "acme.wd1.myworkdayjobs.com"
        self.assertTrue(verification_link([a, b], None, host, exclude=set()).value.endswith("t=new"))
        used = {"https://acme.wd1.myworkdayjobs.com/verify?t=new"}
        self.assertTrue(verification_link([a, b], None, host, exclude=used).value.endswith("t=old"))


class LinkTests(unittest.TestCase):
    def test_workday_link_through_safe_links(self):
        from autobid2.mail import verification_link
        m = mail("Verify your candidate account", "Please verify your account.\nLinks:\n"
                 "https://www.workday.com/en-us/privacy.html\n"
                 "https://nam12.safelinks.protection.outlook.com/?url=https%3A%2F%2Facme.wd1.myworkdayjobs.com%2F"
                 "en-US%2FExternal%2Factivate%2Fabc123&data=x\n"
                 "https://other.example.com/confirm?x=1", sender="acme@myworkday.com")
        f = verification_link([m], NOW - dt.timedelta(minutes=10), "acme.wd1.myworkdayjobs.com")
        self.assertEqual(f.value, "https://acme.wd1.myworkdayjobs.com/en-US/External/activate/abc123")

    def test_no_old_links(self):
        from autobid2.mail import verification_link
        m = mail("Verify", "verify: https://acme.wd1.myworkdayjobs.com/activate/old", 90)
        self.assertIsNone(verification_link([m], NOW - dt.timedelta(minutes=10), "acme.wd1.myworkdayjobs.com"))


class GraphParseTests(unittest.TestCase):
    def test_parse_html_message(self):
        m = parse_graph_message({"id": "1", "subject": "Your code", "receivedDateTime": "2026-11-25T14:59:00Z",
                                 "from": {"emailAddress": {"name": "Lever", "address": "no-reply@hire.lever.co"}},
                                 "bodyPreview": "code", "body": {"contentType": "html",
                                 "content": "<p>Your code is</p><p><b>905531</b></p>"}}, "Junk")
        self.assertEqual((m.folder, m.address, m.received.minute), ("Junk", "no-reply@hire.lever.co", 59))
        self.assertIn("905531", m.body)
        self.assertEqual(find_verification([m])[0].value, "905531")

    def test_html_to_text(self):
        self.assertEqual(html_to_text("<div>A&amp;B<br>C</div><style>x{}</style>"), "A&B\nC")


if __name__ == "__main__":
    unittest.main()
