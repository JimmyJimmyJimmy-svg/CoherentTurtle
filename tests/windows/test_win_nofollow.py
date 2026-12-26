"""lib/win/seedling_win.py on Windows: os.O_NOFOLLOW refuses links like POSIX does, plain files open as before.

The toolkit opens shared, received and task-written files with O_NOFOLLOW so a planted link is never followed. On
Windows a link is a reparse point (symbolic link or junction). Skips on other systems.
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
        fd = os.open(self.tdir, os.O_RDONLY | os.O_NOFOLLOW)     # POSIX: a folder descriptor (item 9)
        try:
            self.assertTrue(stat.S_ISDIR(os.fstat(fd).st_mode))
        finally:
            os.close(fd)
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

    def test_dangling_link_is_not_created_through(self):
        dangling = self.d / "dangling.txt"
        os.symlink(self.d / "would_be_created.txt", dangling)
        for flags in (os.O_WRONLY | os.O_CREAT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, os.O_WRONLY | os.O_CREAT | os.O_APPEND):
            with self.assertRaises(OSError) as cm:
                os.open(dangling, flags | os.O_NOFOLLOW, 0o600)
            self.assertEqual(cm.exception.errno, errno.ELOOP)
        self.assertFalse((self.d / "would_be_created.txt").exists())

    def test_directory_symlink_refused(self):
        dl = self.d / "dirlink"
        os.symlink(self.tdir, dl, target_is_directory=True)
        with self.assertRaises(OSError) as cm:
            os.open(dl, os.O_RDONLY | os.O_NOFOLLOW)
        self.assertEqual(cm.exception.errno, errno.ELOOP)

    def test_device_names_refused(self):
        for name in ("CON", "NUL", "COM1"):
            with self.assertRaises(OSError) as cm:
                os.open(self.d / name, os.O_RDONLY | os.O_NOFOLLOW)
            self.assertIn(cm.exception.errno, (errno.ENXIO, errno.ENOENT), name)   # ENOENT: no such port here

    def test_unknown_flag_refused_not_dropped(self):
        with self.assertRaises(OSError) as cm:
            os.open(self.d / "x.txt", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | 0x40000000, 0o600)
        self.assertEqual(cm.exception.errno, errno.EINVAL)

    def test_tempfiles_still_deleted_on_close(self):
        import tempfile as tf
        with tf.NamedTemporaryFile(dir=self.d, delete=True) as f:
            name = f.name
            f.write(b"x")
        self.assertFalse(os.path.exists(name))
        fd, name = tf.mkstemp(dir=self.d)
        os.write(fd, b"a\nb")
        os.close(fd)
        self.assertEqual(Path(name).read_bytes(), b"a\nb")

    def test_append_lands_at_end_atomically_across_processes(self):
        p = self.d / "log.jsonl"
        code = ("import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)\n"
                "line=(sys.argv[2]*200+'\\n').encode()\nfor _ in range(1500): os.write(fd,line)\nos.close(fd)\n")
        ps = [subprocess.Popen([sys.executable, "-c", code, str(p), ch]) for ch in "ABCD"]
        for q in ps:
            self.assertEqual(q.wait(timeout=180), 0)
        lines = p.read_bytes().split(b"\n")
        self.assertEqual(lines[-1], b"")
        lines = lines[:-1]
        self.assertEqual(len(lines), 4 * 1500)
        for ln in lines:                                  # no write overwrote or split another
            self.assertEqual(len(ln), 200)
            self.assertEqual(len(set(ln)), 1)

    def test_lock_works_on_an_append_descriptor(self):
        import fcntl
        fd = os.open(self.d / "a.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def test_entry_gate_passes_and_loads_without_site(self):
        r = subprocess.run([sys.executable, "-S", "-c", "import sys,os;sys.path.insert(0,sys.argv[1]);"
                            "import organism_common;print(os.O_NOFOLLOW!=0)", str(KIT / "lib")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "True", r.stderr)

    def test_kill_zero_is_an_existence_check_not_ctrl_c(self):
        code = ("import os,sys,time,signal\nhit=[]\nsignal.signal(signal.SIGINT, lambda *a: hit.append(1))\n"
                "os.kill(os.getpid(), 0)\ntime.sleep(0.5)\nprint('HIT' if hit else 'QUIET')\n")
        # own console (a regression's Ctrl-C stays there), Ctrl-C still enabled in it so the handler would see one
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(r.stdout.strip(), "QUIET", r.stderr)
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            os.kill(p.pid, 0)                              # alive: no error
        finally:
            p.kill()
            p.wait(timeout=60)
        with self.assertRaises(ProcessLookupError):
            os.kill(p.pid, 0)                              # gone (Popen still holds its handle)
        with self.assertRaises(OSError):
            os.kill(0, 0)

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
