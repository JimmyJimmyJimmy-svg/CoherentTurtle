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
            "core/mesh/turtle-net/Cargo.lock": b"# lock: not in the kit\n",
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
                    "docs/windows/TESTER_CHECKLIST_win-test.3.md", *mp.PLACED.values()):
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
        (pk / "runtimes-framework/win-x64/native").mkdir(parents=True)
        (pk / "runtimes-framework/win-x64/native/Microsoft.Internal.FrameworkUdk.dll").write_bytes(b"udk bytes")
        # Microsoft.WindowsAppSDK.Runtime: the framework MSIX the self-contained build unzips (package_provenance NESTED)
        rt = n / "microsoft.windowsappsdk.runtime" / "1.8.1"
        (rt / "tools/MSIX/win10-x64").mkdir(parents=True)
        (rt / "tools/MSIX/win10-arm64").mkdir(parents=True)
        (rt / ".nupkg.metadata").write_text(json.dumps({"version": 2, "contentHash": "rt=", "source": "nuget.org"}))
        with zipfile.ZipFile(rt / "tools/MSIX/win10-x64/Microsoft.WindowsAppRuntime.1.8.msix", "w") as z:
            z.writestr("Microsoft.UI.winmd", b"framework winmd")
            z.writestr("Microsoft.Internal.FrameworkUdk.dll", b"udk bytes")       # the same bytes also in winui
            z.writestr("AppxManifest.xml", b"<Package/>")
        with zipfile.ZipFile(rt / "tools/MSIX/win10-arm64/Microsoft.WindowsAppRuntime.1.8.msix", "w") as z:
            z.writestr("Arm.only.dll", b"arm bytes")                             # not the archive the build unzips
        for name, data in (("Microsoft.UI.winmd", b"framework winmd"), ("Microsoft.Internal.FrameworkUdk.dll", b"udk bytes")):
            (p / name).write_bytes(data)
        d = self.dotnet = td / "dotnet"
        rp = d / "packs" / "Microsoft.NETCore.App.Runtime.win-x64" / "10.0.1" / "runtimes/win-x64/native"
        rp.mkdir(parents=True)
        (rp / "coreclr.dll").write_bytes(b"runtime bytes")
        # W7: the job's cargo build of turtle-net
        (td / "cargo").mkdir()
        self.tnet = td / "cargo" / "turtle-net.exe"
        self.tnet.write_bytes(b"turtle-net exe")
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
        mp.make(self.publish, self.repo, out, "win-test.1", False, self.tools, self.tnet)
        return out

    def gate(self, pkg: Path) -> list[str]:
        bad, _rep = pv.check(pkg, self.repo, self.publish, self.nuget, self.dotnet, self.tnet)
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
        bad, rep = pv.check(pkg, self.f.repo, self.f.publish, self.f.nuget, self.f.dotnet, self.f.tnet)
        self.assertEqual(bad, [])
        self.assertEqual(rep["kit/bin/turtle-net.exe"]["check"], "cargo")
        self.assertEqual(next(f["part"] for f in man["files"] if f["path"] == "kit/bin/turtle-net.exe"), "built:turtle-net")
        self.assertEqual(rep["Microsoft.UI.Xaml.dll"]["id"], "microsoft.windowsappsdk.winui")
        self.assertEqual(rep["Microsoft.UI.Xaml.dll"]["contentHash"], "abc=")
        self.assertEqual(rep["coreclr.dll"]["kind"], "sdk-pack")
        # a member of the framework MSIX inside Microsoft.WindowsAppSDK.Runtime (run 52037756187's 9 files)
        w = rep["Microsoft.UI.winmd"]
        self.assertEqual((w["kind"], w["id"], w["version"], w["archive"], w["file"], w["contentHash"]),
                         ("nuget-archive", "microsoft.windowsappsdk.runtime", "1.8.1",
                          "tools/MSIX/win10-x64/Microsoft.WindowsAppRuntime.1.8.msix", "Microsoft.UI.winmd", "rt="))
        u = rep["Microsoft.Internal.FrameworkUdk.dll"]             # the archive the build copies from comes first
        self.assertEqual(u["kind"], "nuget-archive")
        self.assertEqual(u["also_equal_to"], ["microsoft.windowsappsdk.winui/1.8.0/runtimes-framework/win-x64/native/"
                                              "Microsoft.Internal.FrameworkUdk.dll"])
        self.assertEqual(rep["kit/bin/organism.py"]["check"], "git")
        self.assertEqual(rep["kit/.tools/git/bin/bash.exe"]["pin"], SHA_GIT)

    def test_untraced_and_changed_files_fail(self):
        pkg = self.f.package()
        (self.f.publish / "stray.dll").write_bytes(b"not from any package")
        shutil.copyfile(self.f.publish / "stray.dll", pkg / "stray.dll")
        bad = self.f.gate(pkg)
        self.assertTrue(any(b.startswith("stray.dll:") and "not listed in" in b for b in bad), bad)
        self.assertTrue(any("stray.dll" in b and "NuGet" in b for b in bad), bad)
        # bytes only inside an archive the build does not unzip (the arm64 MSIX): untraced
        (self.f.publish / "stray.dll").unlink()
        (self.f.publish / "Arm.only.dll").write_bytes(b"arm bytes")
        shutil.rmtree(pkg)
        pkg = self.f.package()
        bad = self.f.gate(pkg)
        self.assertTrue(any(b.startswith("Arm.only.dll:") and "NuGet" in b for b in bad), bad)
        (self.f.publish / "Arm.only.dll").unlink()
        pkg2 = self.f.package("pkg2")
        (pkg2 / "kit/bin/organism.py").write_bytes(b"print('changed')\n")
        bad = self.f.gate(pkg2)
        self.assertTrue(any("kit/bin/organism.py" in b and "differs" in b for b in bad), bad)

    def test_turtle_net_must_be_this_jobs_build(self):
        pkg = self.f.package()
        (pkg / "kit/bin/turtle-net.exe").write_bytes(b"another turtle-net")
        man = json.loads((pkg / "PACKAGE.json").read_text())
        for f in man["files"]:
            if f["path"] == "kit/bin/turtle-net.exe":
                f["sha256"] = mp.sha256(pkg / "kit/bin/turtle-net.exe")
        (pkg / "PACKAGE.json").write_text(json.dumps(man))
        bad = self.f.gate(pkg)
        self.assertTrue(any("turtle-net.exe" in b and "cargo build" in b for b in bad), bad)
        bad, _ = pv.check(pkg, self.f.repo, self.f.publish, self.f.nuget, self.f.dotnet, None)
        self.assertTrue(any("turtle-net.exe" in b and "no --turtle-net" in b for b in bad), bad)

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

    def test_build_machine_hosts_not_shipped(self):
        # win-test.1 shipped the runner's hosts file (Git's first start copies it into etc/)
        (self.f.tools / "git/etc").mkdir(parents=True)
        (self.f.tools / "git/etc/hosts").write_text("10.1.0.4 runner-vm\n")
        (self.f.tools / "git/etc/profile").write_text("# kept\n")
        pkg = self.f.package()
        self.assertFalse((pkg / "kit/.tools/git/etc/hosts").exists())
        self.assertTrue((pkg / "kit/.tools/git/etc/profile").exists())
        man = json.loads((pkg / "PACKAGE.json").read_text())
        self.assertFalse(any(f["path"].endswith("etc/hosts") for f in man["files"]))
        self.assertEqual(self.f.gate(pkg), [])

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
        with self.assertRaises(SystemExit) as c:                # review M6: no run checked -> only when said so
            mz.main(["--artifact-zip", str(art), "--out", str(out)])
        self.assertIn("--unchecked", str(c.exception))
        with self.assertRaises(SystemExit):
            mz.main(["--package-dir", str(pkg), "--out", str(out)])
        with self.assertRaises(SystemExit):
            mz.main(["--run", "1", "--unchecked", "--out", str(out)])
        self.assertFalse(out.exists())
        self.assertEqual(mz.main(["--artifact-zip", str(art), "--unchecked", "--out", str(out)]), 0)
        zp = out / "CoherentTurtle-0.2.1-win-test.1-x64-UNCHECKED.zip"
        self.assertEqual(sorted(x.name for x in out.iterdir()), [zp.name, zp.name + ".sha256"])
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
            mz.main(["--artifact-zip", str(art), "--unchecked", "--out", str(out)])
        # a changed file in the artifact is refused
        bad = self.f.td / "bad.zip"
        with zipfile.ZipFile(art) as zi, zipfile.ZipFile(bad, "w") as zo:
            for n in zi.namelist():
                zo.writestr(n, b"tampered" if n == "kit/bin/organism.py" else zi.read(n))
        with self.assertRaises(SystemExit) as c:
            mz.main(["--artifact-zip", str(bad), "--unchecked", "--out", str(self.f.td / "out2")])
        self.assertIn("sha256", str(c.exception))
        evil = self.f.td / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../escape.txt", b"x")
        with self.assertRaises(SystemExit) as c:
            mz.main(["--artifact-zip", str(evil), "--unchecked", "--out", str(self.f.td / "out3")])
        self.assertIn("unsafe", str(c.exception))


class RunCheckTests(unittest.TestCase):
    """make_test_zip.py: a tester zip only from a green push run of win-022 (review M6)."""

    SHA = "f" * 40

    def run_(self, **k):
        r = {"id": 7, "name": "windows", "event": "push", "head_branch": "win-022", "status": "completed",
             "conclusion": "success", "head_sha": self.SHA}
        r.update(k)
        return r

    def jobs(self, app="success", base="success", gates="success", attack="success", sha=None):
        st = [{"name": "Windows gates (tests/windows/test_*.py must pass)", "conclusion": gates},
              {"name": "W3 confine attack (gate)", "conclusion": attack},
              {"name": "W0 baseline (measurement; records failures, does not gate on them)", "conclusion": "skipped"}]
        return [{"name": "app", "conclusion": app, "head_sha": sha or self.SHA, "steps": []},
                {"name": "baseline", "conclusion": base, "head_sha": self.SHA, "steps": st},
                {"name": "mac-parity", "conclusion": "skipped", "head_sha": self.SHA, "steps": []}]

    def test_green(self):
        self.assertEqual(mz.run_problems(self.run_(), self.jobs()), [])

    def test_refusals(self):
        for run, jobs, word in ((self.run_(event="workflow_dispatch"), self.jobs(), "push"),
                                (self.run_(head_branch="main"), self.jobs(), "branch"),
                                (self.run_(status="in_progress"), self.jobs(), "finished"),
                                (self.run_(name="mac-app"), self.jobs(), "windows"),
                                (self.run_(), self.jobs(base="failure"), "baseline job"),
                                (self.run_(), self.jobs(app="cancelled"), "app job"),
                                (self.run_(), self.jobs(gates="failure"), "Windows gates"),
                                (self.run_(), self.jobs(attack="skipped"), "W3 confine attack"),
                                (self.run_(), self.jobs(sha="e" * 40), "not the run's commit"),
                                (self.run_(), [j for j in self.jobs() if j["name"] != "baseline"], "baseline")):
            bad = mz.run_problems(run, jobs)
            self.assertTrue(bad and any(word in b for b in bad), (word, bad))

    def test_find_run_picks_the_newest_green(self):
        class GH:
            def __init__(s, runs, jobs):
                s.runs, s.jobsd, s.asked = runs, jobs, []

            def get(s, path):
                s.asked.append(path)
                if path.startswith("/actions/runs?"):
                    return {"workflow_runs": s.runs}
                rid = int(path.split("/")[3].split("?")[0])
                if path.endswith("/jobs?filter=latest&per_page=100"):
                    return {"jobs": s.jobsd[rid]}
                return next(r for r in s.runs if r["id"] == rid)
        old = self.run_(id=1, created_at="2026-12-27T01:00:00Z")
        new_red = self.run_(id=2, created_at="2026-12-27T02:00:00Z")
        gh = GH([old, new_red], {1: self.jobs(), 2: self.jobs(gates="failure")})
        self.assertEqual(mz.find_run(gh, None, self.SHA)["id"], 1)
        self.assertIn("branch=win-022&event=push", gh.asked[0])
        with self.assertRaises(SystemExit) as c:
            mz.find_run(gh, "2", None)
        self.assertIn("Windows gates", str(c.exception))
        gh = GH([new_red], {2: self.jobs(gates="failure")})
        with self.assertRaises(SystemExit):
            mz.find_run(gh, None, self.SHA)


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
        self.cred = {("Coherent Turtle", 1), ("Coherent Turtle router/openai", 1), ("Other app", 1),
                     ("Coherent Turtle snapshot keys/t-mine", 1), ("Coherent Turtle snapshot keys/t-other", 1)}
        self.recycled: list[Path] = []
        self.links: list[tuple] = []
        self.started: list[Path] = []
        self.run_code = 0
        self.codes: dict[tuple, int] = {}             # per command, e.g. ("turtle", "uninstall"): 1
        self.account = False                          # the tasks account for tasks without internet exists
        self.offline_calls: list[str] = []
        for d in ("home", "local", "menu", "programs", "desktop"):
            (td / d).mkdir(exist_ok=True)

    def env(self): return {"COMSPEC": "cmd.exe"}

    def allow_offline_tasks(self, install):
        self.offline_calls.append("allow")
        self.account = True
        return True, ""

    def offline_tasks_account(self): return self.account

    def forget_offline_entries(self):
        self.offline_calls.append("forget")
        return (True, "") if getattr(self, "forget_ok", True) else (False, "C:\\somewhere")

    def remove_offline_tasks(self, install):
        self.offline_calls.append("remove")
        self.account = False
        return True, ""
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
        code = self.codes.get(tuple(argv[3:5]), self.run_code)
        if tuple(argv[3:5]) == ("turtle", "uninstall") and code:
            return code, "turtle: could not change C:\\x: access denied\n"
        return code, "machine facts\n" if "machine" in argv else "ok\n"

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

    def test_install_offers_tasks_without_internet_once(self):
        o = FakeOps(self.td, answers=["y"])
        self.assertEqual(ts.install(o, self.payload, start=False), 0)
        self.assertEqual(o.offline_calls, ["allow"])
        self.assertTrue(any("hidden Windows account" in x and "administrator" in x for x in o.said), o.said)
        self.assertTrue(any(x == "Tasks without internet are allowed." for x in o.said), o.said)
        o2 = FakeOps(self.td, answers=["y", ""])                       # replace: yes; tasks without internet: not now
        self.assertEqual(ts.install(o2, self.payload, start=False), 0)
        self.assertEqual(o2.offline_calls, [])
        self.assertTrue(any(x.startswith("Not now") for x in o2.said), o2.said)
        o3 = FakeOps(self.td)                                          # unattended: never answered for the person
        self.assertEqual(ts.install(o3, self.payload, yes=True, start=False), 0)
        self.assertEqual(o3.offline_calls, [])
        o4 = FakeOps(self.td)                                          # scripted with the flag (CI)
        self.assertEqual(ts.install(o4, self.payload, yes=True, start=False, offline="yes"), 0)
        self.assertEqual(o4.offline_calls, ["allow"])
        o5 = FakeOps(self.td)
        self.assertEqual(ts.install(o5, self.payload, yes=True, start=False, offline="no"), 0)
        self.assertFalse(any("hidden Windows account" in x for x in o5.said))

    def test_install_to_only_an_installed_copy(self):
        # review m5: --to an existing folder is replaced only when it is an installed copy of Turtle
        theirs = self.td / "Theirs"
        theirs.mkdir()
        (theirs / "their-file.txt").write_text("not Turtle's")
        o = FakeOps(self.td, answers=["y"])
        self.assertEqual(ts.install(o, self.payload, to=theirs, start=False, shortcuts=False), 1)
        self.assertEqual((theirs / "their-file.txt").read_text(), "not Turtle's")
        self.assertEqual(sorted(x.name for x in theirs.iterdir()), ["their-file.txt"])
        mine = self.td / "Mine"
        self.assertEqual(ts.install(FakeOps(self.td), self.payload, to=mine, start=False, shortcuts=False), 0)
        self.assertIsNotNone(ts.install_mark(mine))
        (mine / "old-only.txt").write_text("x")
        o = FakeOps(self.td, answers=["y"])
        self.assertEqual(ts.install(o, self.payload, to=mine, start=False, shortcuts=False), 0)
        self.assertFalse((mine / "old-only.txt").exists())
        moved = self.td / "Moved"                       # a copy of an installed folder is not that install
        shutil.copytree(mine, moved)
        self.assertIsNone(ts.install_mark(moved))
        self.assertEqual(ts.install(FakeOps(self.td, answers=["y"]), self.payload, to=moved, start=False,
                                    shortcuts=False), 1)

    def _installed(self, created_by_app=True):
        o = FakeOps(self.td)
        ts.install(o, self.payload, start=False, shortcuts=True)
        to = self.td / "programs" / ts.APP
        org = self.td / "home" / "Turtle"
        (org / ".organism").mkdir(parents=True, exist_ok=True)
        (org / ".organism/organism.json").write_text(json.dumps({"id": "t-mine"}))
        (org / "task.txt").write_text("my work")
        rec = self.td / "local" / ts.APP / "app.json"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(json.dumps({"organismPath": str(org), "createdByApp": created_by_app}))
        models = self.td / "home" / ".local/share/seedling/models"
        models.mkdir(parents=True, exist_ok=True)
        (models / "m.gguf").write_bytes(b"0" * 1000)
        return to, org, models

    SNAP_MINE = ("Coherent Turtle snapshot keys/t-mine", 1)
    SNAP_OTHER = ("Coherent Turtle snapshot keys/t-other", 1)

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
        self.assertEqual(o.ran, [["model", "stop"], ["turtle", "uninstall"]])
        self.assertEqual(o.reg, {(ts.RUN_KEY, "Other"): "z"})
        # review M2: the snapshot keys stay while their Turtle folder (and its snapshots) is kept
        self.assertEqual(o.cred, {("Other app", 1), self.SNAP_MINE, self.SNAP_OTHER})
        self.assertTrue(any("Snapshot keys kept" in x for x in o.said), o.said)
        self.assertTrue((org / "task.txt").is_file())
        self.assertTrue((models / "m.gguf").is_file())
        self.assertFalse((self.td / "menu" / ts.APP).exists())
        self.assertFalse((self.td / "local" / ts.APP).exists())
        self.assertEqual(o.recycled, [])

    def test_uninstall_removes_the_tasks_account(self):
        to, _org, _models = self._installed()
        o = FakeOps(self.td)
        o.account = True
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertEqual(o.offline_calls, ["forget", "remove"])     # Turtle's entries first, then the account
        self.assertFalse(o.account)

    def test_uninstall_stops_when_the_tasks_account_entries_stay(self):
        to, org, models = self._installed()
        o = FakeOps(self.td)
        o.account, o.forget_ok = True, False
        self.assertEqual(ts.uninstall(o, to, yes=True), 3)
        self.assertEqual(o.offline_calls, ["forget"])                 # the account is not removed either
        self.assertTrue(o.account and models.exists() and (to / ts.EXE).exists())
        self.assertTrue(any("is NOT removed" in x for x in o.said), o.said)

    def test_uninstall_asks_and_deletes_only_with_the_word(self):
        to, org, models = self._installed()
        o = FakeOps(self.td, answers=["y", "y", "yes"])      # remove; models yes; folder: "yes" is not DELETE
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertFalse(models.exists())
        self.assertTrue((org / "task.txt").is_file())
        self.assertIn(self.SNAP_MINE, o.cred)                # folder kept: its snapshot keys kept
        self.assertTrue(any("Credential Manager) are kept with it" in x for x in o.said), o.said)
        to, org, models = self._installed()
        o = FakeOps(self.td, answers=["y", "", ts.DELETE_WORD])
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertTrue((models / "m.gguf").is_file())
        self.assertFalse(org.exists())
        self.assertEqual(o.cred, {("Other app", 1), self.SNAP_OTHER})   # only the deleted folder's keys went

    def test_uninstall_never_offers_a_folder_the_app_did_not_make(self):
        to, org, _m = self._installed(created_by_app=False)
        o = FakeOps(self.td, answers=["y", "", ts.DELETE_WORD])
        self.assertEqual(ts.uninstall(o, to), 0)
        self.assertTrue(org.is_dir())
        self.assertFalse(any("DELETE" in s for s in o.said))
        self.assertIn(self.SNAP_MINE, o.cred)

    def test_uninstall_without_app_record_or_turtle_folder(self):
        # review M1: the toolkit's uninstall runs whatever app.json says and whether or not the Turtle folder exists
        to, org, _m = self._installed()
        (self.td / "local" / ts.APP / "app.json").unlink()
        o = FakeOps(self.td)
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertIn(["turtle", "uninstall"], o.ran)
        to, org, _m = self._installed()
        (self.td / "local" / ts.APP / "app.json").write_text("{damaged")
        o = FakeOps(self.td)
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertIn(["turtle", "uninstall"], o.ran)
        to, org, _m = self._installed()
        shutil.rmtree(org)
        o = FakeOps(self.td)
        self.assertEqual(ts.uninstall(o, to, yes=True), 0)
        self.assertEqual(o.ran, [["model", "stop"], ["turtle", "uninstall"]])

    def test_uninstall_stops_when_turtle_cannot_remove_everything(self):
        # review B1: the toolkit is the only thing that can remove Turtle's access settings: it must stay
        to, org, models = self._installed()
        o = FakeOps(self.td, answers=["y", "y", ts.DELETE_WORD])
        o.codes[("turtle", "uninstall")] = 2
        o.procs = [(20, str(to / ts.EXE))]
        self.assertEqual(ts.uninstall(o, to), 3)
        self.assertEqual(o.ran, [["model", "stop"], ["turtle", "uninstall"]])
        self.assertEqual(o.killed, [20])
        self.assertTrue(any("restart this PC" in x for x in o.said), o.said)
        self.assertTrue(any("NOT removed" in x for x in o.said), o.said)
        self.assertNotIn((ts.RUN_KEY, ts.RUN_VALUE), o.reg)        # a restart starts nothing of Turtle
        self.assertIn(("Coherent Turtle router/openai", 1), o.cred)
        self.assertIn(self.SNAP_MINE, o.cred)
        self.assertTrue((self.td / "menu" / ts.APP).is_dir())       # Uninstall stays in the Start menu
        self.assertTrue((self.td / "local" / ts.APP / "app.json").is_file())
        self.assertTrue((org / "task.txt").is_file() and (models / "m.gguf").is_file())
        self.assertEqual(o.recycled, [])
        self.assertTrue((to / "kit/bin/organism.py").is_file())
        o.codes[("turtle", "uninstall")] = 124                     # no answer in time: the same
        self.assertEqual(ts.uninstall(o, to), 3)

    def test_uninstall_from_the_download_refused(self):
        # review m2: the unzipped folder's Uninstall never acts on (or under) the installed copy
        to, org, _m = self._installed()
        o = FakeOps(self.td, answers=["y"])
        o.procs = [(20, str(to / ts.EXE))]
        self.assertEqual(ts.uninstall(o, self.payload), 1)
        self.assertEqual((o.ran, o.killed), ([], []))
        self.assertIn((ts.RUN_KEY, ts.RUN_VALUE), o.reg)
        self.assertEqual(len(o.cred), 5)
        self.assertTrue(any("not the installed one" in x and str(to) in x for x in o.said), o.said)
        shutil.rmtree(to)                                           # nothing installed: still nothing done
        o = FakeOps(self.td, answers=["y"])
        self.assertEqual(ts.uninstall(o, self.payload), 1)
        self.assertEqual(o.ran, [])

    def test_uninstall_without_toolkit_changes_nothing(self):
        to, org, _m = self._installed()
        shutil.rmtree(to / "kit" / "bin")
        o = FakeOps(self.td, answers=["y"])
        self.assertEqual(ts.uninstall(o, to), 1)
        self.assertEqual(o.ran, [])
        self.assertIn((ts.RUN_KEY, ts.RUN_VALUE), o.reg)
        self.assertTrue(any("Install this test build again" in x for x in o.said), o.said)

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


# ------------------------------------------------------------------ CI end-to-end helper (windows.yml, job app)
# python -B test_package.py e2e prepare --kit <installed kit> --state <out.json> --org <new> --org2 <new> --given <new>
#     Two real Turtle folders made with the installed toolkit (organism init, turtle on). For each, a real confined
#     command runs exactly as a task's turn is confined (winturn.probe_in_turn_jail: the turn token, its grants, the
#     person's PRIVATE places and AppData closed on this account); the first also gets a given folder. Checks that
#     they really are closed. Then the first folder's loop is started as the app starts it (`organism turtle ensure`)
#     and a marked task process (ORGANISM_TURN=<id>/...) is left running, both from the installed copy. The second
#     folder is NOT in app.json (review M1: uninstall must not depend on it). A snapshot key of the first folder is
#     saved (review M2: it must survive an uninstall that keeps the folder). What it made goes into --state.
# python -B test_package.py e2e check --kit <a toolkit that stays> --state <json>
#     After "Uninstall Coherent Turtle": no loop lock held, the task process gone, no access entry for Turtle's ids
#     and no Turtle label on any place recorded (PRIVATE places, AppData places, both Turtle folders, the given
#     folder) or on HKCU\Software\AppDataLow, no Coherent Turtle saved key left except the kept folder's snapshot
#     key, the Turtle folders still there. Exit 1 with one line per problem. Removes its snapshot key at the end.
def _e2e_paths(kit: Path) -> None:
    for sub in ("core/turtle", "lib", "lib/win"):
        sys.path.insert(0, str(kit / sub))


def _e2e_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORGANISM_")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    return env


def e2e_prepare(kit: Path, state: Path, org1: Path, org2: Path, given: Path) -> int:
    _e2e_paths(kit)
    import launch
    import slot
    import winjail as wj
    import winsecret
    import winturn
    import winundo
    env = _e2e_env()
    org = launch.organism(kit)

    def run(args, cwd, extra=None, timeout=600):
        r = subprocess.run(org + args, cwd=str(cwd), env={**env, **(extra or {})}, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        print(f"$ organism {' '.join(args)} -> {r.returncode}\n{(r.stdout + r.stderr)[-1500:]}", flush=True)
        if r.returncode != 0:
            raise SystemExit(f"e2e prepare: organism {' '.join(args)} failed ({r.returncode})")
        return r
    given.mkdir(parents=True)
    (given / "given.txt").write_text("a folder the person gave Turtle")
    out = {"kit": str(kit), "orgs": [], "given": str(given), "turns_sid": wj.turns_sid()}
    for root, folders in ((org1, [str(given)]), (org2, [])):
        run(["init", str(root), "--name", "Turtle", "--binder", "Do what the owner asks."], root.parent)
        run(["turtle", "on", "--local"], root, {"ORGANISM_ROOT": str(root)})
        oid, sd = slot.org_id(root), slot.state_dir(root)
        winturn._GRANTED.clear()                 # each Turtle folder as its own loop process would
        rc, said = winturn.probe_in_turn_jail(root, sd, kit, oid, [str(kit / ".tools" / "python" / "python.exe"),
                                                                   "-I", "-S", "-c", "print('confined ok')"], folders)
        print(f"confined command for {root.name}: {rc} {said.strip()[-300:]}", flush=True)
        if rc != 0 or "confined ok" not in said:
            raise SystemExit(f"e2e prepare: the confined command did not run for {root}")
        out["orgs"].append({"root": str(root), "id": oid, "sid": wj.turn_sid(oid), "state_dir": str(sd)})
    home = winturn.profile_home()
    places = [str(d) for d, _l in winturn.private_dirs(home, True)] + [str(d) for d in winturn.closed_places(home, kit)]
    out["places"] = places                       # may keep Windows' own Low label (LocalLow, Temp\\Low), not Turtle's
    out["given_folders"] = [str(org1), str(org2), str(given)]   # had no label before: must have none after
    turns = out["turns_sid"]
    docs = winturn._known_folder(winturn.KNOWN["Documents"]) or home / "Documents"
    roaming = home / "AppData" / "Roaming"
    bad = []
    if not wj.explicit_aces(docs, turns):
        bad.append(f"Documents is not closed to tasks ({docs})")
    if roaming.is_dir() and "NR" not in wj.label_of(roaming):
        bad.append("AppData\\Roaming has no no-read-up label")
    if not wj.explicit_aces(home / "AppData" / "Local", turns):
        bad.append("AppData\\Local has no deny for tasks")
    for p in (org1, given):
        if winundo.label_kind(wj.label_of(p)) != "low":
            bad.append(f"{p} has no Low label")
    if bad:                                      # else the uninstall check below would prove nothing
        raise SystemExit("e2e prepare: the turn's grants did not close what they should: " + "; ".join(bad))
    o1 = out["orgs"][0]
    snap = "Coherent Turtle snapshot keys/" + o1["id"]
    winsecret.cred_put(snap, b"e2e snapshot keys")
    out["snapshot_key"] = snap
    # the loop, started as the app starts it, and a task process
    run(["turtle", "ensure"], org1, {"ORGANISM_ROOT": str(org1)})
    lock = Path(o1["state_dir"]) / "loop.lock"
    t0, held_since = time.time(), None
    while time.time() - t0 < 180:
        if slot.flock_held(lock):
            held_since = held_since or time.time()
            if time.time() - held_since >= 10:
                break
        else:
            held_since = None
        time.sleep(1)
    else:
        log = org1 / "logs" / "turtle.log"
        raise SystemExit("e2e prepare: the loop did not start and stay up; its log:\n"
                         + (log.read_text(errors="replace")[-3000:] if log.is_file() else "(none)"))
    task = subprocess.Popen([str(kit / ".tools" / "python" / "python.exe"), "-I", "-c", "import time; time.sleep(1800)"],
                            cwd=str(org1), env={**env, slot.MARK: f"{o1['id']}/e2e-task"},
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=0x00000008 | 0x00000200)      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    out["task_pid"] = task.pid
    state.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"e2e prepare: 2 Turtle folders, PRIVATE places closed, loop running, task process {task.pid}", flush=True)
    return 0


def e2e_check(kit: Path, state: Path) -> int:
    _e2e_paths(kit)
    import slot
    import winjail as wj
    import winproc
    import winsecret
    import winturn
    import winundo
    st = json.loads(state.read_text(encoding="utf-8"))
    turns = st["turns_sid"]
    known = {turns} | {o["sid"] for o in st["orgs"]}
    bad = []
    for o in st["orgs"]:
        if slot.flock_held(Path(o["state_dir"]) / "loop.lock"):
            bad.append(f"a Turtle loop still runs for {o['root']}")
        if not Path(o["root"], ".organism", "organism.json").is_file():
            bad.append(f"the Turtle folder {o['root']} was touched")
    if st["task_pid"] in winproc.snapshot():
        bad.append(f"the Turtle task process {st['task_pid']} still runs")
    n = 0
    for p, given in [(x, False) for x in st["places"]] + [(x, True) for x in st["given_folders"]]:
        if not os.path.exists(p) or winundo.is_link(p):
            continue
        n += 1
        for sid in known:
            if wj.explicit_aces(p, sid):
                bad.append(f"{p}: still has Turtle's access entries for {sid}: {wj.explicit_aces(p, sid)}")
        lab = wj.label_of(p)
        kind = winundo.label_kind(lab)
        if kind == "private" or (given and kind):
            bad.append(f"{p}: still has Turtle's {kind} label ({lab})")
    try:
        if wj.explicit_aces(winturn.REG_LOW, turns, wj.REGISTRY_KEY):
            bad.append("HKCU\\Software\\AppDataLow still has Turtle's entry")
    except OSError:
        pass
    left = [t for t, _ty in ts.WinOps(kit).creds(ts.CRED_FILTER)]
    for t in left:
        if t != st["snapshot_key"] and t.startswith(ts.APP):
            bad.append(f"saved key {t!r} is still there")
    if st["snapshot_key"] not in left:
        bad.append("the kept Turtle folder's snapshot key was deleted (review M2)")
    winsecret.cred_delete(st["snapshot_key"])
    for b in bad:
        print("FAIL: " + b, flush=True)
    print(f"e2e check: {n} places checked, {len(bad)} problem(s)", flush=True)
    return 1 if bad else 0


def e2e_main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="test_package.py e2e")
    ap.add_argument("what", choices=("prepare", "check"))
    ap.add_argument("--kit", required=True, type=Path)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--org", type=Path)
    ap.add_argument("--org2", type=Path)
    ap.add_argument("--given", type=Path)
    a = ap.parse_args(argv)
    if a.what == "prepare":
        return e2e_prepare(a.kit.resolve(), a.state, a.org, a.org2, a.given)
    return e2e_check(a.kit.resolve(), a.state)


if __name__ == "__main__":
    if sys.argv[1:2] == ["e2e"]:
        sys.exit(e2e_main(sys.argv[2:]))
    unittest.main(verbosity=2)
