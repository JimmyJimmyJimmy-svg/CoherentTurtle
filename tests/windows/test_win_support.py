"""Save logs for support (Mac 0.2.4 + 0.2.5-test.1; the Windows app's What happened dialog runs it) on Windows:
`organism turtle support-bundle --json` writes a zip that opens, holds no planted secret, and when the Downloads folder
cannot be written (the Mac case: macOS refused the helper) falls back to the organism's "Support logs" folder and says
where. `turtle story <id> --json` answers an unknown task with ok false (the dialog shows the error, never crashes).
Runs on every OS (on Windows through lib/launch.py, the way the app starts the toolkit)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
import launch  # noqa: E402

SECRET = "sk-" + "test" + "Z" * 30


class SupportBundle(unittest.TestCase):
    def setUp(self):
        base = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir())
        self.top = base / f"win-support-{os.getpid()}"          # a plain folder, not mkdtemp's private one
        shutil.rmtree(self.top, ignore_errors=True)
        self.top.mkdir(parents=True)
        self.root = self.top / "Org"
        self.home = self.top / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in ("WATERING_DOMAIN", "ORGANISM_ROOT")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONUTF8="1")
        r = self.org("init", str(self.root))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.env["ORGANISM_ROOT"] = str(self.root)
        (self.root / ".env").write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def org(self, *a):
        return subprocess.run([*launch.organism(KIT), *a], env=self.env, capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL)

    def check_zip(self, p: Path):
        self.assertTrue(p.is_file(), p)
        with zipfile.ZipFile(p) as z:
            self.assertGreater(len(z.namelist()), 0)
            for n in z.namelist():
                self.assertNotIn(SECRET.encode(), z.read(n), n)

    def test_out_folder(self):
        out = self.top / "out"
        out.mkdir()
        r = self.org("turtle", "support-bundle", "--json", "--out", str(out), "--app-version", "0.2.5-win-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(d.get("ok"), d)
        self.assertEqual(Path(d["path"]).resolve().parent, out.resolve())
        self.check_zip(Path(d["path"]))

    def test_downloads_then_fallback(self):
        (self.home / "Downloads").mkdir()
        r = self.org("turtle", "support-bundle", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(Path(d["path"]).resolve().parent, (self.home / "Downloads").resolve(), d)
        self.check_zip(Path(d["path"]))
        shutil.rmtree(self.home / "Downloads")
        (self.home / "Downloads").write_text("not a folder", encoding="utf-8")     # cannot be written into
        r = self.org("turtle", "support-bundle", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(d.get("ok"), d)
        self.assertEqual(Path(d["path"]).resolve().parent, (self.root / "Support logs").resolve(), d)
        self.check_zip(Path(d["path"]))

    def test_story_unknown(self):
        r = self.org("turtle", "story", "no-such-task", "--json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertFalse(json.loads(r.stdout).get("ok"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
