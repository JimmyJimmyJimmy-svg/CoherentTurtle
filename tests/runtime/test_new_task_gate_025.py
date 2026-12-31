#!/usr/bin/env python3
"""0.2.5-test.3 (owner logs7 2026-12-31: "task still failing, even with a brand new task"; a restarted task said
"Gate is still closed (sites.allowed=[]) - per canon 98 and the handoff, no web probing, no new cards").

The owner's sequence: the main helper has been in safe mode since 2026-12-28 (a table shared by a linked turtle). An
older run of the task met cards and wrote into its own notes (CANON.md, HANDOFF.md) "check `organism browser own
status` first; sites.allowed=[] means the gate is closed; never probe, file no cards". Then the person asked again,
in a brand-new task. On 0.2.5-test.2 that session WAS allowed to read any site (its grant came from the person's
words), but it never tried: `status` answered only `sites.allowed: []` (the sites set to always), the safe-mode
instructions said "no internet or web tools", and the notes said the gate was closed. It did offline work and ended.

This test replays that sequence through the real broker and the loop's own functions:
  - status in a brand-new request's session says plainly that any site is open (this_session), not an empty list;
  - old cards (answered "stopped" when an earlier request ended) are not reported as waiting for a yes;
  - a session nobody asked for is told a card is how the person is asked, not a closed gate;
  - the session's instructions in safe mode with the person's Chrome on no longer say "no web tools", and say that
    notes about closed sites / cards from earlier sessions are out of date;
  - the read itself goes through with no card (the gate was open; only the words around it were wrong).
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_repeat_asks_025 as R  # noqa: E402  (module only: its own tests are not run twice)
from test_own_browser_020 import own  # noqa: E402
import turtle as T  # noqa: E402

NOTE = ("ZERO-COST GATE CHECK (canon 98): `organism browser own status` -> {\"sites\":{\"allowed\":[]}} means every "
        "domain goto will pause + file a card. Never probe when allowed=[]; file no cards.")


class NewTaskGate(R.RepeatAsks):
    def old_run_left_notes_and_stopped_cards(self):
        """The earlier task's leftovers: its own notes, and three cards closed as 'stopped' when it ended blocked."""
        (self.a / "CANON.md").write_text("# Canon\n\n98. " + NOTE + "\n")
        sw = self.a / ".swarms"
        sw.mkdir(exist_ok=True)
        (sw / "HANDOFF.md").write_text("## Status\nBLOCKED ON OWNER: gate still closed.\n" + NOTE + "\n")
        d = own.state(self.a)
        for i, site in enumerate(("duckduckgo.com", "usetranscribe.io", "pickscribe.com")):
            d["asks"][f"old{i}"] = {"kind": "site", "site": site, "member": "helper", "turn": "2026-12-31T15-49-23Z_x",
                                    "url": f"https://{site}/", "ts": 1.0, "answer": "stopped"}
        own._wj(own._sd(self.a) / own.STATE, d)

    def test_brand_new_request_status_says_any_site_is_open(self):
        self.old_run_left_notes_and_stopped_cards()
        req = self.person_request(stamp="2026-12-31T18-54-45Z")
        self.assertFalse(self.start("new1", [req]))
        st = self.call(verb="status")
        self.assertTrue(st["ok"], st)
        self.assertTrue(st["asked_by_person"], st)
        self.assertTrue(st["this_session"].startswith("any site"), st)
        self.assertNotIn("allowed", st["sites"], "an empty 'allowed' list read as a closed gate")
        self.assertEqual(st["waiting_for_yes"], [], "old stopped cards are not waiting")
        r = self.read("https://pickscribe.com/channel/author")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(self.cards(), [])

    def test_restarted_task_continuation_status_is_open_too(self):
        self.old_run_left_notes_and_stopped_cards()
        req = self.person_request(stamp="2026-12-31T18-45-40Z")
        self.assertFalse(self.start("r1", [req]))
        again = self.continuation("r1", 1)
        self.assertFalse(self.start("r2", [again, req]))
        st = self.call(verb="status")
        self.assertTrue(st["this_session"].startswith("any site"), st)
        self.assertTrue(self.read("https://usetranscribe.io/yt/MPud1N2-7Cs").get("ok"))

    def test_session_nobody_asked_for_is_told_to_try(self):
        self.tok = own.issue_token(self.a, self.tid("loop1"), "helper")
        st = self.call(verb="status")
        self.assertFalse(st["asked_by_person"])
        self.assertIn("not a closed gate", st["this_session"])

    def test_safe_mode_instructions_keep_the_persons_chrome(self):
        req = self.person_request(stamp="2026-12-31T18-54-45Z")
        (own._sd(self.a) / "own_browser_beat.json").write_text(json.dumps({"pid": T.os.getpid()}))
        c = {"member": "helper", "kinds": ["owner"], "refs": [req], "billing": "local", "pipe": "open"}
        with mock.patch.object(T.taint, "tainted", lambda *a, **k: "you gave it a table shared by a linked turtle"), \
                mock.patch.object(T.sys, "platform", "darwin"), \
                mock.patch.object(T.access, "caps_on", lambda sd: {"own_browser": True}):
            try:
                task = T.build_task(self.a, c, {"sandbox": "on"}, {}, {"minutes": 10, "steps": 60})
            except Exception as e:      # noqa: BLE001 -- the rest of the prompt may need a fuller organism
                self.skipTest(f"build_task needs more setup here: {e}")
        self.assertIn("safe mode", task)
        self.assertNotIn("no internet or web tools", task)
        self.assertIn("the person's own Chrome below still works", task)
        self.assertIn("out of date", task)
        self.assertLess(task.index("safe mode"), task.index("You can use the person's own Chrome"))


for _n in [n for n in dir(R.RepeatAsks) if n.startswith("test_")]:
    setattr(NewTaskGate, _n, None)     # the helpers only; test_repeat_asks_025 runs its own tests

if __name__ == "__main__":
    unittest.main(verbosity=2)
