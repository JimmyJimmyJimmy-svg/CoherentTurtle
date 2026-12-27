"""W9 gate: `organism turtle uninstall` on Windows removes every access entry and label Turtle added
(lib/win/winundo.py, core/turtle/turtle.py _win_uninstall), and nothing else.

  Plan        (every OS) the access-list editing rules on recorded SDDL: only explicit entries naming Turtle's SIDs,
              plus the exact allow + deny-every-turn pair grants() writes; other S-1-9 and inherited entries stay;
              labels only when exactly Turtle's
  Uninstall   (Windows) folders granted and PRIVATE places closed exactly as a turn does (core/turtle/winturn.py
              grants), for three organisms: one with its record, one whose state was deleted (its folder inside
              Documents is found by the pair), one whose given folder was replaced by a junction (never followed).
              Then the real command, as the installer's "Uninstall Coherent Turtle.cmd" runs it. Afterwards no
              Turtle SID and no Turtle label remain on any of them, the folders' other entries (including another
              program's S-1-9 entry) and labels are exactly as before, the junction's target is untouched, and the
              command said what it removed. Also (review r4) AppData\\Local's deny, the Programs and Temp allows,
              LocalLow and Temp\\Low's denies, a history file's label and the registry AppDataLow entry.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
WIN = os.name == "nt"
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "turtle")]
# lib/win holds Windows stand-ins of POSIX modules (fcntl): first on Windows, last elsewhere (pure tests only)
sys.path.insert(0, str(KIT / "lib" / "win")) if WIN else sys.path.append(str(KIT / "lib" / "win"))
import winundo as U  # noqa: E402
TURNS = "S-1-9-11-22-33-44"
MINE = "S-1-9-1-1-1-1"
LOST = "S-1-9-5-6-7-8"
OTHER = "S-1-9-100-200-300-400"


class Plan(unittest.TestCase):
    def test_given_folder_entries(self):
        sddl = (f"D:AI(A;OICI;0x1301bf;;;{MINE})(D;OICI;FA;;;{TURNS})(A;OICIID;FA;;;SY)"
                f"(A;OICIID;FA;;;BA)(A;OICIID;FA;;;S-1-5-21-1-2-3-1001)")
        new, removed, left = U.plan_dacl(sddl, {TURNS, MINE}, TURNS)
        self.assertEqual(new, "D:AI(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;FA;;;S-1-5-21-1-2-3-1001)")
        self.assertEqual(len(removed), 2)
        self.assertEqual(left, [])

    def test_private_place_and_foreign_entries(self):
        sddl = (f"D:PAI(D;OICI;FA;;;{TURNS})(A;OICI;FR;;;{OTHER})(A;OICI;FA;;;SY)(A;;FA;;;S-1-5-21-1-2-3-1001)"
                f"(D;OICIID;FA;;;{TURNS})")
        new, removed, left = U.plan_dacl(sddl, {TURNS}, TURNS)
        self.assertEqual(new, f"D:PAI(A;OICI;FR;;;{OTHER})(A;OICI;FA;;;SY)(A;;FA;;;S-1-5-21-1-2-3-1001)"
                              f"(D;OICIID;FA;;;{TURNS})")          # inherited: goes with its parent's, not here
        self.assertEqual(removed, [f"(D;OICI;FA;;;{TURNS})"])
        self.assertEqual(left, [f"(A;OICI;FR;;;{OTHER})"])         # another program's S-1-9 entry: reported only

    def test_lost_record_pair(self):
        # an organism whose state is gone: its allow is recognised only by Turtle's deny right after it
        sddl = f"D:AI(A;OICI;0x1301bf;;;{LOST})(D;OICI;FA;;;{TURNS})(A;OICI;FR;;;{OTHER})(A;OICIID;FA;;;SY)"
        new, removed, left = U.plan_dacl(sddl, {TURNS}, TURNS)
        self.assertEqual(new, f"D:AI(A;OICI;FR;;;{OTHER})(A;OICIID;FA;;;SY)")
        self.assertEqual(left, [f"(A;OICI;FR;;;{OTHER})"])
        # the same allow WITHOUT Turtle's deny after it is not Turtle's: left alone
        sddl = f"D:AI(A;OICI;0x1301bf;;;{LOST})(A;OICIID;FA;;;SY)(D;OICI;FA;;;{TURNS})"
        new, removed, left = U.plan_dacl(sddl, {TURNS}, TURNS)
        self.assertEqual(new, f"D:AI(A;OICI;0x1301bf;;;{LOST})(A;OICIID;FA;;;SY)")
        self.assertEqual(left, [f"(A;OICI;0x1301bf;;;{LOST})"])

    def test_nothing_to_do_and_unparsable(self):
        self.assertEqual(U.plan_dacl("D:AI(A;OICIID;FA;;;SY)", {TURNS}, TURNS), (None, [], []))
        self.assertEqual(U.plan_dacl("D:P", {TURNS}, TURNS), (None, [], []))
        with self.assertRaises(ValueError):
            U.plan_dacl(f"D:(D;;FA;;;{TURNS})junk", {TURNS}, TURNS)

    def test_labels(self):
        self.assertEqual(U.label_kind("S:(ML;OICI;NRNW;;;ME)"), "private")
        self.assertEqual(U.label_kind("S:(ML;CIOI;NWNR;;;ME)"), "private")        # any order Windows prints
        self.assertEqual(U.label_kind("S:(ML;OICI;0x3;;;ME)"), "private")
        self.assertEqual(U.label_kind("S:AI(ML;OICI;NW;;;LW)"), "low")
        self.assertIsNone(U.label_kind(""))
        self.assertIsNone(U.label_kind("S:(ML;OICIID;NRNW;;;ME)"))               # inherited: the parent's
        self.assertIsNone(U.label_kind("S:(ML;OICI;NW;;;ME)"))                   # plain Medium: not Turtle's mark
        self.assertIsNone(U.label_kind("S:(ML;;NW;;;LW)"))                       # not inheritable: not Turtle's
        self.assertIsNone(U.label_kind("S:(ML;OICI;NRNWNX;;;ME)"))
        self.assertIsNone(U.label_kind("S:(ML;OICI;NW;;;HI)"))
        self.assertEqual(U.label_kind("S:(ML;;NRNW;;;ME)"), "private")             # a file entry's (review r4 m4)
        self.assertIsNone(U.label_kind("S:(ML;;NR;;;ME)"))

    def test_subdirs_never_follow_links(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "a" / "b" / "c").mkdir(parents=True)
            (d / "x").mkdir()
            out, capped = U.subdirs(d, 2, 100)
            self.assertEqual(sorted(Path(p).relative_to(d).as_posix() for p in out), ["a", "a/b", "x"])
            self.assertFalse(capped)
            out, capped = U.subdirs(d, 2, 2)
            self.assertEqual((len(out), capped), (2, True))
            if not WIN:
                os.symlink(d / "a", d / "link")
                out, _c = U.subdirs(d, 1, 100)
                self.assertNotIn(str(d / "link"), out)
        finally:
            shutil.rmtree(d)


def plain_home(prefix: str) -> Path:
    """An ordinary folder (tempfile.mkdtemp makes a 0o700 one: Turtle's private list on Windows, see test_win_turn)."""
    p = Path(tempfile.gettempdir()) / f"{prefix}{os.urandom(4).hex()}"
    p.mkdir()
    return p


@unittest.skipUnless(WIN, "Windows only")
class Uninstall(unittest.TestCase):
    def setUp(self):
        import winjail
        import winturn
        self.wj, self.wt = winjail, winturn
        self.h = plain_home("w9-uninst-")
        self.base = self.h / ".local" / "state" / "organism"
        h = self.h
        self.docs, self.ssh = h / "Documents", h / ".ssh"
        self.docs.mkdir()
        (self.docs / "notes.txt").write_text("the person's own file")
        self.ssh.mkdir()
        (self.ssh / "inner").mkdir()
        self.key = self.ssh / "id_test"
        self.key.write_text("PRIVATE KEY")
        winjail._write_dacl(str(self.key), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)   # protected list
        (h / "AppData" / "Roaming" / "sometool").mkdir(parents=True)
        # review r4: AppData\Local closed except Programs and Temp, LocalLow and Temp\Low write-closed, a history file
        self.local = h / "AppData" / "Local"
        for d in ("SomeApp", "Programs/SomeTool", "Temp/Low", "Temp/x"):
            (self.local / d).mkdir(parents=True)
        (h / "AppData" / "LocalLow").mkdir()
        for d in (self.local / "Temp" / "Low", h / "AppData" / "LocalLow"):
            winjail.set_low_label(d)
        self.hist = h / ".bash_history"
        self.hist.write_text("history")
        winjail._write_dacl(str(self.hist), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)
        self.root, self.given, self.proj = h / "Turtle", h / "Given", self.docs / "proj"
        self.root2, self.proj2 = h / "Second", self.docs / "proj2"
        self.root3, self.given3, self.target = h / "Third", h / "Given3", h / "JunctionTarget"
        for d in (self.root, self.given, self.proj, self.root2, self.proj2, self.root3, self.given3, self.target):
            d.mkdir()
        # another program's S-1-9 entry on Documents: never Turtle's to remove
        winjail.add_ace(self.docs, OTHER, "FR")
        self.watch = [self.docs, self.docs / "notes.txt", self.ssh, self.ssh / "inner", self.key,
                      h / "AppData" / "Roaming", h / "AppData" / "Roaming" / "sometool", self.root, self.given,
                      self.proj, self.root2, self.proj2, self.root3, self.target, self.local,
                      self.local / "SomeApp", self.local / "Programs", self.local / "Programs" / "SomeTool",
                      self.local / "Temp", self.local / "Temp" / "x", self.local / "Temp" / "Low",
                      h / "AppData" / "LocalLow", self.hist]
        self.before = {str(p): self.state(p) for p in self.watch}

    def tearDown(self):
        shutil.rmtree(self.h, ignore_errors=True)

    def state(self, p) -> tuple:
        sddl = self.wj._dacl_sddl(str(p))[0]
        return (U.ACE.findall(sddl), self.wj.label_of(p))

    def grant(self, oid: str, root: Path, folders: list) -> Path:
        sd = self.base / oid / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        self.wt._GRANTED.clear()                 # each organism as its own loop process would
        self.wt.grants(self.wj, oid, root, KIT, [str(f) for f in folders], home=self.h, state_dir=sd)
        return sd

    def test_uninstall_removes_only_turtles(self):
        wj, wt = self.wj, self.wt
        o1, o2, o3 = (f"uninst-{n}-{os.urandom(3).hex()}" for n in (1, 2, 3))
        sd1 = self.grant(o1, self.root, [self.given, self.proj])
        sd2 = self.grant(o2, self.root2, [self.proj2])
        sd3 = self.grant(o3, self.root3, [self.given3])
        turns = wj.turns_sid()
        # what a turn's grants did (else the gate would prove nothing)
        self.assertTrue(wj.names_sid(self.docs, turns))
        self.assertIn("NR", wj.label_of(self.ssh))
        self.assertIn("NR", wj.label_of(self.key))                  # the label reached the protected key
        self.assertIn("NR", wj.label_of(self.hist))                 # a file entry's own label
        for d, kind in ((self.local, "D"), (self.local / "Programs", "A"), (self.local / "Temp", "A"),
                        (self.local / "Temp" / "Low", "D"), (self.h / "AppData" / "LocalLow", "D")):
            self.assertTrue([a for a in wj.explicit_aces(d, turns) if a.startswith(f"({kind};")], d)
        self.assertTrue(wj.names_sid(self.local / "SomeApp", turns))   # inherited from Local
        reg_closed = wj.names_sid(wt.REG_LOW, turns, wj.REGISTRY_KEY)
        self.assertTrue(wj.names_sid(self.given, wj.turn_sid(o1)))
        self.assertIn("LW", wj.label_of(self.proj))
        self.assertTrue(wj.names_sid(self.proj2, wj.turn_sid(o2)))
        self.assertTrue((sd1 / wt.RECORD).is_file())
        # organism 2's state is deleted: its folder inside Documents is found only by the allow + deny pair
        shutil.rmtree(self.base / o2)
        # organism 3's given folder is replaced by a junction to another folder: uninstall must not follow it
        self.given3.rename(self.h / "Given3-moved")
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.given3), str(self.target)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        from launch import organism
        env = {**os.environ, "HOME": str(self.h), "USERPROFILE": str(self.h),
               "XDG_STATE_HOME": str(self.h / ".local" / "state"), "XDG_CONFIG_HOME": str(self.h / ".config"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "ORGANISM_MEMBER"):
            env.pop(k, None)
        r = subprocess.run(organism(KIT) + ["turtle", "uninstall", "--json"], env=env, cwd=str(self.h),
                           capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        print("\nW9 uninstall: " + r.stdout[-3000:] + r.stderr[-1500:], file=sys.stderr)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)

        known = {turns, wj.turn_sid(o1), wj.turn_sid(o2), wj.turn_sid(o3)}
        for p in self.watch:
            for sid in known:
                # explicit entries: the test home lies in the runner's Temp, which a real turn earlier in this job may
                # have opened (r4: AppData\Local closed, Temp read-allowed); what it inherits from there is not this
                # uninstall's, and the equality with the state before (below) covers inherited entries
                self.assertFalse(wj.explicit_aces(p, sid), (str(p), sid))
            lab = wj.label_of(p)
            self.assertIsNone(U.label_kind(lab), (str(p), lab))
            self.assertNotIn("NR", lab, str(p))
            self.assertEqual(self.state(p), self.before[str(p)], f"{p}: entries or label changed")
        # the registry's AppDataLow: Turtle's entry gone, nothing else changed (other gates may have closed it before)
        if reg_closed:
            self.assertFalse(wj.explicit_aces(wt.REG_LOW, turns, wj.REGISTRY_KEY))
            self.assertTrue(any(x["path"].endswith("AppDataLow") for x in res["changed"]), res["changed"])
        # another program's S-1-9 entry: kept, and reported
        self.assertTrue(wj.names_sid(self.docs, OTHER))
        rdocs = os.path.normcase(os.path.realpath(self.docs))
        self.assertTrue(any(os.path.normcase(os.path.realpath(x["path"])) == rdocs for x in res["left"]), res["left"])
        # the junction: skipped and said; its target untouched (checked above); the record that names it is kept
        self.assertTrue(any(os.path.normcase(x["path"]) == os.path.normcase(str(self.given3))
                            and "link" in x["skipped"] for x in res["skipped"]), res["skipped"])
        self.assertTrue((sd3 / wt.RECORD).is_file())
        self.assertFalse((sd1 / wt.RECORD).exists())                # all its folders undone: record removed
        self.assertEqual(res["errors"], [])
        said = {os.path.normcase(x["path"]) for x in res["changed"]}
        for p in (self.docs, self.ssh, self.root, self.given, self.proj, self.proj2, self.local,
                  self.local / "Programs", self.local / "Temp", self.local / "Temp" / "Low",
                  self.h / "AppData" / "LocalLow", self.hist):
            self.assertIn(os.path.normcase(os.path.realpath(p)), {os.path.normcase(os.path.realpath(x))
                                                                    for x in said}, p)
        # the words a person reads
        r = subprocess.run(organism(KIT) + ["turtle", "uninstall"], env=env, cwd=str(self.h), capture_output=True,
                           text=True, timeout=600, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("uninstall done", r.stdout)

    def test_refused_while_a_loop_runs(self):
        o = f"uninst-busy-{os.urandom(3).hex()}"
        sd = self.grant(o, self.root, [])
        sys.path.insert(0, str(KIT / "lib"))
        import fcntl                                    # lib/win's fcntl on Windows (flock over LockFileEx)
        fh = open(sd / "loop.lock", "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            from launch import organism
            env = {**os.environ, "HOME": str(self.h), "USERPROFILE": str(self.h),
                   "XDG_STATE_HOME": str(self.h / ".local" / "state")}
            for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "ORGANISM_MEMBER"):
                env.pop(k, None)
            r = subprocess.run(organism(KIT) + ["turtle", "uninstall"], env=env, cwd=str(self.h),
                               capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("Quit Coherent Turtle", r.stderr)
            self.assertTrue(self.wj.names_sid(self.docs, self.wj.turns_sid()))     # nothing was removed
        finally:
            fh.close()


if __name__ == "__main__":
    unittest.main()
