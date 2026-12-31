#!/usr/bin/env python3
"""Turtle 0.1.7 M4: describe a project, Turtle plans it, you confirm (core/mesh/draft.py).

Hermetic: a temp organism folder, temp mesh and project homes, a temp shared folder; the planning request is written to
a file instead of the Turtle queue (DRAFT_ENQUEUE_TO) and the "model" is the test writing the plan file. Confirm runs
the real `organism mesh project ...` commands. Covers: the plan is read with the harness's own parser (plan_gate), the
validator's words, one automatic retry then needs_fix, the plan file is data (its checks are never run), suggestions
per part, the per-part list of what leaves the Mac, edits, confirm makes a valid project (one part per line, invites for
parts given to linked turtles, nothing made when a chosen turtle cannot take it), and the outcome record (C1).
  python3 tests/runtime/test_project_draft.py
"""
import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "mesh"), str(KIT / "lib")]
os.environ["TURTLE_APP_VERSION"] = "0.2.5-test.1"
import mesh  # noqa: E402
import project as P  # noqa: E402
import draft as D  # noqa: E402
import ability as A  # noqa: E402

GOOD = """Some words the model wrote first.
Name: Snake game
Purpose: A browser snake game with a high-score list.
## Plan
Shared core: docs/API.md
- logic: owns game/logic/**; the rules and their tests; check node game/logic/test.js
- ui: owns web/index.html, web/game.js; the page and the game loop; needs browser; check node --check web/game.js
- scores: owns server/; a tiny score server; check touch {pwn}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-draft-"))
        self.root = self.w / "org"
        (self.root / ".organism").mkdir(parents=True)
        (self.root / ".organism" / "organism.json").write_text(json.dumps({"run_mode": "turtle"}))
        (self.w / "share").mkdir()
        self.pwn = self.w / "PWNED"
        self.q = self.w / "queued.txt"
        self.env = {"ORGANISM_ROOT": str(self.root), "MESH_HOME": str(self.w / "mesh"), "DRAFT_ENQUEUE_TO": str(self.q)}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        with P.Home(P.home(), create=True) as h:
            P.cmd_on(h, P.EXPLAIN_VERSION, "Alice", None)
            D.drafts_dir(h)
            P.write_json(D.drafts_dir(h) / "me_facts.json", {"model": "small", "ctx": 8192, "tools": [],
                                                            "busy": False, "t": time.time() + 3600})

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)

    def home(self):
        return P.Home(P.home())

    def drafts(self):
        return D.Drafts()

    def new(self, carrier="folder"):
        with self.drafts() as h:
            return D.cmd_new(h, "A browser snake game with high scores", carrier,
                             str(self.w / "share") if carrier == "folder" else "")

    def write_plan(self, did, text, age=120):
        f = D.out_file(self.root, did)
        f.write_text(text)
        if age:
            t = time.time() - age
            os.utime(f, (t, t))

    def show(self, did):
        with self.drafts() as h:
            return D.cmd_show(h, did)


class Parse(unittest.TestCase):
    def test_good_plan(self):
        d, errs = D.parse_draft(GOOD.format(pwn="/tmp/x"))
        self.assertEqual(errs, [])
        self.assertEqual((d["name"], d["core"]), ("Snake game", ["docs/API.md"]))
        self.assertEqual([p["name"] for p in d["parts"]], ["logic", "ui", "scores"])
        self.assertEqual([p["folders"] for p in d["parts"]], [["game/logic/"], ["web/"], ["server/"]])
        ui = d["parts"][1]
        self.assertEqual((ui["needs"], ui["task"], ui["check"]),
                         (["browser"], "the page and the game loop", "node --check web/game.js"))
        self.assertGreater(ui["size"]["tokens"], 0)

    def test_validator_words(self):
        cases = {
            "Name: x\nPurpose: y\nnotes only": "no plan",
            "Name: x\nPurpose: y\n## Plan\nOne session: small": "no plan",
            "Name: x\nPurpose: y\n## Plan\n- a: owns index.html; t; check true": "is not a folder",
            "Name: x\nPurpose: y\n## Plan\n- a: owns a/; t; check true\n- b: owns a/b/; t; check true": "share a folder",
            "Name: x\nPurpose: y\n## Plan\n- a: owns a/; t": "no check",
            "Name: x\n## Plan\n- a: owns a/; t; check true": "what the project is for",
            "Purpose: y\n## Plan\n- a: owns a/; t; check true": "give the project a name",
            "Name: x\nPurpose: y\n## Plan\n" + "".join(f"- p{i}: owns p{i}/; t; check true\n" for i in range(6)):
                "at most 5",
        }
        for text, want in cases.items():
            _, errs = D.parse_draft(text)
            self.assertTrue(any(want in e for e in errs), (text, errs))

    def test_same_parser_as_the_harness(self):
        import plan_gate as PG
        self.assertIs(D.PG, PG)
        self.assertEqual(len(PG.parse(GOOD.format(pwn="x"))["parts"]), 3)


class Flow(Base):
    def test_new_queues_owner_request_with_description_and_file(self):
        r = self.new()
        self.assertEqual(r["status"], "planning")
        task = self.q.read_text()
        self.assertIn("A browser snake game with high scores", task)
        self.assertIn(str(D.out_file(self.root, r["id"])), task)
        self.assertIn("do not write it into your HANDOFF.md", task)
        with self.drafts() as h:
            self.assertRaises(D.Refused, D.cmd_new, h, "short", "folder", str(self.w / "share"))

    def test_needs_projects_on(self):
        shutil.rmtree(P.home())
        with self.drafts() as h:
            self.assertRaises(P.Refused, D.cmd_new, h, "A browser snake game with high scores", "internet")

    def test_ready_with_suggestions_and_leaves(self):
        did = self.new()["id"]
        self.assertEqual(self.show(did)["status"], "planning")
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        r = self.show(did)
        self.assertEqual(r["status"], "ready", r)
        for p in r["draft"]["parts"]:
            self.assertEqual(p["to"], "you")                  # no linked turtles with cards: everything is yours
            self.assertEqual(p["leaves"], [])
            self.assertIn("suggested", p)
        ui = r["draft"]["parts"][1]
        self.assertIn("Settings", ui["suggested"]["why"])      # needs a browser nobody has: says what to do
        self.assertFalse(self.pwn.exists())                    # the plan file is data: its checks never ran

    def test_invalid_plan_retried_once_then_needs_fix(self):
        did = self.new()["id"]
        self.q.unlink()
        self.write_plan(did, "Name: x\n## Plan\n- a: owns index.html; t; check true", age=5)
        self.assertEqual(self.show(did)["status"], "planning")          # young file: may still be written
        self.write_plan(did, GOOD.format(pwn=self.pwn).split("- ui")[0], age=5)
        self.assertEqual(self.show(did)["status"], "planning")          # a valid beginning is not taken early
        self.assertFalse(self.q.exists())
        self.write_plan(did, "Name: x\n## Plan\n- a: owns index.html; t; check true", age=120)
        r = self.show(did)
        self.assertEqual((r["status"], r["tries"]), ("planning", 1))
        self.assertIn("is not a folder", self.q.read_text())               # the exact words go back
        self.assertFalse(D.out_file(self.root, did).exists())
        self.write_plan(did, "Name: x\n## Plan\n- a: owns index.html; t; check true", age=120)
        r = self.show(did)
        self.assertEqual(r["status"], "needs_fix")
        self.assertTrue(r["errors"])
        with self.drafts() as h:
            self.assertEqual(D.cmd_retry(h, did)["status"], "planning")

    def test_confirm_makes_project_with_parts(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with self.drafts() as h:
            r = D.cmd_confirm(h, did, None, str(self.w / "share"))
        self.assertEqual(r["status"], "confirmed", r)
        with self.home() as h:
            sh = P.cmd_show(h, r["project"])
            m = P.Project(h, r["project"]).m
        self.assertEqual(sh["convener_text"]["name"], "Snake game")
        self.assertEqual([(d["name"], d["paths"]) for d in m["domains"]],
                         [("logic", ["game/logic/"]), ("ui", ["web/"]), ("scores", ["server/"])])
        self.assertTrue(all(d["owner"] == m["convener"] for d in m["domains"]))
        self.assertIn("Check: node --check web/game.js", next(d for d in m["domains"] if d["name"] == "ui")["charter"])
        self.assertTrue(P.check_manifest(m))
        self.assertFalse(self.pwn.exists())
        with self.drafts() as h:
            self.assertRaises(D.Refused, D.cmd_confirm, h, did, None, str(self.w / "share"))

    def test_edits_rename_remove(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        edits = {"name": "Snake", "parts": [
            {"name": "rules", "was": "logic", "folders": "game/", "task": "the rules", "check": "true", "to": "you"},
            {"name": "ui", "folders": ["web/"], "task": "the page", "check": "true", "needs": ["browser"]}]}
        with self.drafts() as h:
            r = D.cmd_confirm(h, did, edits, str(self.w / "share"))
        with self.home() as h:
            m = P.Project(h, r["project"]).m
        self.assertEqual([d["name"] for d in m["domains"]], ["rules", "ui"])
        self.assertEqual(m["name"], "Snake")
        self.assertEqual(r["invites"], [])

    def test_part_never_goes_to_a_turtle_not_offered(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        edits = {"parts": [{"name": "ui", "folders": ["web/"], "task": "the page", "check": "true", "to": "tSTRANGER"}]}
        with self.drafts() as h:
            with self.assertRaises(D.Refused) as e:
                D.cmd_confirm(h, did, edits, str(self.w / "share"))
        self.assertIn("can't go to that turtle", str(e.exception))
        with self.home() as h:
            self.assertEqual(P.cmd_list(h).get("projects", []), [])

    def test_edits_checked_again(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with self.drafts() as h:
            self.assertRaises(D.Refused, D.cmd_confirm, h, did,
                              {"parts": [{"name": "a", "folders": "x/", "task": "t", "check": "true"},
                                         {"name": "b", "folders": "x/y/", "task": "t", "check": "true"}]},
                              str(self.w / "share"))
        with self.home() as h:
            self.assertEqual(P.cmd_list(h).get("projects", []), [])          # nothing was made


class Hardening(Base):
    def test_hostile_plan_files_refused_not_read(self):
        # Windows: a FIFO cannot exist in a folder (named pipes live only under \\.\pipe\): that case cannot happen
        for make in ("link", "big") + (("fifo",) if hasattr(os, "mkfifo") else ()):
            did = self.new()["id"]
            f = D.out_file(self.root, did)
            if make == "link":
                f.symlink_to("/dev/zero")
            elif make == "big":
                f.write_text("Name: x\n" + "y" * (D.PLAN_FILE_MAX + 10))
            else:
                os.mkfifo(f)
            r = self.show(did)
            self.assertEqual(r["status"], "needs_fix", make)
            self.assertFalse(os.path.lexists(f), make)                        # set aside, never read whole

    def test_directory_at_plan_path(self):
        did = self.new()["id"]
        f = D.out_file(self.root, did)
        f.with_name(f.stem + ".refused.md").write_text("old")
        f.mkdir()
        self.assertEqual(self.show(did)["status"], "needs_fix")            # refused, no crash, moved aside
        self.assertFalse(f.exists())
        with self.drafts() as h:
            D.cmd_retry(h, did)
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.assertEqual(self.show(did)["status"], "ready")

    def test_turn_ended_without_plan_says_so(self):
        did = self.new()["id"]
        orig = D.planning_state
        try:
            D.planning_state = lambda root, d, since: "active"
            self.write_plan(did, GOOD.format(pwn=self.pwn), age=600)
            self.assertEqual(self.show(did)["status"], "planning")      # the turn is still working: not read yet
            D.out_file(self.root, did).unlink()
            D.planning_state = lambda root, d, since: "done"
            with self.drafts() as h:
                rec = D.load(h, did)
                rec["asked_at"] = time.time() - D.GRACE_S - 5
                D.save(h, rec)
            r = self.show(did)
            self.assertEqual((r["status"], r["errors"]), ("needs_fix", ["Turtle finished without writing a plan"]))
        finally:
            D.planning_state = orig

    def test_folder_names(self):
        for bad in ("~/x/", "web[1]/", ".git/", "a/../b/", "/abs/", "a/*/b/"):
            self.assertTrue(D._folders([bad])[1], bad)
        self.assertEqual(D._folders(["web/", "game/logic/**", "./docs/a.md", "my app/"])[0],
                         ["web/", "game/logic/", "docs/", "my app/"])

    def test_text_cleaned(self):
        d, _ = D.parse_draft("Name: x\nPurpose: y\n## Plan\n- a: owns a/; build \u202eevil\u200b; check true\n")
        self.assertNotIn("\u202e", d["parts"][0]["task"])

    def test_owner_description_not_in_shared_plan(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with self.drafts() as h:
            r = D.cmd_confirm(h, did, None, str(self.w / "share"))
        with self.home() as h:
            m = P.Project(h, r["project"]).m
        self.assertNotIn("high scores", m["plan"])            # the description stays on this Mac (C2 list)
        self.assertIn("- ui: owns web/", m["plan"])

    def test_needs_fix_needs_edits(self):
        did = self.new()["id"]
        self.q.unlink()
        for _ in range(2):
            self.write_plan(did, "Name: x\nPurpose: y\n## Plan\n- a: owns index.html; t; check true")
            self.show(did)
        with self.drafts() as h:
            self.assertEqual(D.load(h, did)["status"], "needs_fix")
            self.assertRaises(D.Refused, D.cmd_confirm, h, did, None, str(self.w / "share"))
            self.assertRaises(D.Refused, D.cmd_confirm, h, did,
                              {"parts": [{"name": "a", "folders": "index.html", "task": "t", "check": "true"}]},
                              str(self.w / "share"))                          # a bad folder is refused, not dropped
            r = D.cmd_confirm(h, did, {"parts": [{"name": "a", "folders": "app/", "task": "t", "check": "true"}]},
                              str(self.w / "share"))
        self.assertEqual(r["status"], "confirmed")

    def test_confirm_resumes_after_stopping_half_way(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        orig, calls = D._organism, []

        def flaky(*a, **k):
            calls.append(a)
            first = not any(c[:3] == a[:3] and c[5:6] == a[5:6] for c in calls[:-1])
            if a[:3] == ("mesh", "project", "new") and first:
                orig(*a, **k)                        # made, then the answer is cut off
                raise TimeoutError("slow disk")
            if a[:3] == ("mesh", "project", "domain") and a[5] == "ui" and first:
                orig(*a, **k)                        # the part is added, then the answer is cut off
                raise TimeoutError("slow disk")
            return orig(*a, **k)
        D._organism = flaky
        try:
            with self.drafts() as h:
                with self.assertRaises(D.Refused) as e:
                    D.cmd_confirm(h, did, None, str(self.w / "share"))
                self.assertIn("Confirm again", str(e.exception))
                self.assertEqual(D.load(h, did)["status"], "confirming")
                with self.assertRaises(D.Refused):
                    D.cmd_confirm(h, did, None, str(self.w / "share"))              # now the part's answer is cut
                self.assertRaises(D.Refused, D.cmd_drop, h, did)
                r = D.cmd_confirm(h, did, None, str(self.w / "share"))
        finally:
            D._organism = orig
        self.assertEqual(r["status"], "confirmed")
        with self.home() as h:
            self.assertEqual([d["name"] for d in P.Project(h, r["project"]).m["domains"]], ["logic", "ui", "scores"])
            self.assertEqual(len(P.cmd_list(h)["projects"]), 1)                  # one project, not two
        self.assertFalse(list(D.drafts_dir(P.Home(P.home())).glob("*.plan.txt")))

    def test_part_outcome_recorded_by_the_real_paths(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with self.drafts() as h:
            pid = D.cmd_confirm(h, did, None, str(self.w / "share"))["project"]
        with self.home() as h:
            p = P.Project(h, pid)
            me = h.fid()
            p.s.setdefault("deliverables", {})["dd1"] = {"state": "waiting for your accept", "domain": "ui",
                                                          "from_fid": me, "files": [], "seam": {}}
            p.save()
            P.cmd_accept(h, pid, "dd1", reject=True)
            # a delivery naming a part its sender does not own is refused and never counted against anyone (C1)
            p = P.Project(h, pid)
            p.s.setdefault("tickets_out", {})["tk1"] = {"to": "ui", "to_fid": me, "task": "x", "state": "sent"}
            P.take_deliverable(p, "f" * 32, {"domain": "ui", "files": [], "tid": "tk1", "did": "dd2", "conforms": False,
                                             "core_version": p.m["shared_core"]["version"]}, {"from": "x"})
            # the owner answering our ticket with a refused delivery (too big) is counted
            p.s["limits"]["deliverable_bytes"] = 1
            p.s["tickets_out"]["tk2"] = {"to": "ui", "to_fid": me, "task": "x", "state": "sent"}
            import base64
            P.take_deliverable(p, me, {"domain": "ui", "files": [{"path": "web/a.js", "b64": base64.b64encode(b"xx").decode()}],
                                       "tid": "tk2", "did": "dd3", "conforms": False,
                                       "core_version": p.m["shared_core"]["version"]}, {"from": "x"})
        rows = [json.loads(x) for x in (P.home() / "part_outcomes.jsonl").read_text().splitlines()]
        self.assertEqual([(r["part"], r["ok"], r["fid"]) for r in rows], [("ui", False, me), ("ui", False, me)])


class WithLinkedTurtle(Base):
    """A linked turtle (folder link) that shares a card with a browser: the ui part is suggested to it; confirm on a
    folder project returns the code to send by hand; on an internet project a link that can't take it stops confirm
    before anything is made."""

    def setUp(self):
        super().setUp()
        share = str(self.w / "share")
        with mesh.Store(self.w / "mesh", create=True) as s:
            mesh.cmd_on(s, mesh.EXPLAIN_VERSION, "Alice")
            inv = mesh.cmd_invite(s, share, "")
        with mesh.Store(self.w / "bob", create=True) as s:
            mesh.cmd_on(s, mesh.EXPLAIN_VERSION, "Bob")
            mesh.cmd_join(s, inv["code"], share, "")
            A.refresh(s, {"model": "large", "ctx": 65536, "tools": ["browser"], "busy": False})
        self.lid = inv["id"]
        for who in ("mesh", "bob", "mesh"):
            with mesh.Store(self.w / who) as s:
                mesh.cmd_sync(s)
        with mesh.Store(self.w / "bob") as s:
            mesh.cmd_ability_set(s, True, mesh.ABILITY_VERSION)
        with mesh.Store(self.w / "mesh") as s:
            mesh.cmd_sync(s)
            self.assertIn("card", s.links[self.lid])

    def test_suggested_and_code_for_folder_project(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        r = self.show(did)
        ui = r["draft"]["parts"][1]
        self.assertEqual((ui["to"], ui["to_name"]), (self.lid, "Bob"))
        self.assertEqual(ui["leaves"], D.LEAVES)                 # C2: what leaves, per part, before Confirm
        self.assertEqual(r["draft"]["leaves_if_sent"], D.LEAVES)   # the same list for any turtle the person picks
        self.assertIn("No files", ui["leaves_note"])
        self.assertEqual(r["draft"]["parts"][0]["leaves"], [])
        with self.drafts() as h:
            r = D.cmd_confirm(h, did, None, str(self.w / "share"))
        self.assertEqual(len(r["invites"]), 1)
        inv = r["invites"][0]
        self.assertTrue(inv["code"].startswith(P.CODE_PREFIX), inv)
        self.assertFalse(inv["sent"])
        with self.drafts() as h:
            rec = D.load(h, did)
            self.assertEqual(rec["sent_to"], {"ui": self.lid})
            # C1: a rejected delivery for that part is counted against that turtle, on this Mac only
            P.part_owner(h, rec["project"], "ui", "fBOB")        # what cmd_admit records when Bob is let in
            P.part_outcome(h, rec["project"], "ui", False, "fBOB")
            P.part_outcome(h, rec["project"], "ui", False, "fBOB")
            self.assertEqual(A.marks(h.root), {self.lid: {"ok": 0, "fail": 2}})
        did2 = self.new()["id"]
        self.write_plan(did2, GOOD.format(pwn=self.pwn))
        r2 = self.show(did2)
        self.assertEqual(r2["draft"]["parts"][1]["to"], "you")   # not suggested again after failing here

    def test_marked_down_choice_refused_at_confirm(self):
        did = self.new()["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.assertEqual(self.show(did)["draft"]["parts"][1]["to"], self.lid)
        with self.drafts() as h:                                   # after it was shown, Bob's parts failed here
            P.write_json(D.drafts_dir(h) / "dzzzzzzzzzz.json", {"project": "p9", "sent_to": {"ui": self.lid}})
        (P.home() / "part_outcomes.jsonl").write_text(
            json.dumps({"pid": "p9", "part": "ui", "owner": "fB"}) + "\n"
            + "\n".join(json.dumps({"pid": "p9", "part": "ui", "ok": False, "fid": "fB"}) for _ in range(2)) + "\n")
        with self.drafts() as h:
            with self.assertRaises(D.Refused) as e:
                D.cmd_confirm(h, did, None, str(self.w / "share"))
        self.assertIn("rejected or refused here", str(e.exception))

    def test_link_that_cannot_read_invitations_refused(self):
        with self.home() as h:
            P.cmd_net_on(h, P.NET_EXPLAIN_VERSION)
        did = self.new("internet")["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with mesh.Store(self.w / "mesh") as s:          # Bob's turtle turns out to be an old one
            s.links[self.lid]["version"] = "0.1.6.1"
            s.save()
        with self.drafts() as h:
            with self.assertRaises(D.Refused) as e:
                D.cmd_confirm(h, did, None)
        self.assertIn("older Turtle", str(e.exception))
        with self.home() as h:
            self.assertEqual(P.cmd_list(h)["projects"], [])

    def test_internet_confirm_refused_before_anything_is_made(self):
        with self.drafts() as h:
            self.assertRaises(P.Refused, D.cmd_new, h, "A browser snake game with high scores", "internet")
        with self.home() as h:
            P.cmd_net_on(h, P.NET_EXPLAIN_VERSION)
        did = self.new("internet")["id"]
        self.write_plan(did, GOOD.format(pwn=self.pwn))
        self.show(did)
        with mesh.Store(self.w / "mesh") as s:          # Bob's link is paused after the plan was suggested
            s.links[self.lid]["state"] = "blocked"
            s.save()
        with self.drafts() as h:
            with self.assertRaises(D.Refused) as e:
                D.cmd_confirm(h, did, None)
            self.assertIn("can't go to Bob: it is not offered any more", str(e.exception))
        with self.home() as h:
            self.assertEqual(P.cmd_list(h).get("projects", []), [])


class Cli(Base):
    def test_cli_round_trip(self):
        org = organism_cmd.organism(KIT)
        env = dict(os.environ)
        r = subprocess.run([*org, "mesh", "plan", "new", "--describe", "A small notes app with search",
                            "--folder", str(self.w / "share"), "--json"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        did = json.loads(r.stdout)["id"]
        r = subprocess.run([*org, "mesh", "plan", "show", "nope", "--json"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual((r.returncode, r.stderr.strip()), (2, "plan: no such draft"))
        r = subprocess.run([*org, "mesh", "plan", "list", "--json"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual([d["id"] for d in json.loads(r.stdout)["drafts"]], [did])
        r = subprocess.run([*org, "mesh", "ability", "show", "--json"], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["version"], mesh.ABILITY_VERSION)


if __name__ == "__main__":
    unittest.main(verbosity=1)
