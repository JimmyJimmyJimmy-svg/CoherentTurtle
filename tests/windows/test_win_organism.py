"""bin/organism.py (the organism command where bash cannot be the program loader, i.e. Windows) matches bin/organism.

One source: organism.py reads its table from bin/organism. This test fails if a bin/organism case line stops parsing
(a command would silently disappear on Windows), if a target file is missing, or if help/unknown-command differ.
Runs on every OS (on Linux/macOS it also compares against the bash script itself).
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
import launch  # noqa: E402


def _op():
    spec = importlib.util.spec_from_file_location("organism_py", KIT / "bin" / "organism.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class OrganismPy(unittest.TestCase):
    def setUp(self):
        self.m = _op()
        self.usage, self.cmds, self.sub = self.m.table()
        src = (KIT / "bin" / "organism").read_text(encoding="utf-8").replace("\r\n", "\n")
        self.body = src[src.index('case "$cmd" in\n  help|'):]

    def test_every_bash_command_is_in_the_table(self):
        labels = set()
        for mm in re.finditer(r"^  ([a-z|*-]+)\)", self.body, re.M):
            labels |= set(mm.group(1).split("|"))
        special = {"help", "-h", "--help", "sensors", "env-example", "smoke", "*"}
        self.assertEqual(sorted(labels - special - set(self.cmds)), [])
        self.assertGreaterEqual(len(self.cmds), 40)

    def test_every_sensors_subcommand_is_in_the_table(self):
        sm = re.search(r"  sensors\)\n(.*?)\n    esac ;;", self.body, re.S)
        subs = set(re.findall(r"^      ([a-z]+)\)", sm.group(1), re.M))
        self.assertEqual(subs, set(self.sub))

    def test_every_target_exists(self):
        for name, (_r, path, _f) in {**self.cmds, **self.sub}.items():
            self.assertTrue((KIT / path).is_file(), f"{name}: {path}")

    def test_help_and_unknown(self):
        argv = launch.organism(KIT)
        r = subprocess.run([*argv, "help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), self.usage.strip())
        r = subprocess.run([*argv, "no-such-command"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command 'no-such-command'", r.stderr)

    @unittest.skipIf(os.name == "nt", "bash dispatcher comparison needs bash as program loader")
    def test_same_as_bash(self):
        for args in (["help"], ["nope"]):
            a = subprocess.run([str(KIT / "bin" / "organism"), *args], capture_output=True, text=True, timeout=60)
            b = subprocess.run([sys.executable, "-B", str(KIT / "bin" / "organism.py"), *args], capture_output=True,
                               text=True, timeout=60)
            self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr), args)

    def test_launch_on_this_os(self):
        argv = launch.organism(KIT)
        if os.name == "nt":
            self.assertTrue(argv[-1].endswith("organism.py"))
            self.assertTrue(Path(argv[0]).name.lower().startswith("python"))
        else:
            self.assertEqual(argv, [str(KIT / "bin" / "organism")])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_cmd_wrapper(self):
        r = subprocess.run([str(KIT / "bin" / "organism.cmd"), "help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), self.usage.strip())

    def test_a_python_command_runs(self):
        r = subprocess.run([*launch.organism(KIT), "turtle", "--help"], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("turtle", (r.stdout + r.stderr).lower())


if __name__ == "__main__":
    unittest.main()
