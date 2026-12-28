#!/usr/bin/env python3
"""0.2.4-test.2 (owner 2026-12-28): "Approvals should only be requested when the user hasn't explicitly given
instructions to do that thing. Further, when approval is granted, turtle's session needs to resume to action the
approval. Currently turtle just sits."

  - the person's own words (their private queue only) give their member a grant of change kinds; a card or a One change
    of those kinds is approved by the harness, registered in One with the window's key, with no card shown;
  - kinds the words refuse ("don't send anything") or never named (money, deleting) still ask, with the reason;
  - a yes queues the asking member's next session (resume), which gets the approved job attached and the exact command;
    the record lives in private state, so a restart of the loop still resumes it;
  - the session that still runs and uses its yes is not resumed twice.
Against tests/runtime/fake_one.py (one-core's frozen shapes). No Mac needed.
"""
import json
import os
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "core" / "one"), str(KIT / "core" / "browser_own"), str(KIT / "core" / "turtle"),
                str(KIT / "lib")]
import one  # noqa: E402
import own  # noqa: E402
from test_one_broker import Base  # noqa: E402

PAIR_TEST = ("In my One, set up an AI teammate called Lead finder that adds sales leads to the CRM. Give it two jobs: "
             "add these 3 leads: Ann Lee ann@example.com, Bo Kim bo@example.com, Cy Ray cy@example.com; and log a short "
             "two-sentence intro email draft on each contact. Don't send anything. Then tell me how the jobs went.")


class Words(unittest.TestCase):
    def test_kinds_from_the_persons_words(self):
        rows = [
            (PAIR_TEST, ["write"]),
            ("import my contacts into the CRM", ["write"]),
            ("add these people to my CRM", ["write"]),
            ("send these emails", ["send"]),
            ("email them the intro", ["send"]),
            ("draft an intro email for each lead", ["write"]),
            ("cancel my subscriptions", ["delete"]),
            ("tell me what is in my CRM", []),
            ("summarize my week", []),
            ("add them and email everyone", ["write", "send"]),
            ("pay the invoice from Acme", ["money"]),
            ("no emails please, just add the leads", ["write"]),
            ("Don’t send anything, add contacts", ["write"]),
            ("add the leads but do not email them", ["write"]),
            ("write drafts only", ["write"]),
            ("remove the duplicate contacts", ["delete"]),
        ]
        for text, want in rows:
            self.assertEqual(own.request_kinds(text), want, text)

    def test_sites_in_words(self):
        self.assertTrue(own.site_in_words("mail.google.com", "send the 24 emails from my Gmail"))
        self.assertTrue(own.site_in_words("linkedin.com", "message them on LinkedIn"))
        self.assertFalse(own.site_in_words("evil.example", "message them on LinkedIn"))


class RequestIsTheApproval(Base):
    def grant(self, words, member="helper"):
        return own.set_grant(self.a, member, words, "t0")

    def test_requested_card_runs_with_no_ask_and_is_registered_in_one(self):
        self.pair()
        self.grant(PAIR_TEST)
        r = self.call(verb="batch", what="add 3 leads and log a draft on each",
                      tools="crm.create_contact,crm.create_company", count=6)
        self.assertTrue(r.get("ok"), r)
        self.assertTrue(r["batch"].get("by_request"))
        self.assertFalse([a for a in own.state(self.a)["asks"].values() if not a.get("answer")])   # no card shown
        self.assertEqual(len(self.fake.batches), 1)                                  # One holds the same approval
        self.assertEqual(self.fake.batches[0]["count"], 6)
        key = own.bkey(self.a, "t1")
        self.assertEqual(self.fake.batches[0].get("sourceRef"), key)
        for i in range(3):
            out = self.call(verb="run", tool="crm.create_contact", input={"name": f"n{i}"})
            self.assertTrue(out.get("ok"), out)

    def test_refused_or_unasked_kinds_still_ask_with_the_reason(self):
        self.pair()
        self.grant(PAIR_TEST)                                                        # "Don't send anything"
        r = self.call(verb="batch", what="email the 3 leads", tools="crm.create_contact,crm.send_message", count=6)
        self.assertIn("paused", r)
        self.assertIn("did not ask to send", r["paused"]["why"])
        out = self.call(verb="run", tool="crm.send_message", input={"to": "ann@example.com"})
        self.assertIn("paused", out)                                                 # a send nobody asked for asks
        out = self.call(verb="run", tool="crm.delete_contact", input={"id": "c1"})
        self.assertIn("paused", out)
        out = self.call(verb="run", tool="erp.pay_invoice", input={"id": "i1"})
        self.assertIn("paused", out)

    def test_no_request_asks_as_before(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.assertIn("paused", r)
        self.assertNotIn("did not ask", r["paused"]["why"])

    def test_requested_change_without_a_card_runs_under_the_request(self):
        self.pair()
        self.grant("add Ann Lee to my CRM")
        out = self.call(verb="run", tool="crm.create_contact", input={"name": "Ann Lee"})
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(len(self.fake.batches), 1)
        self.assertTrue(self.fake.batches[0]["sourceRef"].startswith("asked:"))
        self.assertEqual(self.fake.batches[0]["tools"], ["crm.create_contact"])
        out = self.call(verb="run", tool="crm.create_contact", input={"name": "Bo Kim"})
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(len(self.fake.batches), 1)                                   # the same card, counted
        rows = [json.loads(x) for x in (own._sd(self.a) / one.LOG).read_text().splitlines()]
        self.assertTrue(any("your request" in str(r.get("result")) for r in rows))

    def test_without_the_windows_approval_key_it_asks(self):
        self.pair()
        self.b._app_key = ""                                     # an older window handed only the teammate key
        self.grant("add Ann Lee to my CRM")
        out = self.call(verb="run", tool="crm.create_contact", input={"name": "Ann Lee"})
        self.assertIn("paused", out)
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.assertIn("paused", r)

    def test_newest_request_governs(self):
        self.pair()
        self.grant("add Ann Lee to my CRM")
        self.grant("summarize my CRM")
        out = self.call(verb="run", tool="crm.create_contact", input={"name": "Ann Lee"})
        self.assertIn("paused", out)

    def test_grant_is_per_member(self):
        self.pair()
        self.grant("add Ann Lee to my CRM", member="root")
        out = self.call(verb="run", tool="crm.create_contact", input={"name": "Ann Lee"})   # token is 'helper'
        self.assertIn("paused", out)

    def test_browser_batch_named_in_words_and_any_site_keeps_site_asks(self):
        import access
        access.set_cap(own._sd(self.a), "own_browser", True)
        self.assertTrue(own.enabled(self.a))
        own.set_grant(self.a, "helper", "send the 3 intro emails from my Gmail", "t0")
        b = own.batch_request(self.a, "helper", "t1", {"what": "send 3 emails", "sites": ["mail.google.com"],
                                                       "count": 3})
        self.assertTrue(b.get("by_request"))
        self.assertEqual(b["sites"], ["mail.google.com"])
        own.set_grant(self.a, "helper", "send the 3 intro emails", "t0")
        b = own.batch_request(self.a, "helper", "t2", {"what": "send 3 emails again", "sites": ["evil.example"],
                                                       "count": 3})
        self.assertEqual(b["sites"], ["any"])                     # a site the person did not name asks once
        with self.assertRaises(own.Paused):
            own.batch_request(self.a, "helper", "t3", {"what": "change the password", "sites": ["mail.google.com"],
                                                       "count": 1, "also": ["account"]})


class ResumeOnYes(Base):
    def setUp(self):
        super().setUp()
        import turtle as T
        self.T = T

    def test_yes_queues_the_asking_members_next_session_with_the_job_attached(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        aid = r["paused"]["ask_id"]
        self.b.release_turn("t1")                                 # the session ended (it "just sat" before)
        self.answer(aid)
        rec = own.state(self.a)["resume"][aid]
        self.assertEqual((rec["member"], rec["state"]), ("helper", "new"))
        self.assertEqual(self.T.resume_after_yes(self.a), ["helper"])
        reqs = list((self.a / ".organism" / "turtle" / "requests").glob("*_again_helper_*.json"))
        self.assertEqual(len(reqs), 1)
        q = json.loads(reqs[0].read_text())
        self.assertTrue(q.get("resume_after_yes"))
        self.assertEqual(q.get("urgency"), "critical")
        self.assertEqual(self.T.resume_after_yes(self.a), [])     # queued once
        text = self.T.resume_lines(self.T.resumed_for(self.a, "helper"))
        self.assertIn("said YES", text)
        self.assertIn("add 2 people", text)
        self.T.resumed_for(self.a, "helper", "t2")                # the resumed turn starts: the job is attached
        self.assertEqual(own.bkey(self.a, "t2"), own.spec_key("helper", own.state(self.a)["batches"][
            own.bkey(self.a, "t2")]))
        tok2 = one.issue_token(self.a, "t2", "helper")
        for i in range(2):
            out = self.b.handle(tok2, {"verb": "run", "tool": "crm.create_contact", "input": {"name": f"p{i}"}})
            self.assertTrue(out.get("ok"), out)                   # no second card, no new message from the person

    def test_one_change_yes_resumes_with_the_exact_command(self):
        self.pair()
        out = self.call(verb="run", tool="crm.send_message", input={"to": "ann@example.com", "body": "hi"})
        aid = out["paused"]["ask_id"]
        self.b.release_turn("t1")
        self.answer(aid)
        self.assertEqual(self.T.resume_after_yes(self.a), ["helper"])
        text = self.T.resume_lines(self.T.resumed_for(self.a, "helper"))
        self.assertIn("organism one run crm.send_message", text)
        self.assertIn("ann@example.com", text)
        self.T.resumed_for(self.a, "helper", "t2")
        tok2 = one.issue_token(self.a, "t2", "helper")
        r = self.b.handle(tok2, {"verb": "run", "tool": "crm.send_message",
                                 "input": {"to": "ann@example.com", "body": "hi"}})
        self.assertTrue(r.get("ok"), r)
        r = self.b.handle(tok2, {"verb": "run", "tool": "crm.send_message",
                                 "input": {"to": "ann@example.com", "body": "hi"}})
        self.assertIn("paused", r)                                # the yes was for one send

    def test_session_that_still_runs_and_uses_its_yes_is_not_resumed(self):
        self.pair()
        out = self.call(verb="run", tool="crm.send_message", input={"to": "ann@example.com"})
        self.answer(out["paused"]["ask_id"])                     # the session still runs (token alive)
        r = self.call(verb="run", tool="crm.send_message", input={"to": "ann@example.com"})
        self.assertTrue(r.get("ok"), r)
        self.b.release_turn("t1")
        self.assertEqual(self.T.resume_after_yes(self.a), [])

    def test_resume_survives_a_restart(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.b.release_turn("t1")
        self.answer(r["paused"]["ask_id"])
        self.b.stop()                                             # the loop is gone; a new one starts later
        self.b = one.Broker(self.a)
        self.b.start()
        self.assertEqual(self.T.resume_after_yes(self.a), ["helper"])

    def test_no_resume_after_no(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.b.release_turn("t1")
        self.answer(r["paused"]["ask_id"], "no")
        self.assertEqual(self.T.resume_after_yes(self.a), [])

    def test_cards_wait_for_the_person_beyond_fifteen_minutes(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        aid = r["paused"]["ask_id"]
        with own.state_lock(self.a):
            d = own.state(self.a)
            d["asks"][aid]["ts"] = time.time() - 3 * 3600
            own._wj(own._sd(self.a) / own.STATE, d)
        own._ask(self.a, "site", "x.example", "helper", "t1", "https://x.example/")      # prunes old asks
        self.assertIn(aid, own.state(self.a)["asks"])


if __name__ == "__main__":
    unittest.main()
