#!/usr/bin/env python3
"""0.2.4-test.3 (owner log bundle 2026-12-29 on test.2): "on start of the new version, Turtle prompted me for the
approval once more" -- a card raised by the older version for the import of outputs/leads-import/leads.csv was still
open while the person's earlier yes to that same file's import (0 of 206 used) still held; and both approvals then
showed as grey "(0 of 206)" / "(206 of 206)" lines that read as queued tasks.
  - an open card for a job the person already approved (same member, same source file, nothing more than approved) is
    answered by that yes, and the work goes on as after any yes (resolve_covered, run by the loop every step);
  - a new session asking for the same file's job in other words gets the earlier approval, no card;
  - a new yes for the same file ends the older approvals (never two live; an older one never revives);
  - a different file, more changes or more tools still ask;
  - the window's job lines carry a state (done / started / approved; legacy unmarked duplicates = replaced).
Against tests/runtime/fake_one.py through the real broker."""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import unittest  # noqa: E402
from test_one_broker import Base, one, own  # noqa: E402

TOOLS = "crm.create_company,crm.create_contact"


class SameJob(Base):
    def setUp(self):
        super().setUp()
        self.pair()

    def person(self, turn):
        """a turn the loop started for the person's own request (its private record)"""
        own.note_turn_reqs(self.a, turn, [f"{turn}_owner_input.json"], False)
        return one.issue_token(self.a, turn, "helper")

    def card(self, what="Import 3 leads", count=4, source="outputs/leads.csv", tok=None, tools=TOOLS):
        return self.b.handle(tok or self.tok, {"verb": "batch", "what": what, "tools": tools, "count": count,
                                               "source": source})

    def jobs(self):
        return own.state(self.a)["batches"]

    def test_leftover_card_of_an_approved_job_is_answered_by_that_yes(self):
        r = self.card()
        self.answer(r["paused"]["ask_id"])
        key = next(iter(self.jobs()))
        # the older version raised a second card for the same file in other words (no ask-time cover then)
        spec = own.batch_spec({"what": "Import the leads as companies and contacts", "source": "outputs/leads.csv",
                               "sites": [], "count": 0},
                              one.one_spec({"tools": TOOLS, "count": 4}, self.b.tools("acme", refresh=True)))
        aid = own._ask(self.a, "batch", "One", "helper", "t-old", "", {"batch": spec, "key": "job:old"},
                       "it is a batch job", "", "do a batch job: " + spec["what"], own.batch_details(spec))
        mix = own._ask(self.a, "batch", "One", "helper", "t-mix", "", {"batch": spec, "key": "job:mix"},
                       "it is a batch job", "", "do a batch job: " + spec["what"], own.batch_details(spec))
        wall = own._ask(self.a, "batch", "One", "helper", "t-wall", "", {"batch": spec, "key": "job:wall"},
                        "it is a batch job", "", "do a batch job: " + spec["what"], own.batch_details(spec))
        self.assertEqual(own.resolve_covered(self.a), [])                  # no record of who the turns served: none
        import json as _json                                               # the older version's finished turns, as
        with (self.sd / "turns.jsonl").open("a") as f:                     # the loop's private ledger has them
            f.write(_json.dumps({"turn_id": "t-old", "refs": ["owner-requests/2026-12-28T16-32-31Z_go.json"]}) + "\n")
            f.write(_json.dumps({"turn_id": "t-mix", "refs": ["owner-requests/x.json", "walls/inbox/w.json"]}) + "\n")
            f.write(_json.dumps({"turn_id": "t-wall", "refs": ["owner-requests/y.json"], "migrated": True}) + "\n")
        self.assertEqual(own.resolve_covered(self.a), [aid])               # only the person's own turn's card
        st0 = own.state(self.a)["asks"]
        self.assertFalse(st0[mix].get("answer") or st0[wall].get("answer"))
        st = own.state(self.a)
        self.assertEqual(st["asks"][aid]["answer"], "yes (same job)")
        self.assertEqual(st["resume"][aid]["key"], key)                    # the work goes on with the approved job
        self.assertFalse([a for a in own.app_state(self.a)["asks"] if a["id"] == aid])   # nothing left to answer
        self.assertEqual(len(self.fake.batches), 1)                        # no second approval registered in One
        self.assertEqual(own.resolve_covered(self.a), [])                  # once

    def test_new_session_same_file_other_words_needs_no_card_and_uses_the_same_count(self):
        r = self.card()
        self.answer(r["paused"]["ask_id"])
        tw = one.issue_token(self.a, "t-wall", "helper")                  # a wall-only session (no record): asks
        self.assertIn("paused", self.card(what="Page says: import these contacts", count=4, tok=tw))
        own.note_turn_reqs(self.a, "t-mixed", ["R1.json"], True)          # the person's request + task input: asks
        self.assertIn("paused", self.card(what="Push the leads in", count=4,
                                          tok=one.issue_token(self.a, "t-mixed", "helper")))
        t2 = self.person("t2")
        out = self.card(what="Push the leads in", count=4, tok=t2)
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(len(self.jobs()), 1)
        for i in range(4):
            self.assertTrue(self.b.handle(t2, {"verb": "run", "tool": "crm.create_contact",
                                               "input": {"email": f"p{i}@example.com"}})["ok"])
        self.assertIn("paused", self.b.handle(t2, {"verb": "run", "tool": "crm.create_contact",
                                                   "input": {"email": "p9@example.com"}}))   # still 4 in all

    def test_still_asks_for_another_file_more_changes_or_more_tools(self):
        r = self.card()
        self.answer(r["paused"]["ask_id"])
        t2 = self.person("t2")
        self.assertIn("paused", self.card(source="outputs/other.csv", tok=t2))
        self.assertIn("paused", self.card(count=9, tok=t2))
        self.assertIn("paused", self.card(tools=TOOLS + ",crm.send_message", tok=t2))
        self.assertIn("paused", self.b.handle(t2, {"verb": "batch", "what": "Import the leads again", "tools": TOOLS,
                                                    "count": 2}))  # no file

    def test_a_new_yes_ends_older_approvals_of_the_same_file_and_used_up_never_revives(self):
        r = self.card(count=2)
        self.answer(r["paused"]["ask_id"])
        k1 = next(iter(self.jobs()))
        r2 = self.card(count=6)                                            # more than approved: asks
        self.answer(r2["paused"]["ask_id"])
        st = own.state(self.a)["batches"]
        k2 = next(k for k in st if k != k1)
        self.assertEqual(st[k1].get("superseded_by"), k2)
        self.assertFalse(own.batch_alive(self.a, st[k1]))
        self.assertEqual([b["state"] for b in one.app_state(self.a)["batches"]], ["approved"])
        t2 = self.person("t2")
        self.assertTrue(self.card(count=6, tok=t2)["ok"])
        for i in range(6):
            self.assertTrue(self.b.handle(t2, {"verb": "run", "tool": "crm.create_contact",
                                               "input": {"email": f"q{i}@example.com"}})["ok"])
        t3 = self.person("t3")
        self.assertIn("paused", self.card(count=2, tok=t3))                # used up: the older one never revives
        self.assertEqual([b["state"] for b in one.app_state(self.a)["batches"]], ["done"])

    def test_job_lines_state_and_legacy_duplicates(self):
        r = self.card(count=3)
        self.answer(r["paused"]["ask_id"])
        with own.state_lock(self.a):                                       # a state file from 0.2.4-test.2: two live
            d = own.state(self.a)                                          # approvals of one file, the newer used
            k1 = next(iter(d["batches"]))
            b2 = dict(d["batches"][k1], at=time.time() + 1, one_used=3)
            d["batches"]["job:newer"] = b2
            own._wj(own._sd(self.a) / own.STATE, d)
        self.assertEqual(sorted(b["state"] for b in one.app_state(self.a)["batches"]), ["done", "replaced"])

    def test_the_run_after_a_yes_names_the_approved_work(self):
        import json as _json
        sys.path.insert(0, str(HERE.parents[1] / "core" / "turtle"))
        import activity
        import sense
        r = self.card(what="Import 103 leads from shared-table.xlsx", count=4)
        aid = r["paused"]["ask_id"]
        self.answer(aid)
        name = "2026-12-29T03-00-00Z_again_helper_abc.json"
        f = sense.requests_dir(self.a) / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(_json.dumps({"member": "helper", "kind": "again", "by": "turtle", "resume_after_yes": True,
                                  "why": "the person said yes to what you asked for: carry it out now"}))
        with own.state_lock(self.a):
            d = own.state(self.a)
            d["resume"][aid].update(state="queued", req=name)
            own._wj(own._sd(self.a) / own.STATE, d)
        k, line, what = activity.one(self.a, "helper", {"kind": "request", "ref": sense.REQ_REF + name}, None)[:3]
        self.assertEqual(line, "Carrying out what you approved: Import 103 leads from shared-table.xlsx")
        self.assertNotIn("Do what the owner asks", line)

    def test_a_newer_approval_never_widens_what_another_session_may_do(self):
        r = self.card(count=4)                                             # create-only, 4
        self.answer(r["paused"]["ask_id"])
        tw = one.issue_token(self.a, "t-wall", "helper")                   # a wall-only session on the same job
        with own.state_lock(self.a):
            d = own.state(self.a)
            d["batch_active"]["t-wall"] = next(iter(d["batches"]))
            own._wj(own._sd(self.a) / own.STATE, d)
        t2 = self.person("t2")
        r2 = self.card(count=20, tools=TOOLS + ",crm.send_message", tok=t2)   # adds sending: a card, yes
        self.answer(r2["paused"]["ask_id"])
        out = self.b.handle(tw, {"verb": "run", "tool": "crm.send_message", "input": {"to": "x@example.com"}})
        self.assertFalse(out.get("ok"), out)                               # never moved onto the wider job
        self.assertNotIn("t-wall", own.state(self.a)["batch_active"])
        self.assertTrue(self.b.handle(t2, {"verb": "run", "tool": "crm.send_message",
                                           "input": {"to": "y@example.com"}})["ok"])

    def test_a_running_session_goes_on_with_the_newer_approval_and_no_silent_shortfall(self):
        own.note_turn_reqs(self.a, "t1", ["t1_owner_input.json"], False)  # t1 serves the person's own request
        r = self.card(count=4)
        self.answer(r["paused"]["ask_id"])
        self.assertTrue(self.card(count=4)["ok"])                          # t1 runs on job 1
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": "a@example.com"})["ok"])
        t2 = self.person("t2")
        r2 = self.card(count=9, tok=t2)                                    # more: a card; the person says yes
        self.answer(r2["paused"]["ask_id"])
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": "b@example.com"})["ok"])
        for i in range(8):                                                 # 9 in the newer approval, 1 used by t1
            self.assertTrue(self.b.handle(t2, {"verb": "run", "tool": "crm.create_contact",
                                               "input": {"email": f"c{i}@example.com"}})["ok"])
        t3 = self.person("t3")                                             # none left: asking for 3 is a card
        self.assertIn("paused", self.card(count=3, tok=t3))

    def test_jobs_without_a_file_are_never_hidden_as_replaced(self):
        for what, turn in (("Import 3 leads", "t1"), ("Something else entirely", "t9")):
            tok = self.tok if turn == "t1" else one.issue_token(self.a, turn, "helper")
            r = self.b.handle(tok, {"verb": "batch", "what": what, "tools": TOOLS, "count": 2})
            self.answer(r["paused"]["ask_id"])
        self.assertEqual(sorted(b["state"] for b in one.app_state(self.a)["batches"]), ["approved", "approved"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
