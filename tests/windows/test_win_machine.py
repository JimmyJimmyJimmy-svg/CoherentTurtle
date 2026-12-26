"""The machine check (core/turtle/hwcheck.py, plan W2) on real Windows: the display-driver registry is read, the CPU
features come from IsProcessorFeaturePresent, and `organism machine report --json` runs through bin/organism.py.
On GitHub's windows-latest (Hyper-V VM, no GPU) the verdict must be the processor-only engine, never a GPU class.
Skips on other systems."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinMachine(unittest.TestCase):
    def test_probe(self):
        import hwcheck as H
        p = H.probe()
        print("\n[measured] " + json.dumps({k: p[k] for k in ("cpu", "cpus", "ram_mb", "gpus", "os")}))
        self.assertEqual(p["os"]["system"], "windows")
        self.assertIsInstance(p["cpu"]["avx2"], bool)
        self.assertGreater(p["ram_mb"], 1000)
        self.assertTrue(p["gpus"], "no display adapter found in the registry")
        for g in p["gpus"]:
            self.assertIn("vendor", g)
            self.assertTrue(g["name"])
        if os.environ.get("GITHUB_ACTIONS") == "true":            # the runner: Hyper-V video only
            self.assertTrue(all(not g["compute"] for g in p["gpus"]), p["gpus"])
            v = H.verdict(p)
            self.assertEqual(v["engine"], "cpu")
            self.assertIn(v["class"], ("cpu-16", "cpu-low"))
            self.assertEqual(v["verdict"], "not_yet_tested")

    def test_cli_report(self):
        from launch import organism
        r = subprocess.run(organism(KIT) + ["machine", "report", "--json"], capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual(j["report"], "coherent-turtle-machine/1")
        for s in {os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), str(Path.home())} - {None, ""}:
            self.assertNotIn(s, r.stdout)
        w = subprocess.run(organism(KIT) + ["machine"], capture_output=True, text=True, timeout=120)
        self.assertEqual(w.returncode, 0, w.stderr)
        self.assertIn("Engine:", w.stdout)


if __name__ == "__main__":
    unittest.main()
