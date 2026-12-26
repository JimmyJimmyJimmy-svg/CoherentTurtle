"""lib/win/winat.py + seedling_win.py item 9: dir_fd (openat and friends) on Windows, as the runtime's link-safe walks
use them (core/runtime/runtime.py open_dir / write_in / read_in / request inbox / app file serving).

Run with the toolkit's pinned Windows Python (tests/windows/fetch_tools.py); skips on other systems.
"""
from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]


def junction(link: str, target: str) -> None:
    r = subprocess.run(["cmd", "/c", "mklink", "/J", link, target], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(r.stdout + r.stderr)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinDirFd(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        self.fds = []

    def tearDown(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass

    def dfd(self, p, **kw):
        fd = os.open(p, self.DIR, **kw)
        self.fds.append(fd)
        return fd

    def test_layer(self):
        self.assertEqual(os.O_DIRECTORY, 0x20000000)
        for f in (os.open, os.mkdir, os.stat, os.lstat, os.unlink, os.remove, os.rmdir, os.rename, os.replace,
                  os.listdir):
            self.assertEqual(f.__module__, "seedling_win", f)

    def test_folder_descriptor_and_listdir(self):
        Path(self.d, "a.json").write_text("{}")
        Path(self.d, "Ünï 名").write_text("x")
        os.mkdir(os.path.join(self.d, "sub"))
        fd = self.dfd(self.d)
        self.assertTrue(stat.S_ISDIR(os.fstat(fd).st_mode))
        self.assertEqual(sorted(os.listdir(fd)), sorted(["a.json", "Ünï 名", "sub"]))
        self.assertEqual(sorted(os.listdir(fd)), sorted(os.listdir(self.d)))     # again: rescans from the start
        many = os.path.join(self.d, "sub")
        for i in range(3000):                                                    # more than one 64 KB buffer
            Path(many, f"file-with-a-longish-name-{i:05d}.txt").touch()
        self.assertEqual(len(os.listdir(self.dfd(many))), 3000)
        plain = os.open(self.d, os.O_RDONLY)                                     # POSIX open(dir, O_RDONLY)
        self.fds.append(plain)
        self.assertTrue(stat.S_ISDIR(os.fstat(plain).st_mode))

    def test_o_directory_on_a_file(self):
        f = os.path.join(self.d, "f")
        Path(f).write_text("x")
        with self.assertRaises(NotADirectoryError):
            os.open(f, self.DIR)
        with self.assertRaises(NotADirectoryError):
            os.open("f", self.DIR, dir_fd=self.dfd(self.d))

    def test_create_read_exclusive_private(self):
        fd = self.dfd(self.d)
        f = os.open("k", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        os.write(f, b"a\nb\n")
        os.close(f)
        self.assertEqual(Path(self.d, "k").read_bytes(), b"a\nb\n")
        with self.assertRaises(FileExistsError):
            os.open("k", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        pub = os.path.join(self.d, "pub")
        os.mkdir(pub)
        subprocess.run(["icacls", pub, "/grant", "*S-1-5-32-545:(OI)(CI)RX"], check=True, capture_output=True)
        pfd = self.dfd(pub)
        os.close(os.open("p", os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=pfd))
        os.close(os.open("q", os.O_WRONLY | os.O_CREAT, 0o644, dir_fd=pfd))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(pub, "p")).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(pub, "q")).st_mode), 0o666)
        r = os.open("k", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        self.assertEqual(os.read(r, 100), b"a\nb\n")
        os.close(r)

    def test_links_refused_never_followed(self):
        outside = tempfile.mkdtemp()
        Path(outside, "secret").write_text("s")
        junction(os.path.join(self.d, "j"), outside)
        fd = self.dfd(self.d)
        with self.assertRaises(OSError) as c:
            os.open("j", self.DIR, dir_fd=fd)
        self.assertEqual(c.exception.errno, errno.ELOOP)
        # stat without follow sees the link itself, as Python's lstat does
        self.assertEqual(stat.S_IFMT(os.stat("j", dir_fd=fd, follow_symlinks=False).st_mode),
                         stat.S_IFMT(os.lstat(os.path.join(self.d, "j")).st_mode))
        if stat.S_ISDIR(os.lstat(os.path.join(self.d, "j")).st_mode):
            os.rmdir("j", dir_fd=fd)
        else:
            os.unlink("j", dir_fd=fd)
        self.assertTrue(Path(outside, "secret").exists())               # the link went, not what it pointed at
        self.assertFalse(os.path.lexists(os.path.join(self.d, "j")))
        try:
            os.symlink(os.path.join(outside, "secret"), os.path.join(self.d, "s"))
        except OSError:
            return                                                       # symlinks need developer mode / admin
        with self.assertRaises(OSError) as c:
            os.open("s", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        self.assertEqual(c.exception.errno, errno.ELOOP)
        self.assertTrue(stat.S_ISLNK(os.stat("s", dir_fd=fd, follow_symlinks=False).st_mode))
        self.assertEqual(os.stat("s", dir_fd=fd).st_size, 1)
        os.unlink("s", dir_fd=fd)
        self.assertTrue(Path(outside, "secret").exists())

    def test_held_folder_follows_a_rename_and_ignores_a_swapped_link(self):
        sub = os.path.join(self.d, "sub")
        os.mkdir(sub)
        fd = self.dfd(sub)
        moved = os.path.join(self.d, "moved")
        os.rename(sub, moved)
        decoy = tempfile.mkdtemp()
        junction(sub, decoy)                                             # the old name is now a link elsewhere
        os.close(os.open("w", os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=fd))
        self.assertTrue(os.path.exists(os.path.join(moved, "w")))
        self.assertFalse(os.path.exists(os.path.join(decoy, "w")))

    def test_mkdir_stat_unlink_rmdir(self):
        fd = self.dfd(self.d)
        os.mkdir("m", 0o700, dir_fd=fd)
        with self.assertRaises(FileExistsError):
            os.mkdir("m", 0o700, dir_fd=fd)
        self.assertTrue(stat.S_ISDIR(os.stat("m", dir_fd=fd, follow_symlinks=False).st_mode))
        Path(self.d, "m", "x").write_text("x")
        with self.assertRaises(OSError):
            os.rmdir("m", dir_fd=fd)                                       # not empty
        with self.assertRaises((IsADirectoryError, PermissionError)):
            os.unlink("m", dir_fd=fd)
        os.unlink("x", dir_fd=self.dfd(os.path.join(self.d, "m")))
        os.rmdir("m", dir_fd=fd)
        self.assertFalse(os.path.exists(os.path.join(self.d, "m")))
        with self.assertRaises(FileNotFoundError):
            os.stat("m", dir_fd=fd)
        ro = Path(self.d, "ro")
        ro.write_text("x")
        os.chmod(ro, 0o444)
        os.unlink("ro", dir_fd=fd)                                           # POSIX: the file's own mode does not matter
        self.assertFalse(ro.exists())
        held = Path(self.d, "held")
        held.write_text("x")
        with open(held, "rb"):
            os.unlink("held", dir_fd=fd)                                     # POSIX: gone while still open
            self.assertFalse(held.exists())

    def test_rename_replaces(self):
        a = self.dfd(self.d)
        os.mkdir(os.path.join(self.d, "b"))
        b = self.dfd(os.path.join(self.d, "b"))
        Path(self.d, "t.tmp").write_text("new")
        Path(self.d, "b", "t").write_text("old")
        os.rename("t.tmp", "t", src_dir_fd=a, dst_dir_fd=b)
        self.assertEqual(Path(self.d, "b", "t").read_text(), "new")
        self.assertFalse(Path(self.d, "t.tmp").exists())
        Path(self.d, "u").write_text("1")
        os.replace("u", "u2", src_dir_fd=a, dst_dir_fd=a)
        self.assertEqual(Path(self.d, "u2").read_text(), "1")
        with self.assertRaises(NotImplementedError):
            os.rename("u2", "u3", src_dir_fd=a)

    def test_names_outside_the_basic_plane(self):
        fd = self.dfd(self.d)
        for name in ("a😀.json", "𠀀𠀁", "x😀y😀z"):                       # review r1 M1: UTF-16 lengths
            with self.subTest(name=name):
                f = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
                os.close(f)
                self.assertIn(name, os.listdir(self.d))
                self.assertIn(name, os.listdir(fd))
                os.rename(name, name + ".2", src_dir_fd=fd, dst_dir_fd=fd)
                self.assertIn(name + ".2", os.listdir(self.d))
                os.unlink(name + ".2", dir_fd=fd)
                self.assertNotIn(name + ".2", os.listdir(self.d))
        Path(self.d, "a😀.jso").write_text("decoy")
        with self.assertRaises(FileNotFoundError):
            os.open("a😀.json", os.O_RDONLY, dir_fd=fd)
        p = Path(self.d, "😀 é")
        p.write_text("1")
        os.replace(p, Path(self.d, "😀 é 2"))
        self.assertEqual(Path(self.d, "😀 é 2").read_text(), "1")

    def test_names_match_exactly(self):
        fd = self.dfd(self.d)
        Path(self.d, "a.json").write_text("{}")
        os.mkdir(os.path.join(self.d, "node_modules"))
        Path(self.d, "node_modules", "x.js").write_text("x")
        for bad in ("A.JSON", "a.JSON", "NODE_MODULES", "Node_Modules/x.js"):
            with self.subTest(bad=bad):
                with self.assertRaises(FileNotFoundError):                    # review r1 M4
                    os.open(bad, os.O_RDONLY, dir_fd=fd)
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetShortPathNameW(os.path.join(self.d, "node_modules"), buf, 1024)
        short = os.path.basename(buf.value)
        if short and short != "node_modules":                                # 8.3 names exist on this volume
            with self.assertRaises(FileNotFoundError):
                os.open(short, self.DIR, dir_fd=fd)
            with self.assertRaises(FileNotFoundError):
                os.open(short + "/x.js", os.O_RDONLY, dir_fd=fd)
        with self.assertRaises(FileExistsError):
            os.open("a.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        f = os.open("a.json", os.O_RDONLY, dir_fd=fd)
        os.close(f)

    def test_unlink_removes_links_not_folders(self):
        fd = self.dfd(self.d)
        os.mkdir(os.path.join(self.d, "real"))
        junction(os.path.join(self.d, "jl"), tempfile.mkdtemp())
        os.unlink("jl", dir_fd=fd)                                           # review r1 minor 7: POSIX unlink of a link
        self.assertFalse(os.path.lexists(os.path.join(self.d, "jl")))
        with self.assertRaises(IsADirectoryError):
            os.unlink("real", dir_fd=fd)
        self.assertTrue(os.path.isdir(os.path.join(self.d, "real")))

    def test_dotdot_and_absolute_refused(self):
        fd = self.dfd(self.d)
        for bad in ("..", "../x", "a/../b", ".", "C:\\Windows", "/x", "f:stream"):
            with self.subTest(bad=bad):
                with self.assertRaises(OSError) as c:
                    os.open(bad, os.O_RDONLY, dir_fd=fd)
                self.assertEqual(c.exception.errno, errno.EINVAL)

    def test_runtime_walk(self):
        sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib")]
        import runtime as rt
        deep = os.path.join(self.d, "a", "b")
        fd = rt.open_dir(Path(deep), create=True)
        self.fds.append(fd)
        rt.write_in(fd, "r.json", b'{"x":1}')
        rt.write_in(fd, "r.json", b'{"x":2}')                                 # replaces
        self.assertEqual(rt.read_in(fd, "r.json", 100), b'{"x":2}')
        self.assertEqual(os.listdir(fd), ["r.json"])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(deep, "r.json")).st_mode), 0o600)
        junction(os.path.join(self.d, "c"), tempfile.mkdtemp())
        with self.assertRaises(OSError):
            rt.open_dir(Path(self.d, "c", "x"), create=True)


if __name__ == "__main__":
    unittest.main()
