"""The memory guard on Windows (Mac 0.2.x: an 8 GB Mac froze and a user uninstalled; core/turtle/turtle.py
memory_guard ends a turn on the turtle's own engine when the system is about to freeze). macOS gives a pressure level
and swap in use; Windows gives neither directly, so lib/win/winproc.memory() maps what Windows says:
  pressure   'critical' when Windows signals low memory (LowMemoryResourceNotification), 'warn' at a memory load of
             WARN_LOAD % or more, else 'normal'
  swap       committed memory that cannot be in physical memory in use (page-file estimate; the guard reads its growth)
Before this, proc.memory() had no 'pressure' on Windows and the guard could never fire there.
Pure mapping is tested with recorded values; the live read and the guard's words run on Windows only."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
WIN = sys.platform == "win32"


@unittest.skipUnless(WIN, "Windows only")
class Mapping(unittest.TestCase):
    def setUp(self):
        sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "lib")]
        import winproc
        self.W = winproc

    def test_levels(self):
        # only Windows' own low-memory signal is pressure; a high load alone is not (check W025 M1)
        self.assertEqual(self.W.pressure_level(True), "critical")
        self.assertIsNone(self.W.pressure_level(False))
        self.assertIsNone(self.W.pressure_level(None))

    def test_live(self):
        m = self.W.memory()
        self.assertIn(m.get("pressure"), (None, "critical"), m)
        self.assertNotIn("swap_used_mb", m)
        self.assertGreater(m.get("total_mb") or 0, 0)


@unittest.skipUnless(WIN, "Windows only")
class Guard(unittest.TestCase):
    """The guard and the release between turns on Windows, through the product code."""
    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
        os.environ["ORGANISM_TEST_GUARD_CRIT_SEC"] = "0"
        import turtle as TT          # core/turtle/turtle.py (sys.path first)
        assert str(Path(TT.__file__).resolve()).startswith(str((KIT / "core").resolve())), TT.__file__
        cls.TT = TT

    def test_guard_words(self):
        TT = self.TT
        real = TT.proc.memory
        try:
            TT.proc.memory = lambda: {"pressure": "critical"}
            g: dict = {}
            TT.memory_guard(g)
            self.assertEqual(TT.memory_guard(g), "Windows reported critically low memory")
            self.assertIsNone(TT.swap_used_mb())
            TT.proc.memory = lambda: {"pressure": None, "available_mb": 300}
            self.assertIsNone(TT.memory_guard({}))
            self.assertEqual(TT._free_mb(), 300)          # min_free_mb still holds on Windows
        finally:
            TT.proc.memory = real
        self.assertEqual(TT.MACHINE, "PC")
        sys.path.insert(0, str(KIT / "core" / "model"))
        import model as M          # core/model/model.py words
        self.assertEqual(M._machine(), "PC")

    def test_release_stops_the_engine_group(self):
        """An engine started as turtle.py starts it (cmd.exe line, shell, own group) with a child: a forced release
        ends cmd.exe and the child (lib/win killpg over the Job Object)."""
        import subprocess
        import tempfile
        TT = self.TT
        root = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / f"win-mem-{os.getpid()}"
        (root / "logs").mkdir(parents=True, exist_ok=True)
        (root / ".organism").mkdir(exist_ok=True)
        py = sys.executable.replace("/", "\\")
        pp = subprocess.Popen(f'"{py}" -c "import subprocess,sys,time; '
                              f'c=subprocess.Popen([sys.executable,\'-c\',\'import time; time.sleep(600)\']); '
                              f'print(c.pid, flush=True); time.sleep(600)"',
                              shell=True, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                              start_new_session=True)
        child = int(pp.stdout.readline().split()[0])
        TT.MODEL_PIDS.add(pp.pid)
        TT.MODEL_ARGV[pp.pid] = TT.proc.argv(pp.pid)
        try:
            stopped = TT.release_model_on_pressure(root, force="test")
            self.assertEqual(stopped, [pp.pid])
            pp.wait(timeout=30)
            import time
            t = time.time()
            while time.time() - t < 30 and TT.proc.argv(child) is not None:
                time.sleep(0.5)
            self.assertIsNone(TT.proc.argv(child), "the engine's child survived the release")
        finally:
            if pp.poll() is None:
                pp.kill()


if __name__ == "__main__":
    unittest.main(verbosity=2)
