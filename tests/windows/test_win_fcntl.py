"""lib/win/fcntl.py on Windows: flock behaves like flock(2) where the toolkit relies on it. Skips on other systems.

Run with the toolkit's pinned Windows Python (tests/windows/fetch_tools.py), whose seedling-win.pth puts lib/win on the
path; the first test proves that is where `import fcntl` comes from.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinFcntl(unittest.TestCase):
    def setUp(self):
        import fcntl
        self.f = fcntl
        self.d = tempfile.mkdtemp()
        self.p = os.path.join(self.d, "lock")
        Path(self.p).write_text("data\n")

    def test_comes_from_lib_win(self):
        self.assertEqual(Path(self.f.__file__).resolve(), (KIT / "lib/win/fcntl.py").resolve())

    def test_exclusive_blocks_second_open_nonblocking(self):
        with open(self.p, "a+") as a, open(self.p, "a+") as b:
            self.f.flock(a, self.f.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.f.flock(b, self.f.LOCK_EX | self.f.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.f.flock(b.fileno(), self.f.LOCK_SH | self.f.LOCK_NB)
            self.f.flock(a, self.f.LOCK_UN)
            self.f.flock(b, self.f.LOCK_EX | self.f.LOCK_NB)      # free now

    def test_shared_with_shared(self):
        with open(self.p) as a, open(self.p) as b, open(self.p, "a+") as c:
            self.f.flock(a, self.f.LOCK_SH)
            self.f.flock(b, self.f.LOCK_SH | self.f.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.f.flock(c, self.f.LOCK_EX | self.f.LOCK_NB)

    def test_repeat_and_conversion_on_same_file(self):
        with open(self.p, "a+") as a, open(self.p, "a+") as b:
            self.f.flock(a, self.f.LOCK_EX)
            self.f.flock(a, self.f.LOCK_EX | self.f.LOCK_NB)      # repeat: no self-deadlock
            self.f.flock(a, self.f.LOCK_SH)                        # downgrade
            self.f.flock(b, self.f.LOCK_SH | self.f.LOCK_NB)
            self.f.flock(b, self.f.LOCK_UN)
            self.f.flock(a, self.f.LOCK_EX | self.f.LOCK_NB)      # upgrade

    def test_advisory_data_stays_readable_and_writable(self):
        with open(self.p, "a+") as a:
            self.f.flock(a, self.f.LOCK_EX)
            with open(self.p, "r") as r:
                self.assertEqual(r.read(), "data\n")
            with open(self.p, "a") as w:
                w.write("more\n")
            self.f.flock(a, self.f.LOCK_UN)
        self.assertEqual(Path(self.p).read_text(), "data\nmore\n")

    def test_close_releases(self):
        a = open(self.p, "a+")
        self.f.flock(a, self.f.LOCK_EX)
        a.close()
        with open(self.p, "a+") as b:
            self.f.flock(b, self.f.LOCK_EX | self.f.LOCK_NB)

    def test_other_process_is_refused_then_gets_it(self):
        code = ("import fcntl,sys\nf=open(sys.argv[1],'a+')\ntry:\n fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                " print('GOT')\nexcept BlockingIOError:\n print('BUSY')\n")
        with open(self.p, "a+") as a:
            self.f.flock(a, self.f.LOCK_EX)
            r = subprocess.run([sys.executable, "-c", code, self.p], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.stdout.strip(), "BUSY", r.stderr)
        r = subprocess.run([sys.executable, "-c", code, self.p], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "GOT", r.stderr)

    def test_blocking_lock_waits_for_release(self):
        code = ("import fcntl,sys,time\nf=open(sys.argv[1],'a+')\nfcntl.flock(f,fcntl.LOCK_EX)\nprint('HELD',flush=True)\n"
                "time.sleep(1.5)\nf.close()\n")
        p = subprocess.Popen([sys.executable, "-c", code, self.p], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "HELD")
            t0 = time.time()
            with open(self.p, "a+") as a:
                self.f.flock(a, self.f.LOCK_EX)                    # blocks until the child closes
                self.assertGreater(time.time() - t0, 0.5)
        finally:
            p.wait(timeout=60)

    def test_dupfd_at_least(self):
        fd = os.open(self.p, os.O_RDONLY)
        try:
            hi = self.f.fcntl(fd, self.f.F_DUPFD, 20)
            self.assertGreaterEqual(hi, 20)
            os.close(hi)
        finally:
            os.close(fd)


if __name__ == "__main__":
    unittest.main()
