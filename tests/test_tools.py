import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import ledger  # noqa: E402
import lint_email  # noqa: E402

GOOD = """Subject: your pricing page teardown

Hi Meera,

Your teardown of the three-tier pricing page changed how I think about anchor plans. The point about the middle tier doing the selling stuck with me.

I'm a second-year economics student building a small pricing experiment for a campus food app, and I'm stuck on how to pick a first test when traffic is low.

Would you be open to a 15 minute call sometime in the next two weeks? Happy to send the two options beforehand so it's quick.

Arjun
"""

BAD = """Subject: RE: AMAZING OPPORTUNITY!

Hi [First Name],

I hope this email finds you well. My name is Sam and I came across your profile — I was impressed by your journey. I am passionate about helping companies leverage cutting-edge AI.

- We unlock growth
- We elevate teams

Looking forward to hearing from you.
"""


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir, self.old_cap = ledger.DATA_DIR, ledger.DAILY_CAP
        ledger.DATA_DIR = Path(self.tmp.name)
        ledger.DAILY_CAP = 2

    def tearDown(self):
        ledger.DATA_DIR, ledger.DAILY_CAP = self.old_dir, self.old_cap
        self.tmp.cleanup()

    def people(self):
        return [
            {"email": "A@Example.com", "name": "A One", "company": "Example"},
            {"email": "b@example.org", "name": "B Two", "company": "Org"},
        ]

    def test_add_normalises_and_fills_domain(self):
        out = ledger.add(self.people(), "c1")
        self.assertEqual(out["added"], ["a@example.com", "b@example.org"])
        row = ledger.load()[0]
        self.assertEqual((row["domain"], row["status"], row["campaign"]), ("example.com", "found", "c1"))

    def test_duplicates_and_missing_email_are_skipped(self):
        ledger.add(self.people(), "c1")
        out = ledger.add(self.people() + [{"name": "No Email"}], "c2")
        self.assertEqual(out["added"], [])
        self.assertEqual([s["reason"] for s in out["skipped"]], ["duplicate", "duplicate", "no email"])
        self.assertEqual(len(ledger.load()), 2)

    def test_suppressed_address_and_domain_are_blocked(self):
        ledger.suppress("b@example.org")
        ledger.suppress("Example.com")
        out = ledger.add(self.people(), "c1")
        self.assertEqual(out["added"], [])
        self.assertFalse(ledger.check("anyone@example.com")["ok"])
        self.assertTrue(ledger.check("x@other.io")["ok"])

    def test_check_reports_existing_prospect(self):
        ledger.add(self.people(), "c1")
        result = ledger.check("a@example.com")
        self.assertFalse(result["ok"])
        self.assertIn("already in ledger", result["reason"])

    def test_status_updates_and_bounce_suppresses(self):
        ledger.add(self.people(), "c1")
        row = ledger.set_status("a@example.com", "drafted", "https://mail/x")
        self.assertEqual((row["status"], row["draft_url"]), ("drafted", "https://mail/x"))
        ledger.set_status("b@example.org", "bounced")
        self.assertTrue(ledger.is_suppressed("b@example.org"))
        with self.assertRaises(KeyError):
            ledger.set_status("nobody@x.io", "sent")
        with self.assertRaises(ValueError):
            ledger.set_status("a@example.com", "maybe")

    def test_daily_cap_counts_only_today(self):
        ledger.add(self.people(), "c1")
        self.assertEqual(ledger.remaining_today(), 2)
        ledger.set_status("a@example.com", "drafted")
        self.assertEqual(ledger.remaining_today(), 1)
        ledger.set_status("b@example.org", "drafted")
        self.assertEqual(ledger.remaining_today(), 0)
        self.assertEqual(ledger.drafted_today(date.today() + timedelta(days=1)), 0)

    def test_stats_groups_by_campaign_and_status(self):
        ledger.add(self.people(), "c1")
        ledger.set_status("a@example.com", "sent")
        self.assertEqual(ledger.stats(), {"c1": {"sent": 1, "found": 1}})

    def test_cli_round_trip(self):
        path = Path(self.tmp.name) / "p.json"
        path.write_text('[{"email": "z@cli.dev", "name": "Z"}]', encoding="utf-8")
        self.assertEqual(ledger.main(["add", "--campaign", "cli", "--file", str(path)]), 0)
        self.assertEqual(ledger.main(["status", "z@cli.dev", "drafted"]), 0)
        self.assertEqual(ledger.main(["status", "missing@cli.dev", "sent"]), 1)


class LintTests(unittest.TestCase):
    def test_good_email_passes(self):
        result = lint_email.lint(GOOD)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["subject"], "your pricing page teardown")

    def test_bad_email_fails_on_each_rule(self):
        errors = " | ".join(lint_email.lint(BAD)["errors"])
        for expected in [
            "fakes a reply", "shouts", "finds you well", "my name is",
            "came across your profile", "leverage", "placeholder", "dash",
            "markdown", "no question",
        ]:
            self.assertIn(expected, errors)

    def test_too_short(self):
        result = lint_email.lint("Subject: hi there\n\nCan we talk next week?")
        self.assertTrue(any("minimum" in e for e in result["errors"]))

    def test_missing_subject_and_too_long(self):
        result = lint_email.lint("Hello there. " * 80 + "Can we talk?")
        self.assertIn("missing 'Subject:' line", result["errors"])
        self.assertTrue(any("maximum" in e for e in result["errors"]))

    def test_banned_phrase_needs_word_boundary(self):
        text = GOOD.replace("stuck with me", "stuck with me, it unlocked a lot")
        self.assertTrue(lint_email.lint(text)["ok"])

    def test_emoji_and_sentence_warnings(self):
        result = lint_email.lint(GOOD.replace("Arjun", "Arjun \U0001F600"))
        self.assertIn("contains an emoji", result["errors"])
        heavy = "Subject: hello there\n\n" + "I did a thing that matters to me. " * 8 + "Can we talk?"
        self.assertTrue(any("start with 'I'" in w for w in lint_email.lint(heavy)["warnings"]))


if __name__ == "__main__":
    unittest.main()
