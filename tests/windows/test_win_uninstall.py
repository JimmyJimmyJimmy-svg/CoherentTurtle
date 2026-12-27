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
              The junction is reported as NOT removed and the command exits 1 (review B1: non-zero when anything
              Turtle added could not be removed).
  Running     (Windows, review B1) with a real loop running (`organism turtle ensure`, detached as the app starts it)
              and a task process: uninstall stops both itself, then removes everything, and exits 0
  Before      (Windows, review m3/m4/M5) a folder's own Low label and a place's own no-read-up label from before
              Turtle are kept; a folder taken back keeps no Medium label; a recorded place no longer on the list is
              undone; a grant refused half-way left its record first, and %USERPROFILE%\\Turtle* is visited without one
  Journal     (Windows, review M3) a self-check killed half-way (its journal on disk, places closed): uninstall and
              the next turn's grants put the places back exactly as they were
"""
from __future__ import annotations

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
    def test_same_acl_only_ignores_the_ai_flag(self):
        # CI run 52043172071: Windows sets AI on a write; the entries and the protection flag still decide
        e = "(A;OICI;FA;;;SY)(A;OICIID;FA;;;BA)"
        self.assertTrue(U.same_acl("D:" + e, "D:AI" + e))
        self.assertFalse(U.same_acl("D:" + e, "D:PAI" + e))                       # protection changed
        self.assertFalse(U.same_acl("D:" + e, "D:AI" + e + f"(D;OICI;FA;;;{TURNS})"))  # an entry more
        self.assertFalse(U.same_acl("D:(A;;FA;;;SY)(A;;FR;;;BA)", "D:(A;;FR;;;BA)(A;;FA;;;SY)"))  # order counts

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

    def test_medium_label_and_record_sections(self):
        self.assertTrue(U.is_medium_label("S:(ML;OICI;NW;;;ME)"))
        self.assertTrue(U.is_medium_label("S:(ML;CIOI;NW;;;ME)"))
        self.assertFalse(U.is_medium_label("S:(ML;OICIID;NW;;;ME)"))              # inherited
        self.assertFalse(U.is_medium_label("S:(ML;OICI;NRNW;;;ME)"))              # a PRIVATE place's
        self.assertFalse(U.is_medium_label(""))
        rec = {MINE: {"c:\\a": [], "c:\\b": ["had_low"]}, LOST: {"c:\\b": [], "c:\\c": "junk"},
               "_private": {"c:\\p": ["had_label"], "c:\\q": []}, "_revoked": {"c:\\r": []},
               "not-a-sid": {"c:\\x": []}, "_other": 3}
        given, priv, rev = U.record_sections(rec)
        self.assertEqual(given, {"c:\\a": [], "c:\\b": ["had_low"], "c:\\c": []})   # never "not-a-sid"'s folders
        self.assertEqual(priv, {"c:\\p": ["had_label"], "c:\\q": []})
        self.assertEqual(rev, {"c:\\r": []})
        self.assertEqual(U.record_sections({"_private": [1], "_revoked": "x"}), ({}, {}, {}))

    def test_write_durable(self):
        d = Path(tempfile.mkdtemp())
        try:
            U.write_durable(d / "r.json", {"a": [1]})
            self.assertEqual(U.read_json(d / "r.json"), {"a": [1]})
            self.assertEqual([x.name for x in d.iterdir()], ["r.json"])          # no temporary file left
            (d / "bad.json").write_text("[1]")
            self.assertEqual(U.read_json(d / "bad.json"), {})
            self.assertEqual(U.read_json(d / "none.json"), {})
        finally:
            shutil.rmtree(d)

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


def long_path(p: Path) -> Path:
    """The path with Windows' 8.3 short names spelled out (the runner's TEMP is C:\\Users\\RUNNER~1\\...; Turtle's
    records hold real, long paths), without following any link (GetLongPathNameW)."""
    if not WIN:
        return Path(p)
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetLongPathNameW(str(p), buf, len(buf))
    return Path(buf.value) if 0 < n < len(buf) else Path(p)


def plain_home(prefix: str) -> Path:
    """An ordinary folder (tempfile.mkdtemp makes a 0o700 one: Turtle's private list on Windows, see test_win_turn),
    named by its long path (CI run 52041245317: RUNNER~1 against runneradmin)."""
    p = Path(tempfile.gettempdir()) / f"{prefix}{os.urandom(4).hex()}"
    p.mkdir()
    return long_path(p)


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
        # the junction: Turtle's entries on the folder its record names could not be removed (Turtle never acts
        # through a link): said, and the exit code is not 0 (review B1)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(len(res["not_removed"]), 1, res["not_removed"])
        self.assertIn(os.path.normcase(str(self.given3)), os.path.normcase(res["not_removed"][0]))
        # records keep paths normalised (lower case, as winundo._norm): Windows paths are case-insensitive
        self.assertIn(f"NOT removed: {self.given3}".lower(), r.stderr.lower())

        known = {turns, wj.turn_sid(o1), wj.turn_sid(o2), wj.turn_sid(o3)}
        for p in self.watch:
            for sid in known:
                # explicit entries: the test home lies in the runner's Temp, which a real turn earlier in this job may
                # have opened (r4: AppData\Local closed, Temp read-allowed); what it inherits from there is not this
                # uninstall's, and the equality with the state before (below) covers inherited entries
                self.assertFalse(wj.explicit_aces(p, sid), (str(p), sid))
            lab = wj.label_of(p)
            # Temp\Low and LocalLow carry Windows' own Low label from before Turtle (setUp, as on every PC): kept,
            # and the exact equality with the state before (below) proves it is the same label (CI run 52046243038)
            if U.label_kind(self.before[str(p)][1]) is None:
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
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)          # the junction still: said again
        self.assertIn("uninstall done", r.stdout)
        self.assertIn("1 could not be removed", r.stdout)
        # records keep paths normalised (lower case, as winundo._norm): Windows paths are case-insensitive
        self.assertIn(f"NOT removed: {self.given3}".lower(), r.stderr.lower())
        # once the junction is gone (the person removed it), nothing is left and the exit code is 0
        os.rmdir(self.given3)
        r = subprocess.run(organism(KIT) + ["turtle", "uninstall"], env=env, cwd=str(self.h), capture_output=True,
                           text=True, timeout=600, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("NOT removed", r.stderr)

    def env(self) -> dict:
        env = {**os.environ, "HOME": str(self.h), "USERPROFILE": str(self.h),
               "XDG_STATE_HOME": str(self.h / ".local" / "state"), "XDG_CONFIG_HOME": str(self.h / ".config"),
               "XDG_DATA_HOME": str(self.h / ".local" / "share"), "XDG_CACHE_HOME": str(self.h / ".cache"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "ORGANISM_MEMBER"):
            env.pop(k, None)
        return env

    def uninstall(self, *extra) -> subprocess.CompletedProcess:
        from launch import organism
        r = subprocess.run(organism(KIT) + ["turtle", "uninstall", *extra], env=self.env(), cwd=str(self.h),
                           capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        print(f"\nW9 uninstall {extra}: rc {r.returncode}\n" + r.stdout[-2000:] + r.stderr[-1500:], file=sys.stderr)
        return r

    def assert_all_back(self, oids=()):
        wj = self.wj
        known = {wj.turns_sid(), *(wj.turn_sid(o) for o in oids)}
        for p in self.watch:
            for sid in known:
                self.assertFalse(wj.explicit_aces(p, sid), (str(p), sid))
            self.assertEqual(self.state(p), self.before[str(p)], f"{p}: entries or label changed")

    def test_stops_a_running_loop_and_task(self):
        # review B1: the loop runs detached (`turtle ensure` starts it in its own process group, as the app does);
        # uninstall must stop it (and any task) itself, then remove everything, and exit 0
        from launch import organism
        import slot
        env = self.env()
        org = self.h / "Turtle"
        shutil.rmtree(org)
        r = subprocess.run(organism(KIT) + ["init", str(org), "--name", "Turtle", "--binder", "Do what is asked."],
                           env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        env["ORGANISM_ROOT"] = str(org)
        r = subprocess.run(organism(KIT) + ["turtle", "on", "--local"], env=env, cwd=str(org), capture_output=True,
                           text=True, timeout=300, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run(organism(KIT) + ["turtle", "ensure"], env=env, cwd=str(org), capture_output=True,
                           text=True, timeout=600, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        def held() -> list:
            return [d for d in self.base.iterdir() if slot.flock_held(d / "turtle" / "loop.lock")] \
                if self.base.is_dir() else []
        t0 = time.time()
        while time.time() - t0 < 120 and not held():
            time.sleep(0.5)
        self.assertTrue(held(), "the loop did not start: "
                        + ((org / "logs" / "turtle.log").read_text(errors="replace")[-2000:]
                           if (org / "logs" / "turtle.log").exists() else "no log"))
        oid = held()[0].name
        sd = self.base / oid / "turtle"
        # what a turn of it did (the loop has no model: nothing would grant on its own in this gate's time)
        self.wt._GRANTED.clear()
        self.wt.grants(self.wj, oid, org, KIT, [str(self.given)], home=self.h, state_dir=sd)
        self.assertTrue(self.wj.names_sid(self.docs, self.wj.turns_sid()))
        # a task: a process carrying the turn marker, in its own process group as a turn's runner is
        task = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True,
                                env={**env, "ORGANISM_TURN": f"{oid}/t-gate"}, stdin=subprocess.DEVNULL)
        try:
            r = self.uninstall()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("stopped Turtle first", r.stdout)
            self.assertFalse(slot.flock_held(sd / "loop.lock"), "the loop is still running")
            task.wait(30)                                  # ended by uninstall (TimeoutExpired fails the gate)
            self.assert_all_back([oid])
            self.assertFalse(self.wj.explicit_aces(org, self.wj.turn_sid(oid)))
            self.assertNotIn("LW", self.wj.label_of(org))
        finally:
            if task.poll() is None:
                task.kill()

    def test_before_turtle_kept_and_m5_record_first(self):
        wj, wt = self.wj, self.wt
        o = f"uninst-m3-{os.urandom(3).hex()}"
        own_low = self.h / "OwnLow"
        own_low.mkdir()
        wj.set_low_label(own_low)                        # the person's own Low label, before Turtle
        wj.set_private_label(self.ssh)                   # exactly Turtle's form, but there before Turtle
        own_ssh = wj.label_of(self.ssh)
        lowbefore = wj.label_of(own_low)
        sd = self.grant(o, self.root, [self.given, own_low])
        rec = json.loads((sd / wt.RECORD).read_text())
        self.assertIn("had_low", rec[wj.turn_sid(o)][wt._norm(os.path.realpath(own_low))])
        self.assertNotIn("had_low", rec[wj.turn_sid(o)][wt._norm(os.path.realpath(self.given))])
        self.assertIn("had_label", rec["_private"][wt._norm(os.path.realpath(self.ssh))])
        self.assertNotIn("had_label", rec["_private"][wt._norm(os.path.realpath(self.docs))])
        # the given folder is taken back: its explicit Medium label is recorded and removed by uninstall
        wt._GRANTED.clear()
        wt.grants(wj, o, self.root, KIT, [str(own_low)], home=self.h, state_dir=sd)
        self.assertIn(";;;ME)", wj.label_of(self.given))
        rec = json.loads((sd / wt.RECORD).read_text())
        self.assertIn(wt._norm(os.path.realpath(self.given)), rec["_revoked"])
        # a place closed earlier that is no longer on the list (an older build's list, a known folder moved): only
        # the record names it (review m4)
        moved = self.h / "MovedDocs"
        moved.mkdir()
        wj.add_ace(moved, wj.turns_sid(), "FA", deny=True)
        rec["_private"][wt._norm(os.path.realpath(moved))] = []
        (sd / wt.RECORD).write_text(json.dumps(rec))
        r = self.uninstall()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(wj.label_of(own_low), lowbefore)            # its own Low label: kept
        self.assertEqual(wj.label_of(self.ssh), own_ssh)             # its own no-read-up label: kept
        self.assertFalse(wj.explicit_aces(self.ssh, wj.turns_sid()))
        self.assertFalse(wj.explicit_aces(own_low, wj.turn_sid(o)))
        self.assertNotIn(";;;ME)", wj.label_of(self.given))          # the Medium label of a taken-back folder: gone
        self.assertEqual(self.state(self.given), self.before[str(self.given)])
        self.assertFalse(wj.explicit_aces(moved, wj.turns_sid()))    # recorded place: undone
        self.assertFalse((sd / wt.RECORD).exists())

        # M5: a grant refused while closing a PRIVATE place, after the organism's folder was opened: the record was
        # written first, so uninstall undoes the folder; a Turtle folder with no record (an older build) is visited too
        o2 = f"uninst-m5-{os.urandom(3).hex()}"
        sd2 = self.base / o2 / "turtle"
        sd2.mkdir(parents=True)
        real = wj.set_private_label
        def refuse(_p):
            raise OSError(5, "Access is denied")
        wj.set_private_label = refuse
        try:
            wt._GRANTED.clear()
            with self.assertRaises(PermissionError):
                wt.grants(wj, o2, self.root2, KIT, [], home=self.h, state_dir=sd2)
        finally:
            wj.set_private_label = real
        self.assertIn("LW", wj.label_of(self.root2))                 # changed before the refusal
        rec = json.loads((sd2 / wt.RECORD).read_text())
        self.assertIn(wt._norm(os.path.realpath(self.root2)), rec[wj.turn_sid(o2)])
        older = self.h / "Turtle-2"                                  # an older build's grant, record and state gone
        older.mkdir()
        lost = "S-1-9-7-7-7-7"
        wj.add_ace(older, lost, wj.MODIFY)
        wj.add_ace(older, wj.turns_sid(), "FA", deny=True, after=lost)
        wj.set_low_label(older)
        r = self.uninstall()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for d in (self.root2, older):
            self.assertNotIn("LW", wj.label_of(d), d)
            self.assertFalse(wj.explicit_aces(d, wj.turns_sid()), d)
        self.assertFalse(wj.explicit_aces(older, lost))
        self.assertFalse(wj.explicit_aces(self.root2, wj.turn_sid(o2)))

    def test_killed_selfcheck_journal(self):
        # review M3: the self-check writes its journal BEFORE it changes anything; killed half-way, its changes are
        # put back by uninstall, and by the next turn's grants
        wj, wt = self.wj, self.wt
        turns = wj.turns_sid()
        places = [self.docs, self.ssh, self.hist]
        def killed_check():
            j = {"turns": turns, "places": [[str(d), wj._dacl_sddl(str(d))[0], wj.label_of(d)] for d in places],
                 "reg_key": None, "reg_before": None, "cred": None, "base": str(self.h / "sc-base"), "appdata": None}
            self.base.mkdir(parents=True, exist_ok=True)
            U.write_durable(U.journal_path(self.base), j)
            (self.h / "sc-base").mkdir(exist_ok=True)
            for d in places:                                      # what its grants did before it was killed
                wj.add_ace(d, turns, "FA", inherit=os.path.isdir(d), deny=True)
            wj.set_private_label(self.ssh)
            wj.set_private_label(self.hist)
        killed_check()
        self.assertTrue(wj.explicit_aces(self.docs, turns))
        r = self.uninstall()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(U.journal_path(self.base).exists())
        self.assertFalse((self.h / "sc-base").exists())
        self.assert_all_back()
        # the next turn's grants (the loop start) put a left journal back before it closes the places itself
        killed_check()
        o = f"uninst-j-{os.urandom(3).hex()}"
        sd = self.grant(o, self.root, [])
        self.assertFalse(U.journal_path(self.base).exists())
        self.assertTrue(wj.explicit_aces(self.docs, turns))           # closed again, now by the turn itself
        r = self.uninstall()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assert_all_back([o])


if __name__ == "__main__":
    unittest.main()
