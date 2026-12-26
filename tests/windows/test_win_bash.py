"""W4a gate: the bash Turtle bundles on Windows (Git for Windows PortableGit, owner decision D6, pinned in
lib/install/tools.lock and fetched by tests/windows/fetch_tools.py --bash into <kit>/.tools/git) is the one the
toolkit runs bash scripts with, and it has the POSIX tools agents and the toolkit's scripts expect."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
BASH = KIT / ".tools" / "git" / "bin" / "bash.exe"


def lock_sha() -> str:
    for raw in (KIT / "lib/install/tools.lock").read_text(encoding="utf-8").splitlines():
        f = raw.split()
        if len(f) == 4 and f[0] == "git-bash" and f[1] == "windows-x64":
            return f[2]
    raise AssertionError("git-bash windows-x64 missing from tools.lock")


def run(script: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(BASH), "-c", script], capture_output=True, text=True, timeout=60, **kw)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Bash(unittest.TestCase):
    def test_pinned_and_checked(self):
        self.assertTrue(BASH.exists(), f"{BASH} missing: run tests/windows/fetch_tools.py <kit> --bash")
        self.assertEqual((KIT / ".tools/git/.sha256").read_text().strip(), lock_sha())

    def test_is_gnu_bash_on_msys(self):
        r = run('echo "$BASH_VERSION"; uname -o')
        self.assertEqual(r.returncode, 0, r.stderr)
        ver, osname = r.stdout.split()[:2]
        self.assertTrue(ver.startswith("5."), ver)
        self.assertEqual(osname, "Msys")

    def test_posix_tools_agents_use(self):
        # what agent turns and the toolkit's own scripts call most (git is the same PortableGit)
        tools = "ls cat grep sed awk find sort uniq head tail wc tr cut xargs mkdir rm mv cp chmod date env diff tar gzip curl git"
        r = run(f'for t in {tools}; do command -v "$t" >/dev/null || echo "missing $t"; done')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "", r.stdout)
        r = run("printf 'b\\na\\n' | sort | head -1; printf abc | wc -c; echo x | sed s/x/y/")
        self.assertEqual(r.stdout.split(), ["a", "3", "y"])

    def test_windows_paths_and_files(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "with space" / "f.txt"
            p.parent.mkdir()
            r = subprocess.run([str(BASH), "-c", 'cd "$(cygpath -u "$1")" && printf hello > f.txt && cat f.txt', "_", str(p.parent)],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "hello")
            self.assertEqual(p.read_bytes(), b"hello")          # no CRLF added to what a script writes

    def test_organism_uses_the_bundled_bash(self):
        spec = importlib.util.spec_from_file_location("organism_launcher", KIT / "bin" / "organism.py")
        mod = importlib.util.module_from_spec(spec)
        old = os.environ.pop("ORGANISM_BASH", None)
        try:
            spec.loader.exec_module(mod)
            self.assertEqual(Path(mod._bash()).resolve(), BASH.resolve())
        finally:
            if old is not None:
                os.environ["ORGANISM_BASH"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
