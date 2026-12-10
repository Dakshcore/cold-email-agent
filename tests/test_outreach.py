"""Tests for the personal outreach tool. No network, no API key, no Gmail.

The two things worth testing are the ones that decide whether an email is any good: the gates in
`write.draft` (claim check, lint, one repair, fail closed) and the headers in `gmail.build`
(display name, Message-ID domain, threading, footer).
"""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from outreach import gmail, mail, microsoft, people, rank, research, write  # noqa: E402
from outreach import linting  # noqa: E402  (also puts tools/ on sys.path)

import ledger  # noqa: E402

GOOD_BODY = """Hi Meera,

Your teardown of the three tier pricing page changed how I think about anchor plans. The point about the middle tier doing the selling stuck with me.

I am a second year economics student building a small pricing experiment for a campus food app, and I am stuck on how to pick a first test when traffic is low.

Would you be open to a 15 minute call in the next two weeks? Happy to send what I am weighing first.

Arjun"""

BRIEF = "Ask for a 15 minute call about pricing experiments."
PROFILE = "Name: Arjun\nWhat I do: second year economics student, builds small pricing experiments."
FACTS = [{"text": "The pricing page teardown covers three tiers", "url": "https://acme.test/pricing", "kind": "post"}]
PERSON = {"email": "meera@acme.test", "name": "Meera Rao", "title": "Head of Product", "company": "Acme"}


class FakeClient:
    """Stands in for anthropic.Anthropic: returns the queued replies, in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.prompts.append(kwargs["messages"][0]["content"])
        text = self.replies.pop(0) if self.replies else "{}"
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


def writer_reply(body=GOOD_BODY, subject="your pricing page teardown", evidence="E1"):
    import json
    return json.dumps({"subject": subject, "body": body, "evidence": evidence, "why": "she owns pricing"})


class WriteTests(unittest.TestCase):
    def test_good_email_passes_both_gates(self):
        client = FakeClient([writer_reply(), '{"unsupported": []}'])
        email = write.draft(PERSON, FACTS, PROFILE, BRIEF, client=client)
        self.assertTrue(email["lint"]["ok"])
        self.assertEqual(email["evidence_url"], "https://acme.test/pricing")
        self.assertIn("pricing", email["body"])
        self.assertIn("Subject: your pricing page teardown", email["text"])

    def test_banned_phrase_is_repaired_once(self):
        bad = GOOD_BODY.replace("Hi Meera,\n\n", "Hi Meera,\n\nI hope this email finds you well. ")
        client = FakeClient([writer_reply(bad), '{"unsupported": []}', writer_reply(), '{"unsupported": []}'])
        email = write.draft(PERSON, FACTS, PROFILE, BRIEF, client=client)
        self.assertTrue(email["lint"]["ok"])
        self.assertNotIn("finds you well", email["body"])
        self.assertEqual(len(client.prompts), 4)

    def test_still_bad_after_repair_raises(self):
        bad = GOOD_BODY.replace("Hi Meera,\n\n", "Hi Meera,\n\nI hope this email finds you well. ")
        client = FakeClient([writer_reply(bad), '{"unsupported": []}', writer_reply(bad), '{"unsupported": []}'])
        with self.assertRaises(write.WriteError):
            write.draft(PERSON, FACTS, PROFILE, BRIEF, client=client)

    def test_claim_check_that_leaves_nothing_raises(self):
        writer = writer_reply(body="Hi Meera, saw your pricing page.")
        client = FakeClient([writer, '{"unsupported": []}'])
        with self.assertRaises(write.WriteError):
            write.draft(PERSON, FACTS, PROFILE, BRIEF, client=client)

    def test_citing_a_fact_that_does_not_exist_raises(self):
        client = FakeClient([writer_reply(evidence="E7"), '{"unsupported": []}'])
        with self.assertRaises(write.WriteError):
            write.draft(PERSON, FACTS, PROFILE, BRIEF, client=client)

    def test_unsourced_number_is_cut(self):
        self.assertEqual(write.unsourced_numbers("We cut costs by 40%.", "no numbers here"), ["We cut costs by 40%."])
        self.assertEqual(write.unsourced_numbers("We cut costs by 40%.", "40% cheaper"), [])

    def test_parse_rejects_non_json(self):
        with self.assertRaises(write.WriteError):
            write.parse("Sure! Here is your email.")


class LintBridgeTests(unittest.TestCase):
    def test_same_rules_as_the_skill(self):
        self.assertIn("i hope this email finds you well", linting.BANNED)
        verdict = linting.lint(linting.as_text("Re: hello there!", "short body"))
        self.assertFalse(verdict["ok"])

    def test_parse_round_trip(self):
        text = linting.as_text("your pricing page teardown", "Body here.")
        self.assertEqual(linting.parse(text), ("your pricing page teardown", "Body here."))


class GmailTests(unittest.TestCase):
    sender = {"name": "Arjun Mehta", "address": "arjun@gmail.com", "link": "https://arjun.dev", "phone": "", "postal": ""}

    def test_headers_are_owned_not_defaults(self):
        message = gmail.build("meera@acme.test", "your pricing page teardown", "Hi Meera,\n\nBody.", self.sender)
        self.assertEqual(message["From"], "Arjun Mehta <arjun@gmail.com>")
        self.assertTrue(message["Message-ID"].endswith("@gmail.com>"))
        self.assertEqual(message["Subject"], "your pricing page teardown")
        self.assertEqual(message.get_content_type(), "text/plain")
        self.assertIn("Not relevant? Reply", message.get_content())
        self.assertIn("--\nArjun Mehta", message.get_content())

    def test_followup_threads(self):
        message = gmail.build("meera@acme.test", "Re: your pricing page teardown", "One more thing.", self.sender,
                              in_reply_to="<abc@gmail.com>")
        self.assertEqual(message["In-Reply-To"], "<abc@gmail.com>")
        self.assertEqual(message["References"], "<abc@gmail.com>")

    def test_message_id_can_be_reused(self):
        message = gmail.build("meera@acme.test", "s", "b", self.sender, msg_id="<keep@gmail.com>")
        self.assertEqual(message["Message-ID"], "<keep@gmail.com>")

    def test_newlines_in_address_are_impossible(self):
        message = gmail.build("meera@acme.test", "s", "b", self.sender)
        self.assertNotIn("\n", message["To"])

    def test_optout_phrases(self):
        self.assertTrue(gmail.opted_out("please remove me from this list"))
        self.assertTrue(gmail.opted_out("Not interested, thanks"))
        self.assertFalse(gmail.opted_out("Happy to chat next week"))


class ResearchTests(unittest.TestCase):
    PAGE = """<html><head><title>Acme | Pricing tools</title>
      <meta name="description" content="Acme makes pricing tools for small shops.">
      <link rel="alternate" type="application/rss+xml" href="/feed.xml">
      <script>var x = "cdn.shopify.com"</script></head>
      <body><h1>We do pricing</h1><p>Built in Leeds.</p><a href="mailto:meera@acme.test">Meera Rao</a></body></html>"""

    def test_text_drops_scripts_and_marks_blocks(self):
        text = research.text_of(self.PAGE)
        self.assertIn("We do pricing", text)
        self.assertNotIn("cdn.shopify.com", text)

    def test_meta_and_relative_feed(self):
        info = research.meta_of(self.PAGE, "https://acme.test/")
        self.assertEqual(info["description"], "Acme makes pricing tools for small shops.")
        self.assertEqual(info["feeds"], ["https://acme.test/feed.xml"])

    def test_feed_items_are_filtered_by_date(self):
        feed = """<rss><channel>
          <item><title>New pricing teardown</title><link>https://acme.test/a</link><pubDate>Tue, 01 Dec 2026 09:00:00 +0000</pubDate></item>
          <item><title>Ancient post</title><link>https://acme.test/old</link><pubDate>Tue, 01 Dec 2019 09:00:00 +0000</pubDate></item>
        </channel></rss>"""
        items = research.feed_items(feed, max_age_days=180)
        self.assertEqual([i["title"] for i in items], ["New pricing teardown"])

    def test_private_hosts_are_refused(self):
        self.assertFalse(research.allowed("http://127.0.0.1/"))
        self.assertFalse(research.allowed("file:///etc/passwd"))


class PeopleTests(unittest.TestCase):
    PAGE = """<html><body><div>
      <a href="mailto:meera@acme.test">Meera Rao</a><p>Meera Rao, Head of Product</p>
      <a href="mailto:info@acme.test">Contact us</a>
      <p>Jane Holdsworth, Director of Growth, jane [at] acme [dot] com</p>
      </div></body></html>"""

    def test_finds_people_and_role_boxes(self):
        found = people.people_in(self.PAGE, "https://acme.test/team", "acme.test", "Acme")
        emails = {p["email"] for p in found}
        self.assertIn("meera@acme.test", emails)
        self.assertIn("info@acme.test", emails)
        self.assertIn("jane@acme.com", emails)
        self.assertTrue(people.is_role_address("info@acme.test"))
        self.assertFalse(people.is_role_address("meera@acme.test"))

    def test_name_guess(self):
        self.assertEqual(people.guess_name("Meera Rao, Head of Product"), "Meera Rao")
        self.assertEqual(people.guess_name("the pricing page"), "")

    def test_asset_names_placeholders_and_other_companies_are_rejected(self):
        self.assertFalse(people.plausible("icon@72.png", "acme.test"))
        self.assertFalse(people.plausible("you@company.com", "acme.test"))
        self.assertFalse(people.plausible("julie@hey.com", "basecamp.com"))
        self.assertTrue(people.plausible("meera@acme.test", "acme.test"))
        self.assertTrue(people.plausible("meera@mail.acme.test", "acme.test"))
        self.assertTrue(people.plausible("info@acme.test", "acme.test"))

    def test_csv_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "people.csv"
            path.write_text("email,name,title,website,note\nmeera@acme.test,Meera Rao,Head of Product,acme.test,raised a seed round\n", encoding="utf-8")
            found = people.from_csv(path)
            self.assertEqual(found[0]["name"], "Meera Rao")
            self.assertEqual(found[0]["domain"], "acme.test")
            self.assertEqual(found[0]["note"], "raised a seed round")


class RankTests(unittest.TestCase):
    def test_orders_by_score_and_cuts(self):
        candidates = [{"email": "a@x.com", "name": "A", "title": "", "company": "X", "context": ""},
                      {"email": "b@x.com", "name": "B", "title": "", "company": "X", "context": ""}]
        reply = '{"ranked": [{"email": "a@x.com", "score": 3, "why": "wrong function"}, {"email": "b@x.com", "score": 9, "why": "owns it"}]}'
        ranked = rank.rank("brief", candidates, top=1, ask=lambda prompt: reply)
        self.assertEqual([p["email"] for p in ranked], ["b@x.com"])
        self.assertEqual(ranked[0]["score"], 9.0)

    def test_unscored_candidates_do_not_crash(self):
        reply = '{"ranked": [{"email": "b@x.com", "score": "high", "why": "x"}]}'
        with self.assertRaises(rank.RankError):
            rank.parse(reply)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = ledger.DATA_DIR
        ledger.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        ledger.DATA_DIR = self.old
        self.tmp.cleanup()

    def test_add_then_update_round_trip(self):
        ledger.add([{"email": "meera@acme.test", "name": "Meera Rao"}], "acme")
        row = ledger.update("meera@acme.test", status="drafted", message_id="<1@x>", subject="hello")
        self.assertEqual(row["status"], "drafted")
        self.assertEqual(ledger.load()[0]["message_id"], "<1@x>")

    def test_unknown_field_raises(self):
        ledger.add([{"email": "meera@acme.test"}], "acme")
        with self.assertRaises(ValueError):
            ledger.update("meera@acme.test", made_up="x")

    def test_bounce_and_stop_are_remembered(self):
        ledger.add([{"email": "meera@acme.test"}], "acme")
        ledger.set_status("meera@acme.test", "bounced")
        self.assertTrue(ledger.is_suppressed("meera@acme.test"))


class MailProviderTests(unittest.TestCase):
    def test_provider_follows_the_address(self):
        self.assertEqual(mail.provider({"address": "a@outlook.com"}), "microsoft")
        self.assertEqual(mail.provider({"address": "a@hotmail.co.uk"}), "microsoft")
        self.assertEqual(mail.provider({"address": "a@gmail.com"}), "gmail")
        self.assertEqual(mail.provider({"address": "a@studio.dev"}), "smtp")

    def test_override_wins(self):
        import os
        os.environ["MAIL_PROVIDER"] = "microsoft"
        try:
            self.assertEqual(mail.provider({"address": "a@studio.dev"}), "microsoft")
        finally:
            del os.environ["MAIL_PROVIDER"]

    def test_footer_goes_on_every_channel(self):
        sender = {"name": "Daksh Chaudhary", "address": "d@outlook.com", "link": "", "phone": "", "postal": ""}
        self.assertIn("Not relevant? Reply", mail.body_with_footer("Hi.", sender))

    def test_missing_password_says_what_to_set(self):
        with self.assertRaises(gmail.MailError) as caught:
            gmail.password({"address": "a@gmail.com", "app_password": ""})
        self.assertIn("GMAIL_APP_PASSWORD", str(caught.exception))


class FakeResponse:
    def __init__(self, code, body):
        self.status_code = code
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


class FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, *args, **kwargs):
        return self.responses.pop(0)

    def get(self, *args, **kwargs):
        return self.responses.pop(0)


class MicrosoftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_tokens = microsoft.TOKENS
        microsoft.TOKENS = Path(self.tmp.name) / ".tokens.json"

    def tearDown(self):
        microsoft.TOKENS = self.old_tokens
        self.tmp.cleanup()

    def test_payload_is_plain_text(self):
        payload = microsoft.message_payload("meera@acme.test", "your pricing page", "Body.")
        self.assertEqual(payload["body"]["contentType"], "text")
        self.assertEqual(payload["toRecipients"][0]["emailAddress"]["address"], "meera@acme.test")
        self.assertEqual(payload["subject"], "your pricing page")

    def test_no_login_says_so(self):
        with self.assertRaises(microsoft.GraphError) as caught:
            microsoft.token("client-1")
        self.assertIn("outreach login", str(caught.exception))

    def test_device_code_then_token_is_cached(self):
        device = {"user_code": "ABCD", "verification_uri": "https://microsoft.com/devicelogin",
                  "device_code": "dev", "interval": 0, "expires_in": 60}
        pending = {"error": "authorization_pending"}
        granted = {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}
        old = microsoft.httpx_client
        microsoft.httpx_client = lambda: FakeHttp([FakeResponse(200, device), FakeResponse(400, pending), FakeResponse(200, granted)])
        try:
            printed = []
            microsoft.login("client-1", sleep=lambda s: None, out=printed.append)
        finally:
            microsoft.httpx_client = old
        self.assertTrue(any("ABCD" in line for line in printed))
        self.assertEqual(microsoft.load_tokens()["refresh_token"], "rt")

    def test_expired_token_is_refreshed(self):
        microsoft.save_tokens({"access_token": "old", "refresh_token": "rt", "expires_at": 0, "client_id": "client-1"})
        old = microsoft.httpx_client
        microsoft.httpx_client = lambda: FakeHttp([FakeResponse(200, {"access_token": "new", "expires_in": 3600})])
        try:
            self.assertEqual(microsoft.token("client-1"), "new")
        finally:
            microsoft.httpx_client = old
        self.assertEqual(microsoft.load_tokens()["access_token"], "new")

    def test_refresh_failure_is_loud(self):
        microsoft.save_tokens({"refresh_token": "rt", "expires_at": 0, "client_id": "client-1"})
        old = microsoft.httpx_client
        microsoft.httpx_client = lambda: FakeHttp([FakeResponse(400, {"error_description": "expired"})])
        try:
            with self.assertRaises(microsoft.GraphError) as caught:
                microsoft.token("client-1")
        finally:
            microsoft.httpx_client = old
        self.assertIn("expired", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
