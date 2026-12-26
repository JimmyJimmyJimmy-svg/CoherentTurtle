"""lib/win/seedling_win.py on Windows: os.O_NOFOLLOW refuses links like POSIX does, plain files open as before.

The toolkit opens shared, received and task-written files with O_NOFOLLOW so a planted link is never followed. On
Windows a link is a reparse point (symbolic link or junction). Skips on other systems.
"""
from __future__ import annotations

import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinNoFollow(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.target = self.d / "secret.txt"
        self.target.write_bytes(b"keep me\n")
        self.link = self.d / "link.txt"
        os.symlink(self.target, self.link)            # the runner's account may create symbolic links
        self.tdir = self.d / "realdir"
        self.tdir.mkdir()
        (self.tdir / "inside.txt").write_bytes(b"inside\n")
        self.junc = self.d / "junc"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.junc), str(self.tdir)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_loaded_from_lib_win(self):
        import seedling_win
        self.assertEqual(Path(seedling_win.__file__).resolve(), (KIT / "lib/win/seedling_win.py").resolve())
        self.assertNotEqual(getattr(os, "O_NOFOLLOW", 0), 0)

    def test_plain_file_reads_and_writes(self):
        p = self.d / "plain.txt"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.write(fd, b"hello")
        os.close(fd)
        with self.assertRaises(FileExistsError):
            os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        self.assertEqual(os.read(fd, 100), b"hello")
        self.assertFalse(os.get_inheritable(fd))
        os.close(fd)
        fd = os.open(p, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
        os.close(fd)
        self.assertEqual(p.read_bytes(), b"")
        with self.assertRaises(FileNotFoundError):
            os.open(self.d / "missing.txt", os.O_RDONLY | os.O_NOFOLLOW)

    def test_symlink_to_file_refused_and_target_untouched(self):
        for flags in (os.O_RDONLY, os.O_WRONLY | os.O_TRUNC, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                      os.O_RDWR | os.O_APPEND):
            with self.assertRaises(OSError) as cm:
                os.open(self.link, flags | os.O_NOFOLLOW, 0o600)
            self.assertEqual(cm.exception.errno, errno.ELOOP, flags)
        self.assertEqual(self.target.read_bytes(), b"keep me\n")

    def test_create_excl_on_existing_link_refused(self):
        with self.assertRaises(FileExistsError):
            os.open(self.link, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        self.assertEqual(self.target.read_bytes(), b"keep me\n")

    def test_junction_refused(self):
        with self.assertRaises(OSError) as cm:
            os.open(self.junc, os.O_RDONLY | os.O_NOFOLLOW)
        self.assertEqual(cm.exception.errno, errno.ELOOP)

    def test_folder_is_not_a_file(self):
        with self.assertRaises(PermissionError):
            os.open(self.tdir, os.O_RDONLY | os.O_NOFOLLOW)
        with self.assertRaises(IsADirectoryError):
            os.open(self.tdir, os.O_WRONLY | os.O_NOFOLLOW)

    def test_descriptors_are_bytes_like_posix(self):
        p = self.d / "bin.dat"
        data = b"a\nb\r\nc\x1ad\n"                   # LF, CRLF and Ctrl-Z must all survive unchanged
        for extra in (0, os.O_NOFOLLOW):
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | extra, 0o600)
            os.write(fd, data)
            os.close(fd)
            self.assertEqual(p.read_bytes(), data)
            fd = os.open(p, os.O_RDONLY | extra)
            self.assertEqual(os.read(fd, 100), data)
            os.close(fd)
        fd = os.open(p, os.O_WRONLY | os.O_TRUNC | os.O_TEXT)   # asked for text: the C runtime's text mode
        os.write(fd, b"x\n")
        os.close(fd)
        self.assertEqual(p.read_bytes(), b"x\r\n")

    def test_without_the_flag_links_are_followed_as_before(self):
        fd = os.open(self.link, os.O_RDONLY)
        self.assertEqual(os.read(fd, 100), b"keep me\n")
        os.close(fd)

    def test_link_in_an_earlier_component_is_followed_like_posix(self):
        fd = os.open(self.junc / "inside.txt", os.O_RDONLY | os.O_NOFOLLOW)
        self.assertEqual(os.read(fd, 100), b"inside\n")
        os.close(fd)


if __name__ == "__main__":
    unittest.main()
