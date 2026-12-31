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
        W = self.W
        self.assertEqual(W.pressure_level(40, False), "normal")
        self.assertEqual(W.pressure_level(W.WARN_LOAD, False), "warn")
        self.assertEqual(W.pressure_level(40, True), "critical")      # Windows' own low-memory signal wins
        self.assertEqual(W.pressure_level(None, None), None)

    def test_paged(self):
        W, G = self.W, 2**30
        self.assertEqual(W.paged_mb(8 * G, 4 * G, 16 * G, 12 * G), 0.0)           # commit 4 GB, phys used 4 GB
        self.assertAlmostEqual(W.paged_mb(8 * G, 1 * G, 16 * G, 7 * G), 2048.0)   # commit 9 GB, phys used 7 GB

    def test_live(self):
        m = self.W.memory()
        self.assertIn(m.get("pressure"), ("normal", "warn", "critical"), m)
        self.assertIsInstance(m.get("swap_used_mb"), float, m)
        self.assertGreaterEqual(m["swap_used_mb"], 0.0)


@unittest.skipUnless(WIN, "Windows only")
class Guard(unittest.TestCase):
    """The guard reads proc.memory() and swap_used_mb() on Windows (no ORGANISM_TEST_SWAPUSAGE)."""
    def test_guard_fires(self):
        sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
        os.environ["ORGANISM_TEST_GUARD_CRIT_SEC"] = "0"
        import turtle as TT          # core/turtle/turtle.py (sys.path first)
        self.assertTrue(str(Path(TT.__file__).resolve()).startswith(str((KIT / "core").resolve())), TT.__file__)
        real = TT.proc.memory
        try:
            TT.proc.memory = lambda: {"pressure": "critical", "swap_used_mb": 10.0}
            g: dict = {}
            TT.memory_guard(g)
            why = TT.memory_guard(g)
            self.assertIn("Windows reported critically low memory", why or "")
            self.assertEqual(TT.swap_used_mb(), 10.0)
            TT.proc.memory = lambda: {"pressure": "normal", "swap_used_mb": 10.0}
            self.assertIsNone(TT.memory_guard({}))
        finally:
            TT.proc.memory = real


if __name__ == "__main__":
    unittest.main(verbosity=2)
