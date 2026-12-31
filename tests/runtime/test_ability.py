#!/usr/bin/env python3
"""Turtle 0.1.7 M4: the opt-in ability card (core/mesh/mesh.py card/uncard, core/mesh/ability.py) and the turtle
recommendation rule.

Hermetic: temp mesh homes, a temp shared folder, no network, no model. Covers (privacy review conditions C1-C3):
off by default and nothing sent while off (ledger + the files actually written), its own consent line, signed and
bound to one link (tampered, foreign-key and replayed cards refused), expiry, withdrawal on Off, free/busy only on a
second yes, never to older turtles or while paused, and the recommendation rule (tools, room, ties to you, busy after
free, marked-down turtles not suggested).
  python3 tests/runtime/test_ability.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "mesh"), str(KIT / "lib")]
os.environ["TURTLE_APP_VERSION"] = "0.2.5-test.4"
import ed25519  # noqa: E402
import mesh  # noqa: E402
import ability as A  # noqa: E402

V = mesh.EXPLAIN_VERSION
FACTS = {"model": "medium", "ctx": 16384, "tools": ["browser"], "busy": True, "at": "2026-12-21T00:00:00Z"}


class Pair(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-ability-"))
        (self.w / "share").mkdir()
        self.share = str(self.w / "share")
        for who, name in (("a", "Alice"), ("b", "Bob")):
            with mesh.Store(self.w / who, create=True) as s:
                mesh.cmd_on(s, V, name)
        with mesh.Store(self.w / "a") as s:
            inv = mesh.cmd_invite(s, self.share, "")
        with mesh.Store(self.w / "b") as s:
            self.lb = mesh.cmd_join(s, inv["code"], self.share, "")["id"]
        self.la = inv["id"]
        self.sync("a")
        self.sync("b")
        self.sync("a")

    def tearDown(self):
        shutil.rmtree(self.w, ignore_errors=True)

    def sync(self, who):
        with mesh.Store(self.w / who) as s:
            return mesh.cmd_sync(s)

    def facts(self, who, f=FACTS):
        with mesh.Store(self.w / who) as s:
            A.refresh(s, dict(f))

    def card_on(self, who, presence=None):
        self.facts(who)
        with mesh.Store(self.w / who) as s:
            return mesh.cmd_ability_set(s, True, mesh.ABILITY_VERSION, presence)

    def link(self, who, lid):
        with mesh.Store(self.w / who) as s:
            return dict(s.links[lid])

    def rows(self, who, kind=None):
        rows, ok = mesh.ledger_rows(self.w / who)
        self.assertTrue(ok)
        return [r for r in rows if kind is None or r["kind"] == kind]

    def files_written(self, who, lid):
        box = Path(self.share) / "turtle-mesh" / self.link(who, lid)["tag"] / self.link(who, lid)["role"]
        return sorted(p.name for p in box.glob("*.msg"))


class CardConsent(Pair):
    def test_off_by_default_nothing_sent(self):
        self.facts("a")                       # facts known, but no yes: nothing goes out
        before = self.files_written("a", self.la)
        for _ in range(2):
            self.sync("a")
            self.sync("b")
        self.assertEqual(self.rows("a", "card"), [])
        self.assertNotIn("card", self.link("b", self.lb))
        self.assertEqual(self.files_written("a", self.la), before)        # mesh traffic check: no new file at all
        with mesh.Store(self.w / "a") as s:
            show = mesh.cmd_ability_show(s)
            self.assertFalse(show["on"])
            self.assertIsNone(show["card"])
            self.assertEqual(show["would_send"]["ctx"], 16384)          # the preview of what WOULD be sent
            self.assertEqual(show["would_send"]["avail"], "")           # presence needs its own yes

    def test_needs_its_own_agreement(self):
        with mesh.Store(self.w / "a") as s:
            self.assertRaises(mesh.Refused, mesh.cmd_ability_set, s, True, "")
            self.assertRaises(mesh.Refused, mesh.cmd_ability_set, s, True, V)          # the mesh text is not it
            self.assertFalse(mesh.ability_on(s))
        text = " ".join(mesh.ABILITY_LINES).lower()
        for must in ("model size", "browser", "never your files", "mac's name", "off any time"):
            self.assertIn(must, text)
        for jargon in ("binder", "coherence", "token", "hodge"):
            self.assertNotIn(jargon, text + mesh.PRESENCE_LINE.lower())

    def test_card_reaches_linked_turtle_with_only_declared_fields(self):
        self.card_on("a")
        self.sync("b")
        c = self.link("b", self.lb)["card"]
        self.assertEqual(set(c), {"model", "ctx", "tools", "avail", "until", "at"})
        self.assertEqual((c["model"], c["ctx"], c["tools"], c["avail"]), ("medium", 16384, ["browser"], ""))
        self.assertEqual([r["result"] for r in self.rows("b", "card")], ["accepted"])
        with mesh.Store(self.w / "b") as s:
            pub = next(l for l in mesh.cmd_status(s)["links"] if l["id"] == self.lb)
        self.assertEqual(pub["card"], {"model": "medium", "ctx": 16384, "tools": ["browser"], "avail": ""})
        # sent once; a second sync the same day sends nothing new
        n = len(self.rows("a", "card"))
        self.sync("a")
        self.assertEqual(len(self.rows("a", "card")), n)

    def test_presence_only_on_second_yes(self):
        self.card_on("a")
        self.sync("b")
        self.assertEqual(self.link("b", self.lb)["card"]["avail"], "")
        with mesh.Store(self.w / "a") as s:
            mesh.cmd_ability_set(s, True, mesh.ABILITY_VERSION, presence=True)
        self.sync("b")
        self.assertEqual(self.link("b", self.lb)["card"]["avail"], "busy")     # turning it on is sent at once

    def test_off_withdraws_and_expiry_drops(self):
        self.card_on("a")
        self.sync("b")
        self.assertIn("card", self.link("b", self.lb))
        with mesh.Store(self.w / "a") as s:
            mesh.cmd_ability_set(s, False)
        self.sync("b")
        self.assertNotIn("card", self.link("b", self.lb))
        self.assertEqual([r["result"] for r in self.rows("b", "uncard")], ["accepted"])
        # an old card that was never withdrawn (the sender went offline) is not shown after it expires
        with mesh.Store(self.w / "b") as s:
            s.links[self.lb]["card"] = {"model": "small", "ctx": 8192, "tools": [], "avail": "", "until": 5, "at": "x"}
            s.save()
            pub = next(l for l in mesh.cmd_status(s)["links"] if l["id"] == self.lb)
        self.assertNotIn("card", pub)

    def test_presence_change_alone_waits_15_minutes(self):
        self.card_on("a", presence=True)
        self.sync("b")
        n = len(self.rows("a", "card"))
        self.facts("a", dict(FACTS, busy=False))
        self.sync("a")
        self.assertEqual(len(self.rows("a", "card")), n)            # free/busy alone: not yet
        with mesh.Store(self.w / "a") as s:
            s.links[self.la]["card_sent"]["t"] -= mesh.PRESENCE_EVERY + 1
            s.save()
        self.sync("a")
        self.sync("b")
        self.assertEqual(self.link("b", self.lb)["card"]["avail"], "free")
        self.facts("a", dict(FACTS, busy=False, ctx=32768))          # a real change goes at once
        self.sync("a")
        self.sync("b")
        self.assertEqual(self.link("b", self.lb)["card"]["ctx"], 32768)

    def test_reads_cards(self):
        for v, want in (("0.1.6.1", False), ("0.1.7-test.3", False), ("0.1.7-test.4", True), ("0.1.7", True),
                        ("0.1.8-test.1", True), ("0.2.0", True), ("0.2.0-test.1", True), ("0.2", True), (None, False)):
            self.assertEqual(mesh.reads_cards(v), want, v)

    def test_off_allowed_while_paused(self):
        self.card_on("a")
        with mesh.Store(self.w / "a") as s:
            s.consent["paused"] = True
            s.save()
            self.assertFalse(mesh.cmd_ability_set(s, False)["on"])
            self.assertRaises(mesh.Refused, mesh.cmd_ability_set, s, True, mesh.ABILITY_VERSION)

    def test_not_to_older_turtles_or_while_paused(self):
        with mesh.Store(self.w / "a") as s:
            s.links[self.la]["version"] = "0.1.6.1"
            s.save()
        self.card_on("a")
        self.sync("a")
        self.assertEqual(self.rows("a", "card"), [])
        with mesh.Store(self.w / "a") as s:
            s.links[self.la]["version"] = "0.1.7"
            s.consent["paused"] = True
            s.save()
        self.sync("a")
        with mesh.Store(self.w / "a") as s:
            for lid in s.links:
                mesh.card_upkeep(s, lid)
        self.assertEqual(self.rows("a", "card"), [])


class CardIntegrity(Pair):
    def forge(self, seed: bytes, tag=None, **over):
        with mesh.Store(self.w / "a") as s:
            link = s.links[self.la]
            f = {"model": "large", "ctx": 131072, "tools": ["browser", "image"], "avail": "", "until": int(mesh.now()) + 3600}
            sig = ed25519.sign(seed, mesh.card_bytes(tag or link["tag"], f)).hex()
            f.update(over)
            mesh.send(s, self.la, "card", **f, sig=sig)

    def seed(self, who):
        return bytes.fromhex(json.loads((self.w / who / "identity.json").read_text())["seed"])

    def test_tampered_card_refused(self):
        self.forge(self.seed("a"), ctx=262144)            # signed for 128K, says 256K
        self.sync("b")
        self.assertNotIn("card", self.link("b", self.lb))

    def test_card_signed_by_another_key_refused(self):
        self.forge(os.urandom(32))
        self.sync("b")
        self.assertNotIn("card", self.link("b", self.lb))

    def test_card_bound_to_its_link(self):
        self.forge(self.seed("a"), tag="00" * 16)         # a card made for another link, replayed here
        self.sync("b")
        self.assertNotIn("card", self.link("b", self.lb))

    def test_genuine_card_accepted(self):
        self.forge(self.seed("a"))
        self.sync("b")
        self.assertEqual(self.link("b", self.lb)["card"]["ctx"], 131072)

    def test_out_of_date_and_bad_fields_refused(self):
        for over in ({"until": int(mesh.now()) - 1}, {"until": int(mesh.now()) + 30 * 86400}):
            with mesh.Store(self.w / "a") as s:
                link = s.links[self.la]
                f = {"model": "large", "ctx": 8192, "tools": [], "avail": "", **over}
                sig = ed25519.sign(self.seed("a"), mesh.card_bytes(link["tag"], f)).hex()
                mesh.send(s, self.la, "card", **f, sig=sig)
            self.sync("b")
            self.assertNotIn("card", self.link("b", self.lb))
        base = {"kind": "card", "at": 1, "model": "small", "ctx": 8192, "tools": [], "avail": "", "until": 9,
                "sig": "a" * 128}
        mesh.typed(dict(base))
        for bad in ({"model": "huge"}, {"ctx": 9000}, {"ctx": True}, {"tools": ["shell"]}, {"tools": "browser"},
                    {"tools": ["browser", "browser"]}, {"avail": "at home"}, {"until": "9"}, {"name": "x"},
                    {"path": "/Users/x"}):
            with self.assertRaises(mesh.Refused):
                mesh.typed({**base, **bad})


class Facts(unittest.TestCase):
    def test_size_class(self):
        for name, want in (("Qwen3.5 4B (Q4_K_M)", "small"), ("qwen3.5-9b", "medium"), ("Qwen3.5-35B-A3B", "large"),
                           ("Llama-3.1-8B-Instruct", "medium"), ("mystery", "unknown")):
            self.assertEqual(A.size_class(name), want, name)
        self.assertEqual(A.size_class("x.gguf", 2_700_000_000), "small")
        self.assertEqual(A.size_class("x.gguf", 20_000_000_000), "large")

    def test_ctx_bucket(self):
        self.assertEqual([A.ctx_bucket(n) for n in (0, 5000, 8192, 12000, 32768, 40000, 10**7, "x", None)],
                         [0, 4096, 8192, 8192, 32768, 32768, 262144, 0, 0])

    def test_words(self):
        self.assertEqual(A.card_words({"model": "small", "ctx": 8192, "tools": ["browser"], "avail": ""}),
                         "small model, reads about 8K at once, can use a browser")


class Recommend(unittest.TestCase):
    def parts(self, *specs):
        return [{"name": n, "needs": needs, "size": {"tokens": t, "single_file": False}} for n, needs, t in specs]

    def test_browser_part_goes_to_turtle_with_browser(self):
        r = A.recommend(self.parts(("ui", ["browser"], 1000)), {"ctx": 32768, "tools": []},
                        [{"id": "t1", "name": "Jimmy", "ctx": 8192, "tools": ["browser"]}])
        self.assertEqual(r[0]["to"], "t1")
        self.assertIn("browser", r[0]["why"])

    def test_big_part_goes_to_largest_context_ties_to_you(self):
        cs = [{"id": "t1", "name": "B", "ctx": 32768, "tools": []}, {"id": "t2", "name": "C", "ctx": 131072, "tools": []}]
        r = A.recommend(self.parts(("big", [], 30000)), {"ctx": 16384, "tools": []}, cs)
        self.assertEqual(r[0]["to"], "t2")
        r = A.recommend(self.parts(("x", [], 1000)), {"ctx": 32768, "tools": []},
                        [{"id": "t1", "name": "B", "ctx": 32768, "tools": []}])
        self.assertEqual(r[0]["to"], "you")

    def test_room_beats_size_and_busy_after_free(self):
        cs = [{"id": "t1", "name": "Busy", "ctx": 131072, "tools": [], "avail": "busy"},
              {"id": "t2", "name": "Free", "ctx": 32768, "tools": [], "avail": "free"}]
        r = A.recommend(self.parts(("x", [], 12000)), {"ctx": 8192, "tools": []}, cs)
        self.assertEqual(r[0]["to"], "t2")

    def test_nobody_qualifies_says_why(self):
        r = A.recommend(self.parts(("ui", ["browser"], 1000)), {"ctx": 8192, "tools": []},
                        [{"id": "t1", "name": "B", "ctx": 8192, "tools": []}])
        self.assertEqual(r[0]["to"], "you")
        self.assertIn("Settings", r[0]["why"])

    def test_too_big_for_everyone_goes_to_most_room_in_steps(self):
        r = A.recommend(self.parts(("huge", [], 10**6)), {"ctx": 8192, "tools": []},
                        [{"id": "t1", "name": "B", "ctx": 65536, "tools": []}])
        self.assertEqual(r[0]["to"], "t1")
        self.assertIn("smaller steps", r[0]["why"])

    def test_part_you_can_do_well_stays_with_you(self):
        cs = [{"id": "t1", "name": "Big", "ctx": 262144, "tools": ["browser", "image"]}]
        r = A.recommend(self.parts(("logic", [], 2000), ("ui", ["browser"], 2000), ("big", [], 9000)),
                        {"ctx": 16384, "tools": []}, cs)
        self.assertEqual([x["to"] for x in r], ["you", "t1", "t1"])

    def test_marked_down_not_suggested(self):
        cs = [{"id": "t1", "name": "Flaky", "ctx": 131072, "tools": ["browser"]}]
        r = A.recommend(self.parts(("ui", ["browser"], 1000)), {"ctx": 8192, "tools": []}, cs,
                        {"t1": {"ok": 1, "fail": 3}})
        self.assertEqual(r[0]["to"], "you")
        self.assertTrue(next(c for c in r[0]["choices"] if c["to"] == "t1")["marked_down"])
        r = A.recommend(self.parts(("ui", ["browser"], 1000)), {"ctx": 8192, "tools": []}, cs,
                        {"t1": {"ok": 2, "fail": 3}})                    # one more failure than success: still fine
        self.assertEqual(r[0]["to"], "t1")

    def test_bigger_model_breaks_room_ties_and_no_fit_prefers_room(self):
        cs = [{"id": "t1", "name": "S", "ctx": 65536, "tools": [], "model": "small"},
              {"id": "t2", "name": "L", "ctx": 65536, "tools": [], "model": "large"}]
        self.assertEqual(A.recommend(self.parts(("x", [], 9000)), {"ctx": 8192, "tools": []}, cs)[0]["to"], "t2")
        cs = [{"id": "t1", "name": "Free", "ctx": 16384, "tools": [], "avail": "free"},
              {"id": "t2", "name": "Busy", "ctx": 131072, "tools": [], "avail": "busy"}]
        self.assertEqual(A.recommend(self.parts(("x", [], 10**6)), {"ctx": 8192, "tools": []}, cs)[0]["to"], "t2")

    def test_reason_when_part_stays_with_you(self):
        r = A.recommend(self.parts(("ui", ["browser"], 1000)), {"ctx": 32768, "tools": ["browser"]},
                        [{"id": "t1", "name": "B", "ctx": 0, "tools": []}])
        self.assertEqual((r[0]["to"], r[0]["why"]), ("you", "your turtle has room for it and has a browser"))
        self.assertIsInstance(r[0]["why"], str)

    def test_unknown_own_context_keeps_parts_with_you(self):
        r = A.recommend(self.parts(("x", [], 2000)), {"ctx": 0, "tools": []},
                        [{"id": "t1", "name": "B", "ctx": 8192, "tools": []}])
        self.assertEqual(r[0]["to"], "you")

    def test_spreads_ties_between_contacts(self):
        cs = [{"id": "t1", "name": "B", "ctx": 65536, "tools": []}, {"id": "t2", "name": "C", "ctx": 65536, "tools": []}]
        r = A.recommend(self.parts(("a", [], 5000), ("b", [], 5000)), {"ctx": 8192, "tools": []}, cs)
        self.assertEqual({x["to"] for x in r}, {"t1", "t2"})

    def test_contacts_from_status_only_live_with_card(self):
        st = {"links": [{"id": "t1", "state": "live", "name": "A", "card": {"ctx": 8192, "tools": [], "avail": "", "model": "small"}},
                        {"id": "t2", "state": "paused", "name": "B", "card": {"ctx": 8192, "tools": [], "avail": "", "model": "small"}},
                        {"id": "t3", "state": "live", "name": "C"},
                        {"id": "jimmy", "state": "contact", "contact_only": True, "name": "Jimmy"}]}
        self.assertEqual([c["id"] for c in A.contacts_from_status(st)], ["t1"])


class Marks(unittest.TestCase):
    def test_outcomes_join_drafts(self):
        w = Path(tempfile.mkdtemp(prefix="test-marks-"))
        try:
            (w / "drafts").mkdir()
            (w / "drafts" / "d0000000001.json").write_text(json.dumps({"project": "p1", "sent_to": {"ui": "t1"}}))
            rows = [{"pid": "p1", "part": "ui", "owner": "fA"},
                    {"pid": "p1", "part": "ui", "ok": False, "fid": "fA"}, {"pid": "p1", "part": "ui", "ok": False, "fid": "fA"},
                    {"pid": "p1", "part": "ui", "owner": "fB"},       # A removed, B invited by hand: B is not that turtle
                    {"pid": "p1", "part": "ui", "ok": False, "fid": "fB"}, {"pid": "p1", "part": "ui", "ok": True, "fid": "fB"},
                    {"pid": "p1", "part": "logic", "ok": False, "fid": "fA"}, {"pid": "p2", "part": "ui", "ok": True, "fid": "fA"},
                    {"pid": "p1", "part": "ui", "ok": False}, "junk"]
            (w / "part_outcomes.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
            self.assertEqual(A.marks(w), {"t1": {"ok": 0, "fail": 2}})
            self.assertTrue(A.marked_down(A.marks(w)["t1"]))
        finally:
            shutil.rmtree(w, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
