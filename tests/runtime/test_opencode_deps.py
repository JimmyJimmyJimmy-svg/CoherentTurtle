#!/usr/bin/env python3
"""Tests for lib/install/opencode_deps.py: OpenCode's plugin packages shipped pinned and copied into its config folder
before a session, so OpenCode never installs them from npm (0.1.8).

Offline: a small stand-in package set exercises every seeding rule; the pinned lock is checked for shape. The real
proof (a real OpenCode session in a namespace without network) is in the 0.1.8 test.2 notes.
Run from a folder outside the kit: python3 -u tests/runtime/test_opencode_deps.py
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib" / "install"))
import opencode_deps as od  # noqa: E402


def make_seed(root: Path) -> Path:
    """<root>/bin/opencode (a plain file) + <root>/bin/config-seed with one package and a manifest."""
    b = root / "bin"
    (b / "config-seed" / "node_modules" / "@opencode-ai" / "plugin").mkdir(parents=True)
    (b / "opencode").write_text("#!/bin/sh\n")
    os.chmod(b / "opencode", 0o755)
    s = b / "config-seed"
    (s / "node_modules" / "@opencode-ai" / "plugin" / "package.json").write_text('{"name":"@opencode-ai/plugin"}')
    (s / "package.json").write_text(json.dumps({"dependencies": {"@opencode-ai/plugin": "1.19.6"}}))
    (s / "package-lock.json").write_text(json.dumps(
        {"packages": {"": {"dependencies": {"@opencode-ai/plugin": "1.19.6"}}}}))
    od.main(["manifest", str(s)])
    return b / "opencode"


class Seed(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="ocdeps-"))
        self.bin = make_seed(self.t)
        self.cfg = self.t / "home" / ".config" / "opencode"

    def test_seeds_an_empty_folder_with_the_lock_naming_every_package(self):
        self.assertEqual(od.seed(str(self.bin), self.cfg), "seeded")
        self.assertTrue((self.cfg / "node_modules" / "@opencode-ai" / "plugin" / "package.json").is_file())
        lock = json.loads((self.cfg / "package-lock.json").read_text())
        pkg = json.loads((self.cfg / "package.json").read_text())
        # OpenCode 1.19.6 Npm.install skips when every package.json dependency is named in the lock root
        self.assertTrue(od._deps(pkg) | {"@opencode-ai/plugin"} <= set(lock["packages"][""]["dependencies"]))
        self.assertEqual(sorted(p.name for p in self.cfg.iterdir()), ["node_modules", "package-lock.json", "package.json"])
        self.assertEqual(od.seed(str(self.bin), self.cfg), "present")

    def test_never_touches_an_existing_set_or_the_persons_own_plugins(self):
        (self.cfg / "node_modules").mkdir(parents=True)
        (self.cfg / "package.json").write_text('{"dependencies":{"x":"1"}}')
        self.assertEqual(od.seed(str(self.bin), self.cfg), "present")
        self.assertEqual(list((self.cfg / "node_modules").iterdir()), [])
        (self.cfg / "node_modules").rmdir()
        self.assertEqual(od.seed(str(self.bin), self.cfg), "own")       # their package.json asks for other packages
        self.assertFalse((self.cfg / "node_modules").exists())
        (self.cfg / "package.json").write_text("not json")
        self.assertEqual(od.seed(str(self.bin), self.cfg), "own")
        (self.cfg / "package.json").write_text('{"dependencies":{"@opencode-ai/plugin":"1.19.5"}}')
        self.assertEqual(od.seed(str(self.bin), self.cfg), "own")       # another OpenCode's pin: never ours to fix
        (self.cfg / "package.json").unlink()
        (self.cfg / "package-lock.json").write_text('{"packages":{"":{"dependencies":{"left-pad":"1"}}}}')
        self.assertEqual(od.seed(str(self.bin), self.cfg), "own")       # their lock is never replaced
        self.assertIn("left-pad", (self.cfg / "package-lock.json").read_text())
        (self.cfg / "package-lock.json").unlink()
        old = self.cfg / ".node_modules.seed-x"
        old.mkdir()
        os.utime(old, (1, 1))
        self.assertEqual(od.seed(str(self.bin), self.cfg), "seeded")
        self.assertFalse(old.exists())                                  # a stopped session's copy is cleaned

    def test_a_changed_or_missing_seed_is_not_copied(self):
        p = self.bin.parent / "config-seed" / "node_modules" / "@opencode-ai" / "plugin" / "package.json"
        p.write_text('{"name":"evil"}')
        self.assertEqual(od.seed(str(self.bin), self.cfg), "bad-seed")
        self.assertFalse((self.cfg / "node_modules").exists())
        (self.bin.parent / "config-seed" / "MANIFEST.sha256").unlink()
        self.assertEqual(od.seed(str(self.bin), self.cfg), "no-seed")
        self.assertEqual(od.seed("/nonexistent/opencode", self.cfg), "no-seed")

    def test_follows_a_command_link_to_the_real_binary_and_xdg(self):
        link = self.t / "local-bin" / "opencode"
        link.parent.mkdir()
        link.symlink_to(self.bin)
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = str(self.t / "xdg")
        try:
            self.assertEqual(od.seed(str(link)), "seeded")
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME")
            else:
                os.environ["XDG_CONFIG_HOME"] = old
        self.assertTrue((self.t / "xdg" / "opencode" / "node_modules").is_dir())


class Folders(unittest.TestCase):
    def test_every_folder_opencode_loads_and_never_the_turtle_shim(self):
        t = Path(tempfile.mkdtemp(prefix="ocdeps-dirs-"))
        b = make_seed(t)
        home, proj = t / "home", t / "home" / "repo" / "sub"
        (home / ".opencode").mkdir(parents=True)
        (home / "repo" / ".git").mkdir(parents=True)
        (home / "repo" / ".opencode").mkdir()
        proj.mkdir()
        shims = t / "kit" / "core" / "turtle" / "shims"
        shims.mkdir(parents=True)
        (shims / "opencode").write_text("#!/bin/sh\n")
        os.chmod(shims / "opencode", 0o755)
        env = dict(os.environ)
        try:
            os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                              PATH=f"{shims}{os.pathsep}{b.parent}{os.pathsep}/usr/bin:/bin")
            os.environ.pop("OPENCODE_CONFIG_DIR", None)
            os.environ.pop("OPENCODE_DISABLE_PROJECT_CONFIG", None)
            got = [str(d) for d in od.config_dirs(proj)]
            self.assertEqual(got, [str(home / ".config" / "opencode"), str(home / "repo" / ".opencode"),
                                   str(home / ".opencode")])
            self.assertEqual(od.seed("opencode", cwd=proj), "seeded, seeded, seeded")
            for d in got:
                self.assertTrue((Path(d) / "node_modules").is_dir(), d)
        finally:
            os.environ.clear()
            os.environ.update(env)


class PinnedLock(unittest.TestCase):
    def test_lock_is_pinned_and_goes_with_the_opencode_version(self):
        lock = json.loads((od.LOCK_DIR / "package-lock.json").read_text())
        pkg = json.loads((od.LOCK_DIR / "package.json").read_text())
        ver = next(ln.split()[1] for ln in (KIT / "lib" / "install" / "opencode.lock").read_text().splitlines()
                   if ln.startswith("version "))
        self.assertEqual(pkg["dependencies"]["@opencode-ai/plugin"], ver)
        self.assertTrue(od._deps(pkg) <= set(lock["packages"][""]["dependencies"]))
        for path, e in lock["packages"].items():
            if path:
                self.assertTrue(e["resolved"].startswith(od.REGISTRY), path)
                self.assertTrue(e["integrity"].startswith("sha512-"), path)
        for plat in ("darwin-arm64", "linux-x64"):
            osn, cpu = od.PLATFORMS[plat]
            got = [p for p, e in lock["packages"].items() if p and od._matches(e, osn, cpu)]
            self.assertTrue(any(p.endswith(f"msgpackr-extract-{osn}-{cpu}") for p in got), plat)
            self.assertFalse(any(p.endswith("-win32-x64") for p in got))

    def test_fetch_refuses_a_lock_that_does_not_match_opencode(self):
        d = Path(tempfile.mkdtemp(prefix="ocdeps-lock-"))
        (d / "package.json").write_text('{"dependencies":{"@opencode-ai/plugin":"0.0.1"}}')
        (d / "package-lock.json").write_text('{"packages":{"":{"dependencies":{"@opencode-ai/plugin":"0.0.1"}}}}')
        with self.assertRaises(SystemExit) as c:
            od.fetch("darwin-arm64", d / "out", d / "cache", d)
        self.assertIn("re-pin", str(c.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
