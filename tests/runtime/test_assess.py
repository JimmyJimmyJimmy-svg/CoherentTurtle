#!/usr/bin/env python3
"""assess.py (0.1.8 E1/E2 shared core): done needs evidence per requirement, judged by a different session."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "runtime"))
sys.path.insert(0, str(KIT / "lib"))
import assess as A  # noqa: E402


class Assess(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name) / "a"
        os.environ.update(ASSESS_TEST_MODE="1", ASSESS_SESSION_FOR_TESTS="builder")
        os.environ.pop("ORGANISM_TURN", None)
        import organism_common as oc
        for k in oc.SESSION_MARKERS:                  # tests run as the owner's shell (a dev session sets these)
            os.environ.pop(k, None)
        A.new(self.d, "the page", [A.parse_req("r1|the title says Shop|dom"),
                                   A.parse_req("r2|the hero picture shows a shop|visual"),
                                   A.parse_req("r3|the button is visible and reads Buy|both")])
        self.png = Path(self.td.name) / "shot.png"
        self.png.write_bytes(b"\x89PNG fake")

    def tearDown(self):
        self.td.cleanup()

    def as_(self, who):
        os.environ["ASSESS_SESSION_FOR_TESTS"] = who

    def test_no_evidence_is_not_done(self):
        j = A.judge(self.d)
        self.assertFalse(j["done"])
        self.assertEqual(len(j["open"]), 3)

    def test_dom_requirement_needs_only_passing_checks(self):
        A.add(self.d, "r1", "dom", "document.title == 'Shop'", ok=True, tool="browser-assess")
        self.assertEqual(A.judge(self.d)["per_req"]["r1"], "pass")
        A.add(self.d, "r1", "dom", "h1 text == 'Shop'", ok=False, tool="browser-assess")
        self.assertIn("a check failed", A.judge(self.d)["open"][0])

    def test_full_pass_needs_a_different_session(self):
        A.add(self.d, "r1", "dom", "title Shop", ok=True, tool="browser-assess")
        e2 = A.add(self.d, "r2", "screenshot", "hero at 1440", file=str(self.png))
        e3 = A.add(self.d, "r3", "dom", "button visible, text Buy", ok=True, tool="browser-assess")
        e4 = A.add(self.d, "r3", "screenshot", "button crop", file=str(self.png))
        v = {"per_req": [{"req": "r2", "pass": True, "evidence": [e2["id"]], "why": "a shop front"},
                         {"req": "r3", "pass": True, "evidence": [e4["id"]], "why": "reads Buy"}]}
        with self.assertRaises(A.Refused):
            A.verdict(self.d, v)                      # the builder can't judge its own evidence
        self.as_("checker")
        A.verdict(self.d, v)
        self.assertTrue(A.judge(self.d)["done"], A.judge(self.d))

    def test_both_needs_a_machine_check_too(self):
        e = A.add(self.d, "r3", "screenshot", "crop", file=str(self.png))
        self.as_("checker")
        A.verdict(self.d, {"per_req": [{"req": "r3", "pass": True, "evidence": [e["id"]], "why": "ok"}]})
        self.assertIn("machine check", " ".join(A.judge(self.d)["open"]))

    def test_changed_file_after_verdict_and_wrong_citations(self):
        e = A.add(self.d, "r2", "screenshot", "hero", file=str(self.png))
        e1 = A.add(self.d, "r1", "dom", "t", ok=True, tool="browser-assess")
        self.as_("checker")
        with self.assertRaises(A.Refused):
            A.verdict(self.d, {"per_req": [{"req": "r2", "pass": True, "evidence": [e1["id"]], "why": "x"}]})
        with self.assertRaises(A.Refused):
            A.verdict(self.d, {"per_req": [{"req": "r2", "pass": True, "evidence": [], "why": "x"}]})
        A.verdict(self.d, {"per_req": [{"req": "r2", "pass": True, "evidence": [e["id"]], "why": "x"}]})
        self.assertEqual(A.judge(self.d)["per_req"]["r2"], "pass")
        (self.d / e["path"]).write_bytes(b"other")
        self.assertIn("changed after", " ".join(A.judge(self.d)["open"]))

    def test_evidence_added_by_the_checker_voids_its_verdict(self):
        e = A.add(self.d, "r2", "screenshot", "hero", file=str(self.png))
        self.as_("checker")
        A.verdict(self.d, {"per_req": [{"req": "r2", "pass": True, "evidence": [e["id"]], "why": "x"}]})
        A.add(self.d, "r1", "dom", "t", ok=True, tool="browser-assess")
        self.assertIn("also gathered", A.judge(self.d)["open"][0])

    def test_m1_a_pass_by_hand_is_refused(self):
        with self.assertRaises(A.Refused):
            A.add(self.d, "r1", "dom", "trust me", ok=True)
        A.add(self.d, "r1", "dom", "trust me")
        self.assertIn("waiting for another session", A.judge(self.d)["open"][0])
        ev = json.loads((self.d / "evidence.json").read_text())
        ev["items"][0].update(ok=True)                # a hand-edited pass without the tool mark is not a pass
        (self.d / "evidence.json").write_text(json.dumps(ev))
        self.assertEqual(A.judge(self.d)["per_req"]["r1"], "open")

    def test_m2_unstable_session_identity_is_refused(self):
        os.environ.pop("ASSESS_TEST_MODE")
        try:
            import app_review
            real = app_review.session_tag
            app_review.session_tag = lambda root=None: f"session {os.environ.get('ORGANISM_MEMBER', '?')}-{os.getppid()}"
            with self.assertRaises(A.Refused):
                A.who()
        finally:
            app_review.session_tag = real
            os.environ["ASSESS_TEST_MODE"] = "1"

    def test_links_and_outside_paths(self):
        e = A.add(self.d, "r2", "screenshot", "hero", file=str(self.png))
        self.as_("checker")
        A.verdict(self.d, {"per_req": [{"req": "r2", "pass": True, "evidence": [e["id"]], "why": "x"}]})
        ev = json.loads((self.d / "evidence.json").read_text())
        ev["items"][0]["path"] = str(self.png)
        (self.d / "evidence.json").write_text(json.dumps(ev))
        self.assertIn("not inside", " ".join(A.judge(self.d)["open"]))
        tmp = self.d / "evidence.json.tmp"
        outside = Path(self.td.name) / "victim"
        outside.write_text("keep")
        tmp.symlink_to(outside)
        self.as_("builder")
        A.add(self.d, "r1", "dom", "t", ok=True, tool="browser-assess")
        self.assertEqual(outside.read_text(), "keep")

    def test_test_identity_is_ignored_inside_a_turn(self):
        os.environ["ORGANISM_TURN"] = "m/t1"
        try:
            self.assertNotEqual(A.who(), "builder")
        except SystemExit:
            pass
        finally:
            os.environ.pop("ORGANISM_TURN", None)

    def test_cli(self):
        A.add(self.d, "r1", "dom", "title", ok=True, tool="browser-assess")
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "runtime" / "assess.py"), "check", str(self.d),
                            "--json"], capture_output=True, text=True, env={**os.environ}, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["per_req"]["r1"], "pass")
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "runtime" / "assess.py"), "add", str(self.d),
                            "--req", "nope", "--kind", "dom", "--fact", "x"], capture_output=True, text=True,
                           env={**os.environ}, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no requirement nope", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=1)
