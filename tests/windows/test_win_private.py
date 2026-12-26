"""lib/win/winacl.py + seedling_win.py item 8: private files and folders on Windows (POSIX 0o600 / 0o700).

The access-list reading (WinaclParse) is plain Python and runs on every OS. WinPrivate runs on Windows with the
toolkit's pinned Python (tests/windows/fetch_tools.py), whose seedling-win.pth loads the stand-ins.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib/win"))
import winacl  # noqa: E402

ME = "S-1-5-21-11-22-33-1001"


class WinaclParse(unittest.TestCase):
    def test_python_and_our_private_lists_are_private(self):
        self.assertTrue(winacl.private_sddl("O:" + ME + winacl.PRIVATE_FILE, ME))
        self.assertTrue(winacl.private_sddl("O:BA" + winacl.PRIVATE_DIR, ME))

    def test_inherited_owner_only_list_is_private(self):
        self.assertTrue(winacl.private_sddl(f"O:{ME}D:AI(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;FA;;;{ME})", ME))

    def test_anyone_else_makes_it_not_private(self):
        for who in ("BU", "AU", "WD", "AC", "S-1-15-2-1", "S-1-5-21-11-22-33-1002", "CO"):
            with self.subTest(who=who):
                self.assertFalse(winacl.private_sddl(f"O:{ME}D:(A;;FA;;;SY)(A;;0x1200a9;;;{who})", ME))

    def test_inherit_only_and_deny_entries_do_not_count(self):
        self.assertTrue(winacl.private_sddl(f"O:{ME}D:(A;OICIIO;GA;;;CO)(A;OICIIO;GR;;;BU)(A;;FA;;;OW)", ME))
        self.assertTrue(winacl.private_sddl(f"O:{ME}D:(D;;FA;;;WD)(A;;FA;;;OW)", ME))

    def test_no_list_or_conditional_or_unreadable_is_not_private(self):
        self.assertFalse(winacl.private_sddl(f"O:{ME}D:NO_ACCESS_CONTROL", ME))
        self.assertFalse(winacl.private_sddl(f"O:{ME}", ME))
        self.assertFalse(winacl.private_sddl(f"O:{ME}D:(XA;;FA;;;WD;(Member_of {{SID(BA)}}))(A;;FA;;;OW)", ME))
        self.assertFalse(winacl.private_sddl(f"O:{ME}D:(A;;FA)", ME))

    def test_an_object_another_account_owns_is_not_private_to_us(self):
        other = "S-1-5-21-11-22-33-1009"
        self.assertFalse(winacl.private_sddl(f"O:{other}D:P(A;;FA;;;SY)(A;;FA;;;{other})", ME))      # review r1 M3
        self.assertFalse(winacl.private_sddl(f"O:{other}" + winacl.PRIVATE_FILE, ME))                # OWNER RIGHTS = them
        self.assertTrue(winacl.private_sddl("O:SY" + winacl.PRIVATE_FILE, ME))
        self.assertTrue(winacl.private_sddl(f"O:{ME}D:(A;;FA;;;{ME})", ME))

    def test_builtin_administrator_alias(self):
        adm = "S-1-5-21-11-22-33-500"
        self.assertTrue(winacl.private_sddl("O:LAD:AI(A;ID;FA;;;SY)(A;ID;FA;;;LA)", adm))   # review r2 m6
        self.assertFalse(winacl.private_sddl("O:LAD:AI(A;ID;FA;;;SY)(A;ID;FA;;;LA)", ME))

    def test_empty_list_is_private(self):
        self.assertTrue(winacl.private_sddl(f"O:{ME}D:P", ME))

    def test_modes(self):
        for m, want in ((0o600, True), (0o700, True), (0o400, True), (0o640, False), (0o644, False), (0o777, False)):
            self.assertEqual(winacl.is_private_mode(m), want, oct(m))


def _icacls(*a):
    r = subprocess.run(["icacls", *a], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"icacls {a}: {r.stdout} {r.stderr}")


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinPrivate(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()                      # Python's own private folder
        self.pub = os.path.join(self.top, "pub")
        os.mkdir(self.pub)
        # a folder others may read (Users), like a shared folder: what is made inside inherits that
        _icacls(self.pub, "/grant", "*S-1-5-32-545:(OI)(CI)RX")

    def mode(self, p):
        return stat.S_IMODE(os.stat(p).st_mode)

    def sddl(self, p):
        return winacl.sddl_of_path(p)

    def test_layer_loaded(self):
        import seedling_win
        self.assertEqual(Path(seedling_win.__file__).resolve(), (KIT / "lib/win/seedling_win.py").resolve())
        self.assertEqual(os.stat.__module__, "seedling_win")
        self.assertEqual(os.chmod.__module__, "seedling_win")
        self.assertIsNotNone(winacl.ME)
        self.assertTrue(winacl.ME.startswith("S-1-5-"), winacl.ME)

    def test_public_folder_is_public(self):
        self.assertEqual(self.mode(self.pub), 0o777)
        p = os.path.join(self.pub, "a")
        Path(p).write_text("x")
        self.assertEqual(self.mode(p), 0o666)
        self.assertIn(";BU)", self.sddl(p))

    def test_open_0600_creates_private_in_public_folder(self):
        p = os.path.join(self.pub, "key")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b"secret\n")
            self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode), 0o600)
        finally:
            os.close(fd)
        self.assertEqual(self.mode(p), 0o600)
        s = self.sddl(p)
        self.assertRegex(s, r"D:P[A-Z]*\(")                 # protected: nothing inherited from the public folder
        aces = [f.split(";") for f in re.findall(r"\(([^()]*)\)", s.split("D:", 1)[1])]
        self.assertEqual({a[5] for a in aces if a[0] == "A"}, {"SY", "BA", "OW"}, s)
        # first entry: task turns denied (their token passes where Administrators pass; W4c-3)
        self.assertEqual((aces[0][0], aces[0][5]), ("D", winacl.TURNS_SID), s)
        self.assertEqual(Path(p).read_bytes(), b"secret\n")  # binary, readable by its owner

    def test_mkdir_0700_denies_task_turns(self):
        p = os.path.join(self.pub, "d700")
        os.mkdir(p, 0o700)
        s = self.sddl(p)
        self.assertEqual(self.mode(p), 0o700)
        self.assertIn(f"(D;OICI;FA;;;{winacl.TURNS_SID})", s)

    def test_open_0600_with_append_and_nofollow_is_private(self):
        for i, extra in enumerate((os.O_APPEND, os.O_NOFOLLOW, os.O_TRUNC)):
            p = os.path.join(self.pub, f"f{i}")
            os.close(os.open(p, os.O_WRONLY | os.O_CREAT | extra, 0o600))
            self.assertEqual(self.mode(p), 0o600, extra)

    def test_existing_file_keeps_its_list(self):
        p = os.path.join(self.pub, "old")
        Path(p).write_text("x")
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600))
        self.assertEqual(self.mode(p), 0o666)              # POSIX: the mode applies only when the file is created

    def test_public_mode_stays_public(self):
        p = os.path.join(self.pub, "pub.txt")
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT, 0o644))
        self.assertEqual(self.mode(p), 0o666)

    def test_mkdir_private_modes(self):
        for m in (0o700, 0o500, 0o750):
            d = os.path.join(self.pub, f"d{m:o}")
            os.mkdir(d, m)
            self.assertEqual(self.mode(d), 0o700 if m != 0o750 else 0o777, oct(m))
        os.makedirs(os.path.join(self.pub, "x", "y"), mode=0o700)
        self.assertEqual(self.mode(os.path.join(self.pub, "x")), 0o777)
        self.assertEqual(self.mode(os.path.join(self.pub, "x", "y")), 0o700)

    def test_inside_private_folder_everything_is_private(self):
        d = os.path.join(self.pub, "state")
        os.mkdir(d, 0o700)
        Path(d, "log").write_text("x")
        self.assertEqual(self.mode(os.path.join(d, "log")), 0o600)
        self.assertEqual(self.mode(self.top), 0o700)        # tempfile.mkdtemp

    def test_chmod_both_ways(self):
        p = os.path.join(self.pub, "c")
        Path(p).write_text("x")
        os.chmod(p, 0o600)
        self.assertEqual(self.mode(p), 0o600)
        os.chmod(p, 0o644)
        self.assertEqual(self.mode(p), 0o666)
        self.assertIn(";BU)", self.sddl(p))                # the folder's entries are back
        os.chmod(p, 0o400)
        self.assertEqual(self.mode(p), 0o400)              # read-only and private
        os.chmod(p, 0o600)
        d = os.path.join(self.pub, "cd")
        os.mkdir(d)
        os.chmod(d, 0o700)
        self.assertEqual(self.mode(d), 0o700)
        Path(d, "new").write_text("x")                     # made later inside: inherits the private list
        self.assertEqual(self.mode(os.path.join(d, "new")), 0o600)
        Path(p).chmod(0o644)
        self.assertEqual(self.mode(p), 0o666)

    def test_chmod_folder_reaches_what_is_inside_and_moves_in(self):
        d = os.path.join(self.pub, "box")
        os.makedirs(os.path.join(d, "sub"))
        Path(d, "sub", "old").write_text("x")                 # inherits Users from the public folder
        self.assertEqual(self.mode(os.path.join(d, "sub", "old")), 0o666)
        os.chmod(d, 0o700)
        self.assertEqual(self.mode(os.path.join(d, "sub", "old")), 0o600)   # review r1 M2: not reachable by path
        self.assertEqual(self.mode(os.path.join(d, "sub")), 0o700)
        moved = os.path.join(self.pub, "outside")
        Path(moved).write_text("y")
        os.replace(moved, os.path.join(d, "in"))
        self.assertEqual(self.mode(os.path.join(d, "in")), 0o600)           # took the private folder's list
        back = os.path.join(self.pub, "back")
        os.rename(os.path.join(d, "in"), back)                               # leaving keeps it private (POSIX too)
        self.assertEqual(self.mode(back), 0o600)

    def test_moving_a_link_in_never_touches_its_target(self):
        d = os.path.join(self.pub, "priv")
        os.mkdir(d, 0o700)
        t = os.path.join(self.pub, "target.txt")
        Path(t).write_text("t")
        before = self.sddl(t)
        try:
            os.symlink(t, os.path.join(self.pub, "lnk"))
        except OSError:
            self.skipTest("symlinks need developer mode or admin")
        os.replace(os.path.join(self.pub, "lnk"), os.path.join(d, "lnk"))       # review r2 M1
        self.assertEqual(self.sddl(t), before)
        self.assertEqual(self.mode(t), 0o666)

    def test_chmod_private_twice_keeps_it(self):
        d = os.path.join(self.pub, "twice")
        os.mkdir(d)
        os.chmod(d, 0o700)
        s1 = self.sddl(d)
        os.chmod(d, 0o700)                                                       # review r2 M2: no rewrite
        self.assertEqual(self.sddl(d), s1)
        self.assertEqual(self.mode(d), 0o700)

    def test_pathlib_and_tempfile(self):
        p = Path(self.pub, "t")
        p.touch(mode=0o600)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        fd, name = tempfile.mkstemp(dir=self.pub)
        os.close(fd)
        self.assertEqual(self.mode(name), 0o600)
        self.assertEqual(stat.S_IMODE(os.lstat(name).st_mode), 0o600)

    def test_stat_keeps_every_other_field(self):
        p = os.path.join(self.pub, "s")
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600))
        a, b = os.stat(p), os.stat(p, follow_symlinks=False)
        import nt
        raw = nt.stat(p)
        self.assertEqual(stat.S_IMODE(raw.st_mode), 0o666)   # what Python alone says
        for st in (a, b):
            for k in ("st_size", "st_mtime_ns", "st_ino", "st_dev", "st_file_attributes", "st_mtime", "st_nlink"):
                self.assertEqual(getattr(st, k), getattr(raw, k), k)
            self.assertEqual(stat.S_IFMT(st.st_mode), stat.S_IFMT(raw.st_mode))

    def test_runtime_privacy_check_sees_private_state(self):
        d = os.path.join(self.pub, "rt")
        os.mkdir(d, 0o700)
        self.assertFalse(Path(d).stat().st_mode & 0o077)       # runtime.py refuses a state folder with these bits
        self.assertTrue(Path(self.pub).stat().st_mode & 0o077)


if __name__ == "__main__":
    unittest.main()
