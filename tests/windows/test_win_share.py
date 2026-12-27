"""seedling_win.py item 10 on Windows: files can be deleted and replaced while open, os.rename replaces, as on POSIX.

Run with the toolkit's pinned Windows Python (tests/windows/fetch_tools.py); skips on other systems.
"""
from __future__ import annotations

import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinShare(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_layer(self):
        import builtins
        self.assertEqual(builtins.open.__module__, "seedling_win")
        self.assertIs(io.open, builtins.open)

    def test_unlink_while_open_and_held_lock(self):
        import fcntl
        p = self.d / ".lock"
        with open(p, "a") as lk:                          # mesh Store: lock file held, then 'leave' removes it
            fcntl.flock(lk, fcntl.LOCK_EX)
            p.unlink()
            self.assertFalse(p.exists())
            fcntl.flock(lk, fcntl.LOCK_UN)
        q = self.d / "log"
        q.write_text("one\n")
        with open(q) as r:
            os.unlink(q)
            self.assertEqual(r.read(), "one\n")           # the reader keeps its file
        q.write_text("again")                              # the name is free at once (POSIX delete)
        self.assertEqual(q.read_text(), "again")

    def test_pwrite_pread_at_offset_keep_position(self):
        p = self.d / "item.part"                          # core/mesh/share.py writes pieces out of order (W7)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            self.assertEqual(os.pwrite(fd, b"BBBB", 4), 4)
            self.assertEqual(os.lseek(fd, 0, os.SEEK_CUR), 0)
            self.assertEqual(os.pwrite(fd, b"AAAA", 0), 4)
            self.assertEqual(os.pwrite(fd, b"\n\x1a", 8), 2)   # bytes, not text: no CRLF, Ctrl-Z kept
        finally:
            os.close(fd)
        self.assertEqual(p.read_bytes(), b"AAAABBBB\n\x1a")
        fd = os.open(p, os.O_RDONLY)
        try:
            os.lseek(fd, 2, os.SEEK_SET)
            self.assertEqual(os.pread(fd, 4, 3), b"ABBB")
            self.assertEqual(os.lseek(fd, 0, os.SEEK_CUR), 2)
        finally:
            os.close(fd)
        fd = os.open(p, os.O_WRONLY)
        try:
            with self.assertRaises(OSError):
                os.pwrite(fd, b"x", -1)
        finally:
            os.close(fd)

    def test_replace_while_target_open(self):
        dst = self.d / "state.json"
        dst.write_text("old")
        tmp = self.d / "state.json.tmp"
        tmp.write_text("new")
        with open(dst) as reader:
            os.replace(tmp, dst)
            self.assertEqual(reader.read(), "old")
        self.assertEqual(dst.read_text(), "new")
        self.assertFalse(tmp.exists())

    def test_rename_replaces_like_posix(self):
        a, b = self.d / "a", self.d / "b"
        a.write_text("A")
        b.write_text("B")
        os.rename(a, b)
        self.assertEqual(b.read_text(), "A")
        self.assertFalse(a.exists())
        Path(self.d, "c").write_text("C")
        Path(self.d, "c").rename(self.d / "b")             # pathlib uses os.rename
        self.assertEqual(b.read_text(), "C")
        ro = self.d / "ro"
        ro.write_text("R")
        os.chmod(b, 0o444)
        os.replace(ro, b)                                  # POSIX: the target's own mode does not matter
        self.assertEqual(b.read_text(), "R")

    def test_rename_folders_and_errors(self):
        x = self.d / "x"
        x.mkdir()
        (x / "f").write_text("f")
        os.rename(x, self.d / "y")
        self.assertEqual((self.d / "y" / "f").read_text(), "f")
        (self.d / "z").mkdir()
        (self.d / "z" / "g").write_text("g")
        with self.assertRaises(OSError):
            os.rename(self.d / "y", self.d / "z")          # a non-empty folder is never replaced
        with self.assertRaises(FileNotFoundError):
            os.rename(self.d / "missing", self.d / "w")
        with self.assertRaises(OSError) as c:
            os.rename(self.d / "y" / "f", os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "nope", "f"))
        self.assertIn(c.exception.errno, (errno.ENOENT, errno.EXDEV, errno.EACCES))

    def test_rename_moves_the_link_not_its_target(self):
        t = self.d / "target"
        t.write_text("t")
        try:
            os.symlink(t, self.d / "lnk")
        except OSError:
            self.skipTest("symlinks need developer mode or admin")
        os.rename(self.d / "lnk", self.d / "lnk2")
        self.assertTrue(os.path.islink(self.d / "lnk2"))
        self.assertEqual(t.read_text(), "t")
        self.assertEqual(os.readlink(self.d / "lnk2"), str(t))            # item 12: as written, no \\?\ prefix
        self.assertEqual(os.readlink(os.fsencode(self.d / "lnk2")), os.fsencode(t))
        os.symlink("rel.txt", self.d / "rel")
        self.assertEqual(os.readlink(self.d / "rel"), "rel.txt")
        import seedling_win                                                # review r2 m7: plain only when it
        for odd in ("D:\\x\\a.", "D:\\x\\b ", "D:\\con", "D:\\x\\nul.txt", "D:\\COM1", "D:\\" + "x" * 300):
            self.assertFalse(seedling_win._plain_ok(odd), odd)               # names the same thing
        for fine in ("D:\\x\\a.txt", "\\\\server\\share\\f", "C:\\Users\\conrad", "D:\\x\\.git"):
            self.assertTrue(seedling_win._plain_ok(fine), fine)

    def test_open_still_behaves(self):
        with self.assertRaises(IsADirectoryError):
            open(self.d)
        with self.assertRaises(FileNotFoundError):
            open(self.d / "none")
        with self.assertRaises(FileExistsError):
            (self.d / "e").write_text("1")
            open(self.d / "e", "x")
        with open(os.devnull, "w") as n:                   # devices open as before
            n.write("x")
        r = subprocess.run([sys.executable, "-c", "print(1)"], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True)
        self.assertEqual(r.stdout.strip(), "1")
        p = self.d / "nl"
        with open(p, "w") as f:
            f.write("a\nb\n")
        self.assertEqual(p.read_bytes(), b"a\r\nb\r\n")    # text mode still translates (TextIOWrapper)
        with open(p, "rb") as f:
            self.assertEqual(f.read(), b"a\r\nb\r\n")
        with open(p, "ab") as f:
            f.write(b"c")
        self.assertTrue(p.read_bytes().endswith(b"c"))
        with open(p, "r+b") as f:
            f.seek(0)
            f.write(b"Z")
        self.assertEqual(p.read_bytes()[:1], b"Z")
        fd, name = tempfile.mkstemp()
        os.close(fd)
        with tempfile.NamedTemporaryFile(dir=self.d) as nt:
            nt.write(b"q")
            nt.flush()
            self.assertEqual(Path(nt.name).read_bytes(), b"q")
        os.unlink(name)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinWaitpid(unittest.TestCase):
    """seedling_win.py item 11."""

    def test_pid_based_nonblocking(self):
        p = subprocess.Popen([sys.executable, "-c", "import sys,time; time.sleep(1.5); sys.exit(3)"])
        try:
            self.assertEqual(os.waitpid(p.pid, os.WNOHANG), (0, 0))
            self.assertEqual(os.waitpid(p.pid, 0), (p.pid, 3 << 8))       # blocks until it ends
            self.assertEqual(os.waitstatus_to_exitcode(3 << 8), 3)
        finally:
            p.wait()
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)
        with self.assertRaises(ChildProcessError):
            os.waitpid(os.getppid(), os.WNOHANG)                            # alive, but not our child

    def test_unknown_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        pid = p.pid
        del p
        import gc
        gc.collect()
        try:
            r = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return
        self.assertEqual(r[0], pid)                                        # still held somewhere: reported exited


if __name__ == "__main__":
    unittest.main()
