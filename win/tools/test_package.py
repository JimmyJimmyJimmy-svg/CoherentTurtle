"""Tests of the Windows test-build package (W9-lite): make_package.py, package_provenance.py, make_test_zip.py and the
installer/uninstaller decisions in win/package/turtle_setup.py.

  python3 -u win/tools/test_package.py        (any OS; on Windows also the real registry, Credential Manager,
                                               process and Recycle Bin calls)

A small fake repository (git) stands in for the checkout, a fake published app and NuGet cache for the .NET build, and
fake pinned programs with stamps equal to fake lock lines; the real win/package files and provenance.json are used.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "win" / "package"))
import make_package as mp  # noqa: E402
import make_test_zip as mz  # noqa: E402
import package_provenance as pv  # noqa: E402
import turtle_setup as ts  # noqa: E402

SHA_PY, SHA_GIT, SHA_BB = "a" * 64, "b" * 64, "c" * 64
SRI_OC = "sha512-" + "Q" * 86 + "=="


def png(w: int, h: int, seed: int) -> bytes:
    raw = b"".join(b"\0" + bytes([seed % 256]) * (w * 4) for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def git(repo: Path, *a: str) -> None:
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))


class Fixture:
    """repo (git, committed), publish dir, nuget cache, fetched-tools dir."""

    def __init__(self, td: Path):
        self.td = td
        r = self.repo = td / "repo"
        files = {
            "win/CoherentTurtle/CoherentTurtle.csproj": b"<Project><PropertyGroup><Version>0.2.1</Version></PropertyGroup></Project>\n",
            "lib/install/tools.lock": (f"python windows-x64 {SHA_PY} https://example.invalid/py.tar.gz\n"
                                       f"git-bash windows-x64 {SHA_GIT} https://example.invalid/git.7z.exe\n"
                                       f"busybox windows-x64 {SHA_BB} https://example.invalid/bb.7z.exe\n").encode(),
            "lib/install/opencode.lock": f"version 1.19.6\nwindows-x64 {SRI_OC} https://example.invalid/oc.tgz\n".encode(),
            "bin/organism.py": b"print('organism')\n",
            "core/turtle/turtle.py": b"# turtle\n",
            "THIRD_PARTY.md": b"# third party\n",
            "mac/Sources/App.swift": b"// mac app: not in the kit\n",
            "tests/runtime/test_x.py": b"# tests: not in the kit\n",
            "core/mesh/turtle-net/src/main.rs": b"// not in the kit\n",
            ".github/workflows/windows.yml": b"name: windows\n",
            "mac/Resources/MenuBar/turtle-idle.png": png(4, 4, 1),
            "mac/Resources/Turtle/turtle-2x.png": png(8, 8, 2),
            "mac/Resources/AppIcon-16.png": png(16, 16, 3),
            "mac/Resources/AppIcon-32.png": png(32, 32, 4),
            "mac/Resources/AppIcon-64.png": png(64, 64, 5),
        }
        for rel, data in files.items():
            (r / rel).parent.mkdir(parents=True, exist_ok=True)
            (r / rel).write_bytes(data)
        for rel in ("win/tools/make_ico.py", "tests/windows/fetch_tools.py", "win/package/provenance.json",
                    "docs/windows/TESTER_CHECKLIST_win-test.1.md", *mp.PLACED.values()):
            (r / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / rel, r / rel)
        git(r, "init", "-q")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "fixture")
        # the published app
        p = self.publish = td / "publish"
        build = {n: f"built {n}".encode() for n in ("CoherentTurtle.exe", "CoherentTurtle.dll", "CoherentTurtle.pdb",
                                                    "CoherentTurtle.deps.json", "CoherentTurtle.runtimeconfig.json",
                                                    "CoherentTurtle.pri", "App.xbf", "TurtleCore.dll", "TurtleCore.pdb")}
        nuget_files = {"Microsoft.UI.Xaml.dll": b"winui bytes", "coreclr.dll": b"runtime bytes",
                       "en-us/Microsoft.ui.xaml.dll.mui": b"mui bytes"}
        for rel, data in {**build, **nuget_files}.items():
            (p / rel).parent.mkdir(parents=True, exist_ok=True)
            (p / rel).write_bytes(data)
        (p / "Assets/MenuBar").mkdir(parents=True)
        shutil.copyfile(r / "mac/Resources/MenuBar/turtle-idle.png", p / "Assets/MenuBar/turtle-idle.png")
        shutil.copyfile(r / "mac/Resources/Turtle/turtle-2x.png", p / "Assets/turtle.png")
        sys.path.insert(0, str(REPO / "win" / "tools"))
        import make_ico
        make_ico.main(str(p / "Assets/turtle.ico"), [str(r / f"mac/Resources/AppIcon-{s}.png") for s in (16, 32, 64)])
        # the NuGet cache and an SDK pack
        n = self.nuget = td / "nuget"
        pk = n / "microsoft.windowsappsdk.winui" / "1.8.0"
        (pk / "runtimes/win-x64/native").mkdir(parents=True)
        (pk / ".nupkg.metadata").write_text(json.dumps({"version": 2, "contentHash": "abc=", "source": "nuget.org"}))
        (pk / "runtimes/win-x64/native/Microsoft.UI.Xaml.dll").write_bytes(b"winui bytes")
        (pk / "runtimes/win-x64/native/en-us").mkdir()
        (pk / "runtimes/win-x64/native/en-us/Microsoft.ui.xaml.dll.mui").write_bytes(b"mui bytes")
        d = self.dotnet = td / "dotnet"
        rp = d / "packs" / "Microsoft.NETCore.App.Runtime.win-x64" / "10.0.1" / "runtimes/win-x64/native"
        rp.mkdir(parents=True)
        (rp / "coreclr.dll").write_bytes(b"runtime bytes")
        # fetched pinned programs, as fetch_tools.py leaves them
        sys.path.insert(0, str(REPO / "tests" / "windows"))
        import fetch_tools
        t = self.tools = td / "tools"
        (t / "python/Lib/site-packages").mkdir(parents=True)
        (t / "python/python.exe").write_bytes(b"python exe")
        (t / "python/python3.exe").write_bytes(b"python exe")
        (t / "python/Lib/os.py").write_bytes(b"# os\n")
        (t / "python/Lib/site-packages/seedling-win.pth").write_text(fetch_tools.PTH, encoding="utf-8")
        (t / "python/.sha256").write_text(SHA_PY + "\n")
        (t / "git/bin").mkdir(parents=True)
        (t / "git/bin/bash.exe").write_bytes(b"bash exe")
        (t / "git/.sha256").write_text(SHA_GIT + "\n")
        (t / "busybox").mkdir()
        (t / "busybox/busybox.exe").write_bytes(b"busybox exe")
        (t / "busybox/sh.exe").write_bytes(b"sh exe")
        (t / "busybox/bash.exe").write_bytes(b"sh exe")
        (t / "busybox/ls.exe").write_bytes(b"busybox exe")
        (t / "busybox/.sha256").write_text(SHA_BB + "\n")
        (t / "opencode/config-seed/node_modules/zod").mkdir(parents=True)
        (t / "opencode/opencode.exe").write_bytes(b"opencode exe")
        (t / "opencode/VERSION").write_text("1.19.6\n")
        (t / "opencode/.sha512").write_text(SRI_OC + "\n")
        zf = t / "opencode/config-seed/node_modules/zod/index.js"
        zf.write_bytes(b"export {}\n")
        (t / "opencode/config-seed/MANIFEST.sha256").write_text(f"{mp.sha256(zf)}  node_modules/zod/index.js\n")

    def package(self, name: str = "pkg") -> Path:
        out = self.td / name
        mp.make(self.publish, self.repo, out, "win-test.1", False, self.tools)
        return out

    def gate(self, pkg: Path) -> list[str]:
        bad, _rep = pv.check(pkg, self.repo, self.publish, self.nuget, self.dotnet)
        return bad


class PackageTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.f = Fixture(Path(self._td.name))

    def tearDown(self):
        self._td.cleanup()

    def test_package_layout_and_gate_green(self):
        pkg = self.f.package()
        man = json.loads((pkg / "PACKAGE.json").read_text())
        self.assertEqual(man["version"], "0.2.1-win-test.1")
        paths = {f["path"] for f in man["files"]}
        for want in ("CoherentTurtle.exe", "kit/bin/organism.py", "kit/THIRD_PARTY.md", "kit/lib/install/tools.lock",
                     "kit/.tools/python/python.exe", "setup/turtle_setup.py", "Uninstall Coherent Turtle.cmd",
                     "README-BETA.txt", "TESTER_CHECKLIST.txt", "Assets/turtle.ico"):
            self.assertIn(want, paths)
        for never in ("kit/mac/Sources/App.swift", "kit/tests/runtime/test_x.py", "kit/core/mesh/turtle-net/src/main.rs",
                      "kit/.github/workflows/windows.yml", "kit/win/package/turtle_setup.py"):
            self.assertNotIn(never, paths)
        bad, rep = pv.check(pkg, self.f.repo, self.f.publish, self.f.nuget, self.f.dotnet)
        self.assertEqual(bad, [])
        self.assertEqual(rep["Microsoft.UI.Xaml.dll"]["id"], "microsoft.windowsappsdk.winui")
        self.assertEqual(rep["Microsoft.UI.Xaml.dll"]["contentHash"], "abc=")
        self.assertEqual(rep["coreclr.dll"]["kind"], "sdk-pack")
        self.assertEqual(rep["kit/bin/organism.py"]["check"], "git")
        self.assertEqual(rep["kit/.tools/git/bin/bash.exe"]["pin"], SHA_GIT)

    def test_untraced_and_changed_files_fail(self):
        pkg = self.f.package()
        (self.f.publish / "stray.dll").write_bytes(b"not from any package")
        shutil.copyfile(self.f.publish / "stray.dll", pkg / "stray.dll")
        bad = self.f.gate(pkg)
        self.assertTrue(any(b.startswith("stray.dll:") and "not listed in" in b for b in bad), bad)
        self.assertTrue(any("stray.dll" in b and "NuGet" in b for b in bad), bad)
        pkg2 = self.f.package("pkg2")
        (pkg2 / "kit/bin/organism.py").write_bytes(b"print('changed')\n")
        bad = self.f.gate(pkg2)
        self.assertTrue(any("kit/bin/organism.py" in b and "differs" in b for b in bad), bad)

    def test_extra_kit_file_not_from_git_fails(self):
        pkg = self.f.package()
        (pkg / "kit/secret.txt").write_text("x")
        man = json.loads((pkg / "PACKAGE.json").read_text())
        man["files"].append({"path": "kit/secret.txt", "sha256": mp.sha256(pkg / "kit/secret.txt"), "size": 1,
                             "part": "kit"})
        (pkg / "PACKAGE.json").write_text(json.dumps(man))
        bad = self.f.gate(pkg)
        self.assertTrue(any("kit/secret.txt" in b and "not tracked" in b for b in bad), bad)

    def test_tool_rules(self):
        (self.f.tools / "busybox/evil.exe").write_bytes(b"something else")
        (self.f.tools / "opencode/config-seed/node_modules/zod/extra.js").write_bytes(b"x")
        pkg = self.f.package()
        bad = self.f.gate(pkg)
        self.assertTrue(any("busybox/evil.exe" in b for b in bad), bad)
        self.assertTrue(any("extra.js" in b and "MANIFEST" in b for b in bad), bad)

    def test_wrong_pin_refused_at_packaging(self):
        (self.f.tools / "git/.sha256").write_text("d" * 64)
        with self.assertRaises(SystemExit) as c:
            self.f.package()
        self.assertIn("git", str(c.exception))
        (self.f.tools / "git/.sha256").write_text(SHA_GIT)
        (self.f.tools / "node").mkdir()
        shutil.rmtree(self.f.td / "pkg", ignore_errors=True)
        pkg = self.f.package()          # an unknown folder in the tools dir is not copied
        self.assertFalse((pkg / "kit/.tools/node").exists())

    def test_stale_entry_and_missing_build_output(self):
        (self.f.publish / "TurtleCore.pdb").unlink()
        pkg = self.f.package()
        bad = self.f.gate(pkg)
        self.assertIn("STALE entry TurtleCore.pdb: matches no file", bad)

    def test_modified_published_file_fails(self):
        pkg = self.f.package()
        (self.f.publish / "CoherentTurtle.exe").write_bytes(b"rebuilt later")
        bad = self.f.gate(pkg)
        self.assertTrue(any(b.startswith("CoherentTurtle.exe: differs from the published app") for b in bad), bad)

    def test_dirty_checkout_refused(self):
        (self.f.repo / "bin/organism.py").write_bytes(b"uncommitted\n")
        with self.assertRaises(SystemExit):
            self.f.package()

    def test_spec_rules(self):
        bad = pv.spec_problems([{"path": "*.dll", "check": "build", "authority": "function", "source": "s", "why": "w"},
                                {"path": "x", "check": "git", "authority": "me", "source": "s", "why": "w"},
                                {"path": "y", "check": "git", "authority": "owner", "source": "", "why": "w"}])
        self.assertEqual(len(bad), 3, bad)
        self.assertEqual(pv.spec_problems(pv.load_spec(REPO)), [])

    def test_test_zip_from_artifact(self):
        pkg = self.f.package()
        art = self.f.td / "artifact.zip"
        with zipfile.ZipFile(art, "w") as z:                    # as upload-artifact stores it
            for p in sorted(pkg.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(pkg).as_posix())
        out = self.f.td / "out"
        self.assertEqual(mz.main(["--artifact-zip", str(art), "--out", str(out)]), 0)
        zp = out / "CoherentTurtle-0.2.1-win-test.1-x64.zip"
        line = (out / (zp.name + ".sha256")).read_text()
        self.assertEqual(line, f"{mp.sha256(zp)}  {zp.name}\n")
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
            self.assertEqual(names[:3], ["Install Coherent Turtle.cmd", "README-BETA.txt", "TESTER_CHECKLIST.txt"])
            self.assertIn("Coherent Turtle/kit/bin/organism.py", names)
            self.assertIn("Coherent Turtle/Uninstall Coherent Turtle.cmd", names)
            self.assertIn("Coherent Turtle/PACKAGE.json", names)
            self.assertEqual(z.read("Install Coherent Turtle.cmd"),
                             (REPO / "win/package/Install Coherent Turtle.cmd").read_bytes())
        with self.assertRaises(SystemExit):                     # never overwrites
            mz.main(["--artifact-zip", str(art), "--out", str(out)])
        # a changed file in the artifact is refused
        bad = self.f.td / "bad.zip"
        with zipfile.ZipFile(art) as zi, zipfile.ZipFile(bad, "w") as zo:
            for n in zi.namelist():
                zo.writestr(n, b"tampered" if n == "kit/bin/organism.py" else zi.read(n))
        with self.assertRaises(SystemExit) as c:
            mz.main(["--artifact-zip", str(bad), "--out", str(self.f.td / "out2")])
        self.assertIn("sha256", str(c.exception))
        evil = self.f.td / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../escape.txt", b"x")
        with self.assertRaises(SystemExit) as c:
            mz.main(["--artifact-zip", str(evil), "--out", str(self.f.td / "out3")])
        self.assertIn("unsafe", str(c.exception))


class FakeOps:
    def __init__(self, td: Path, answers=(), build=26100, arm=False):
        self.td = td
        self.answers = list(answers)
        self.build, self.arm = build, arm
        self.said: list[str] = []
        self.ran: list[list[str]] = []
        self.killed: list[int] = []
        self.procs: list[tuple[int, str]] = []
        self.reg = {(ts.RUN_KEY, ts.RUN_VALUE): "x", (ts.APPROVED_KEY, ts.RUN_VALUE): "y", (ts.RUN_KEY, "Other"): "z"}
        self.cred = {("Coherent Turtle", 1), ("Coherent Turtle router/openai", 1), ("Other app", 1)}
        self.recycled: list[Path] = []
        self.links: list[tuple] = []
        self.started: list[Path] = []
        self.run_code = 0
        for d in ("home", "local", "menu", "programs", "desktop"):
            (td / d).mkdir(exist_ok=True)

    def env(self): return {"COMSPEC": "cmd.exe"}
    def home(self): return str(self.td / "home")
    def local_appdata(self): return str(self.td / "local")
    def user_programs(self): return str(self.td / "programs")
    def start_menu(self): return str(self.td / "menu")
    def desktop(self): return str(self.td / "desktop")
    def windows_build(self): return self.build
    def native_arm64(self): return self.arm
    def processes(self): return list(self.procs)

    def kill(self, pid):
        self.killed.append(pid)
        self.procs = [p for p in self.procs if p[0] != pid]
        return True

    def run(self, argv, timeout):
        self.ran.append(argv[3:])
        return self.run_code, "machine facts\n" if "machine" in argv else "ok\n"

    def start(self, exe): self.started.append(exe)
    def open_text(self, p): pass

    def reg_delete_value(self, key, name):
        return self.reg.pop((key, name), None) is not None

    def creds(self, flt):
        return [c for c in self.cred if c[0].startswith(flt.rstrip("*"))]

    def cred_delete(self, t, ty):
        self.cred.discard((t, ty))
        return True

    def recycle(self, p):
        self.recycled.append(Path(p))
        shutil.rmtree(p)
        return True

    def shortcut(self, lnk, target, args, wd, icon):
        self.links.append((Path(lnk).name, str(target), args))
        Path(lnk).write_text("lnk")

    def say(self, s): self.said.append(s)

    def ask(self, q, word=None):
        a = self.answers.pop(0) if self.answers else ""
        return a == word if word else a.lower() in ("y", "yes")


class SetupTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        p = self.payload = self.td / "payload"
        (p / "kit/bin").mkdir(parents=True)
        (p / "kit/bin/organism.py").write_text("x")
        (p / "kit/.tools/python").mkdir(parents=True)
        (p / "kit/.tools/python/python.exe").write_text("py")
        (p / ts.EXE).write_text("exe")
        (p / "Assets").mkdir()
        (p / "Assets/turtle.ico").write_text("ico")

    def tearDown(self):
        self._td.cleanup()

    def test_version_and_arm(self):
        self.assertIsNone(ts.version_problem(26100))
        self.assertIn("24H2", ts.version_problem(22631))
        o = FakeOps(self.td, build=22631)
        self.assertEqual(ts.install(o, self.payload), 1)
        self.assertFalse((self.td / "programs" / ts.APP).exists())
        o = FakeOps(self.td, arm=True)
        self.assertEqual(ts.install(o, self.payload, yes=True), 2)       # unattended never installs on ARM
        self.assertIn(ts.ARM_WORDS, o.said)
        o = FakeOps(self.td, answers=["y"], arm=True)
        self.assertEqual(ts.install(o, self.payload, start=False), 0)    # the person may still go on

    def test_install_copies_replaces_and_links(self):
        o = FakeOps(self.td)
        self.assertEqual(ts.install(o, self.payload), 0)
        to = self.td / "programs" / ts.APP
        self.assertEqual((to / ts.EXE).read_text(), "exe")
        self.assertEqual(o.started, [to / ts.EXE])
        names = sorted(n for n, _t, _a in o.links)
        self.assertEqual(names, ["Coherent Turtle.lnk", "Make machine report.lnk", "Read me (beta).lnk",
                                 "Uninstall Coherent Turtle.lnk"])
        # again, over a running copy: asks, stops what runs from it (the app first), replaces
        (to / "old-only.txt").write_text("from the earlier build")
        o2 = FakeOps(self.td, answers=["y"])
        o2.procs = [(11, str(to / "kit/.tools/python/python.exe")), (10, str(to / ts.EXE)), (12, r"C:\Other\x.exe")]
        self.assertEqual(ts.install(o2, self.payload, start=False), 0)
        self.assertEqual(o2.killed, [10, 11])
        self.assertFalse((to / "old-only.txt").exists())
        self.assertFalse(to.with_name(to.name + ".old").exists())
        o3 = FakeOps(self.td, answers=[""])
        self.assertEqual(ts.install(o3, self.payload), 2)               # Enter = keep the installed one
        self.assertEqual(ts.install(FakeOps(self.td), to), 1)           # never into itself

    def _installed(self, created_by_app=True):
        o = FakeOps(self.td)
        ts.install(o, self.payload, start=False, shortcuts=True)
        to = self.td / "programs" / ts.APP
        org = self.td / "home" / "Turtle"
        (org / ".organism").mkdir(parents=True, exist_ok=True)
        (org / ".organism/organism.json").write_text("{}")
        (org / "task.txt").write_text("my work")
        rec = self.td / "local" / ts.APP / "app.json"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(json.dumps({"organismPath": str(org), "createdByApp": created_by_app}))
        models = self.td / "home" / ".local/share/seedling/models"
        models.mkdir(parents=True, exist_ok=True)
        (models / "m.gguf").write_bytes(b"0" * 1000)
        return to, org, models

    def test_uninstall_cancel(self):
        to, org, _m = self._installed()
        o = FakeOps(self.td, answers=[""])
        self.assertEqual(ts.uninstall(o, to), 2)
        self.assertEqual(o.ran, [])
        self.assertIn((ts.RUN_KEY, ts.RUN_VALUE), o.reg)

    def test_uninstall_unattended_keeps_the_persons_things(self):
        to, org, models = self._installed()
        o = FakeOps(self.td)
        o.procs = [(20, str(to / ts.EXE)), (21, str(to / "kit/.tools/opencode/opencode.exe")), (22, r"C:\elsewhere.exe")]
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertEqual(o.killed, [20, 21])          # the app first, then what the toolkit left running from here
        self.assertEqual(o.ran, [["model", "stop"], ["turtle", "uninstall", "--org", str(org)]])
        self.assertEqual(o.reg, {(ts.RUN_KEY, "Other"): "z"})
        self.assertEqual(o.cred, {("Other app", 1)})
        self.assertTrue((org / "task.txt").is_file())
        self.assertTrue((models / "m.gguf").is_file())
        self.assertFalse((self.td / "menu" / ts.APP).exists())
        self.assertFalse((self.td / "local" / ts.APP).exists())
        self.assertEqual(o.recycled, [])

    def test_uninstall_asks_and_deletes_only_with_the_word(self):
        to, org, models = self._installed()
        o = FakeOps(self.td, answers=["y", "y", "yes"])      # remove; models yes; folder: "yes" is not DELETE
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertFalse(models.exists())
        self.assertTrue((org / "task.txt").is_file())
        to, org, models = self._installed()
        o = FakeOps(self.td, answers=["y", "", ts.DELETE_WORD])
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertTrue((models / "m.gguf").is_file())
        self.assertFalse(org.exists())

    def test_uninstall_never_offers_a_folder_the_app_did_not_make(self):
        to, org, _m = self._installed(created_by_app=False)
        o = FakeOps(self.td, answers=["y", "", ts.DELETE_WORD])
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertTrue(org.is_dir())
        self.assertFalse(any("DELETE" in s for s in o.said))

    def test_uninstall_reports_a_failed_toolkit_step(self):
        to, _org, _m = self._installed()
        o = FakeOps(self.td)
        o.run_code = 1
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertTrue(any(s.startswith("Note: Turtle's background start") for s in o.said), o.said)

    def test_report(self):
        o = FakeOps(self.td)
        self.assertEqual(ts.report(o, self.payload), 0)
        self.assertEqual(o.ran, [["machine", "report"]])
        self.assertEqual((self.td / "desktop" / ts.REPORT_NAME).read_bytes(), b"machine facts\r\n")


@unittest.skipUnless(os.name == "nt", "Windows only")
class RealWindowsTests(unittest.TestCase):
    """The Windows calls behind the decisions, for real (on the CI runner: an account nobody uses)."""

    def setUp(self):
        self.ops = ts.WinOps(REPO)        # lib/win from the checkout

    def test_creds_only_turtles(self):
        import winsecret
        mark = f"w9b-check-{os.getpid()}"
        winsecret.cred_put(f"Coherent Turtle {mark}", b"bait")
        a = self.ops.creds(ts.CRED_FILTER)
        self.assertIn((f"Coherent Turtle {mark}", 1), a)
        self.assertTrue(all(t.startswith(ts.APP) for t, _ in a))
        self.assertTrue(self.ops.cred_delete(f"Coherent Turtle {mark}", 1))
        self.assertIsNone(winsecret.cred_get(f"Coherent Turtle {mark}"))

    def test_registry_value(self):
        import winreg
        key = r"Software\CoherentTurtleW9bCheck"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, ts.RUN_VALUE, 0, winreg.REG_SZ, "x")
        try:
            self.assertTrue(self.ops.reg_delete_value(key, ts.RUN_VALUE))
            self.assertFalse(self.ops.reg_delete_value(key, ts.RUN_VALUE))
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)

    def test_processes_kill_recycle_places(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "inst"
            d.mkdir()
            exe = d / "sleeper.exe"          # a copy of Windows' ping: a program that runs from the folder
            shutil.copyfile(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "PING.EXE", exe)
            p = subprocess.Popen([str(exe), "-n", "120", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            try:
                deadline = time.time() + 20
                while time.time() < deadline and not any(pid == p.pid for pid, _e in self.ops.processes()):
                    time.sleep(0.2)
                self.assertTrue(any(pid == p.pid and ts.inside(e, d) for pid, e in self.ops.processes()))
                self.assertEqual(ts.stop_programs_in(self.ops, d, lambda s: None), [])
                self.assertIsNotNone(p.wait(10))
            finally:
                p.kill()
            junk = Path(td) / "junk"
            junk.mkdir()
            (junk / "f.txt").write_text("x")
            self.assertTrue(self.ops.recycle(junk))
        self.assertTrue(Path(self.ops.start_menu()).is_dir())
        self.assertTrue(Path(self.ops.desktop()).is_dir())
        self.assertTrue(self.ops.user_programs().lower().endswith(r"\programs"))
        self.assertGreaterEqual(self.ops.windows_build(), 26100)
        self.assertFalse(self.ops.native_arm64())


if __name__ == "__main__":
    unittest.main(verbosity=2)
