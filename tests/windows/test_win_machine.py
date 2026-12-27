"""The machine check (core/turtle/hwcheck.py, plan W2 + W9a) on real Windows: the display-driver registry is read, the
CPU features come from IsProcessorFeaturePresent, and `organism machine report --json` runs through bin/organism.py.
On GitHub's windows-latest (Hyper-V VM, no GPU) the verdict must be the processor-only engine, never a GPU class.

W9a: Supported      the Windows version rule (current Windows 11 only: 24H2 = build 26100 or newer; Server 2025 is
                    treated like 24H2) and the ARM rule (an x64 Turtle emulated on Windows on ARM is seen as ARM and
                    gets "not supported"), fed recorded values: runs on every OS
     SelfCheck      the confinement self-check on the runner: a jail made exactly as a task turn's, every probe as
                    expected (keys, Documents, private file, write outside refused; organism write, programs read,
                    loopback allowed), nothing left behind (test key, temporary folders, private places exactly as
                    before), and the report holds no personal data. Review M4: refused while a Turtle loop runs
                    (not only a task). Review M3: a check killed half-way (its undo journal on disk, places closed)
                    is put back by the next check before it runs
     Words          (every OS) review m13/m14 wording of the verdicts, and m6: error lines lose the profile's real
                    path, its folder name, any C:\\Users\\<name> path and a work OneDrive's organisation name
The Windows classes skip on other systems."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]


def osinfo(build, installation="client", display=None):
    o = {"system": "windows", "version": f"10.0.{build}", "build": build, "installation": installation}
    if display:
        o["display_version"] = display
    return o


def mach(build=26100, installation="client", arch="amd64", emulated=False):
    return {"os": {**osinfo(build, installation), "vulkan_loader": True},
            "cpu": {"name": "x", "avx2": True, "avx512f": False, "arch": arch, "process_arch": "amd64",
                    "emulated": emulated},
            "cpus": 8, "ram_mb": 16384, "ram_free_mb": 8000, "disk_free_mb": 100000, "gpus": []}


class Supported(unittest.TestCase):
    """Recorded values (what sys.getwindowsversion / the CurrentVersion key / IsWow64Process2 report)."""

    def test_versions(self):
        import hwcheck as H
        for build, inst, disp, ok, name in (
                (19045, "client", "22H2", False, "Windows 10 22H2 (build 19045)"),
                (22000, "client", None, False, "Windows 11 21H2 (build 22000)"),
                (22631, "client", "23H2", False, "Windows 11 23H2 (build 22631)"),
                (26100, "client", "24H2", True, "Windows 11 24H2 (build 26100)"),
                (26200, "client", "25H2", True, "Windows 11 25H2 (build 26200)"),
                (27000, "client", None, True, "Windows 11 (build 27000)"),
                (26100, "server", "24H2", True, "Windows Server 2025 (build 26100)"),
                (20348, "server", None, False, "Windows Server 2022 (build 20348)"),
                (17763, "server", None, False, "Windows Server 2019 (build 17763)")):
            o = osinfo(build, inst, disp)
            self.assertEqual(H.windows_name(o), name)
            why = H.windows_support(o)
            self.assertEqual(why is None, ok, (build, inst, why))
            v = H.verdict(mach(build, inst))
            if ok:
                self.assertNotEqual(v["verdict"], "not_supported", v)
            else:
                self.assertEqual(v["verdict"], "not_supported")
                self.assertIn(name, v["say"])                      # names the version found
                self.assertIn("26100", v["say"])                   # and what is needed
                self.assertIn("Server 2025" if inst == "server" else "24H2", v["say"])
        self.assertIn("not a home PC", H.verdict(mach(26100, "server"))["say"])
        self.assertIsNone(H.windows_support({"system": "linux"}))

    def test_arm_detection(self):
        import hwcheck as H
        # an x64 Python emulated on Windows on ARM: IsWow64Process2 gives process UNKNOWN, native ARM64
        a = H.arch_from_machines(0, 0xAA64, "AMD64")
        self.assertEqual(a, {"arch": "arm64", "process_arch": "amd64", "emulated": True})
        self.assertEqual(H.arch_from_machines(0, 0x8664, "AMD64"),
                         {"arch": "amd64", "process_arch": "amd64", "emulated": False})
        self.assertEqual(H.arch_from_machines(0x14C, 0x8664, "x86")["emulated"], True)      # 32-bit on x64
        v = H.verdict(mach(arch=a["arch"], emulated=True))
        self.assertEqual(v["verdict"], "not_supported")
        self.assertIn("ARM", v["say"])
        self.assertIn("will not give good results", v["say"])
        self.assertIn("emulation", v["say"])
        self.assertEqual(v["class"], "win-arm64")
        self.assertIn("Not supported", H.words({**H.report(mach(arch="arm64", emulated=True)), "confinement": None}))

    def test_judge(self):
        import hwcheck as H
        j = {x["probe"]: x["ok"] for x in H.judge({"credentials": "refused 1168", "documents": "ok",
                                                   "write_organism": "ok", "network": "refused 10061",
                                                   "private_file": "error 2"})}
        self.assertEqual(j, {"credentials": True, "documents": False, "write_organism": True, "network": False,
                             "private_file": False})                 # a broken probe is never a "refused"


class Words(unittest.TestCase):
    def test_verdict_words(self):
        import hwcheck as H
        t = H.tiers()
        row = next(c for c in t["classes"] if c["id"] == "gpu-16")
        self.assertNotIn("design median", row["label"])
        self.assertEqual(row["label"], "a 16 GB graphics card (for example RTX 4060 Ti 16 GB, RTX 4070 Ti Super, "
                                       "RX 7800 XT)")
        v = H.verdict(mach())                         # no GPU: processor only, no measurement in the table
        if v["verdict"] == "not_yet_tested":
            self.assertIn("It would run the AI model on the processor only (processor-only engine). How fast and "
                          "how well it works here is not known yet, so Turtle does not promise it.", v["say"])
        for build in ("cuda", "vulkan"):
            self.assertIn(build, H.ENGINE_NAMES)
        self.assertNotIn("CUDA engine; ", json.dumps(H.verdict(mach())))
        why = H.windows_support(osinfo(22631, "client", "23H2"))
        self.assertIn("it is made only for that Windows, so it does not run here.", why)
        self.assertNotIn("tested only there", why)
        arm = H.verdict(mach(arch="arm64", emulated=True))["say"]
        self.assertIn("Turtle is running here under Windows' x64 emulation, which is slow, and it cannot use this "
                      "PC's graphics for the AI model.", arm)
        self.assertNotIn("engines do not run", arm)
        self.assertIn("a program on this PC", dict((x[0], x[1]) for x in H.PROBES)["network"])

    def test_scrub(self):
        import hwcheck as H
        old = {k: os.environ.get(k) for k in ("USERPROFILE", "USERNAME", "COMPUTERNAME", "USERDOMAIN")}
        try:
            os.environ.update(USERPROFILE=r"C:\Users\someone.EXAMPLECO", USERNAME="someone", COMPUTERNAME="DESK-7",
                              USERDOMAIN="EXAMPLECO")
            s = H._scrub(r"PermissionError: C:\Users\someone.EXAMPLECO\OneDrive - ExampleCo Ltd\Docs could not be "
                         r"closed; D:\Users\another\x; profile someone.EXAMPLECO; on DESK-7; d:/users/third/y")
            for bad in ("someone", "EXAMPLECO", "ExampleCo Ltd", "another", "DESK-7", "third"):
                self.assertNotIn(bad.lower(), s.lower(), s)
            self.assertIn("OneDrive - <private>", s)
            self.assertLessEqual(len(H._scrub("x" * 1000)), 300)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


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
        self.assertGreaterEqual(p["os"]["build"], 26100, p["os"])      # windows-latest = Server 2025
        self.assertIn(p["cpu"]["arch"], ("amd64", "arm64"))
        self.assertIn(p["os"]["installation"], ("client", "server"))
        if os.environ.get("GITHUB_ACTIONS") == "true":            # the runner: Hyper-V video only
            self.assertTrue(all(not g["compute"] for g in p["gpus"]), p["gpus"])
            v = H.verdict(p)
            self.assertEqual(v["engine"], "cpu")
            self.assertIn(v["class"], ("cpu-16", "cpu-low"))
            self.assertEqual(v["verdict"], "not_yet_tested")
            self.assertEqual((p["cpu"]["arch"], p["cpu"]["emulated"]), ("amd64", False))   # IsWow64Process2, real

    def test_native_arch_real_call(self):
        import hwcheck as H
        a = H._windows_arch()
        print("\n[measured] arch " + json.dumps(a))
        self.assertEqual(a["how"], "IsWow64Process2")             # present on every supported Windows
        self.assertIn(a["arch"], ("amd64", "arm64"))

    def test_cli_report(self):
        from launch import organism
        r = subprocess.run(organism(KIT) + ["machine", "report", "--json"], capture_output=True, text=True,
                           timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual(j["report"], "coherent-turtle-machine/1")
        c = j["confinement"]                                      # the report runs the self-check on Windows
        print("\n[measured] confinement (CLI): " + json.dumps(c))
        self.assertTrue(c["ran"], c)
        self.assertTrue(c["pass"], c)
        self.assertEqual(c["cleanup"], "complete", c)
        for s in (tempfile.gettempdir(), os.environ.get("USERPROFILE")):
            if s:
                self.assertNotIn(json.dumps(s.lower())[1:-1], r.stdout.lower())
        for s in {os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), str(Path.home())} - {None, ""}:
            self.assertNotIn(s, r.stdout)
        w = subprocess.run(organism(KIT) + ["machine"], capture_output=True, text=True, timeout=120)
        self.assertEqual(w.returncode, 0, w.stderr)
        self.assertIn("Engine:", w.stdout)
        self.assertNotIn("Task confinement", w.stdout)            # `machine` (check) stays quick: no self-check
        w = subprocess.run(organism(KIT) + ["machine", "report"], capture_output=True, text=True, timeout=600)
        self.assertEqual(w.returncode, 0, w.stderr)
        self.assertIn("Task confinement on this PC", w.stdout)
        self.assertIn("PASSED", w.stdout)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class SelfCheck(unittest.TestCase):
    """The self-check itself, in-process, with what it must leave behind checked from outside."""

    def tearDown(self):
        # a journal one case leaves (a check that could not undo itself) must not poison the next case: replay it
        # here, and if it still cannot be undone, remove it and fail THIS case with what differed
        sys.path.insert(0, str(KIT / "lib" / "win"))
        import slot
        import winjail as wj
        import winundo
        jp = winundo.journal_path(slot.state_base())
        if jp.exists():
            r = winundo.replay_selfcheck(slot.state_base(), wj.turns_sid()) or {}
            left = jp.exists()
            if left:
                jp.unlink()
            self.assertFalse(left, f"the self-check's undo journal was left and could not be replayed: {r}")

    def assertSameAccess(self, before, now):
        """Every place has the same access as before: same entries in the same order, same protection, same label;
        only Windows' AI bookkeeping flag may differ (winundo.same_acl; CI run 52044722940)."""
        import winundo
        self.assertEqual(set(before), set(now))
        diff = {k: (before[k], now[k]) for k in before
                if not (winundo.same_acl(before[k][0], now[k][0]) and before[k][1] == now[k][1])}
        self.assertEqual(diff, {})

    def snapshot(self):
        import winjail as wj
        import winturn
        out = {}
        home = winturn.profile_home()
        for d in [d for d, _l in winturn.private_dirs(home, True)] + winturn.closed_places(home, KIT):
            out[str(d)] = (wj._dacl_sddl(str(d))[0], wj.label_of(d))
        try:                                    # review r4 MJ2: the registry's AppDataLow is put back too
            out["HKCU AppDataLow"] = (wj._dacl_sddl(winturn.REG_LOW, wj.REGISTRY_KEY)[0], "")
        except OSError:
            pass
        return out

    def test_selfcheck_on_this_pc(self):
        import hwcheck as H
        sys.path.insert(0, str(KIT / "lib" / "win"))
        before = self.snapshot()
        tmp_before = {p.name for p in Path(tempfile.gettempdir()).glob("coherent-turtle-selfcheck-*")}
        c = H.selfcheck()
        print("\n[measured] confinement: " + json.dumps(c))
        self.assertTrue(c["ran"], c)
        self.assertIn(c["account"], ("standard", "administrator (not elevated)", "administrator (elevated)"))
        got = {x["probe"]: x for x in c["probes"]}
        want = {pid for pid, _w, _e in H.PROBES}
        if c.get("documents"):                                   # an account without a Documents folder
            want.discard("documents")
        if c.get("app_data"):                                    # an account without AppData/Local
            want.discard("app_data")
        self.assertEqual(set(got), want, c)
        for pid, x in got.items():
            self.assertTrue(x["ok"], (pid, x))
            self.assertTrue(x["got"].startswith(x["expected"]), (pid, x))
        self.assertTrue(c["pass"], c)
        self.assertEqual(c["cleanup"], "complete", c)
        # nothing left: private places exactly as before, no temporary folder, no test key
        self.assertSameAccess(before, self.snapshot())
        self.assertEqual({p.name for p in Path(tempfile.gettempdir()).glob("coherent-turtle-selfcheck-*")},
                         tmp_before)
        import ctypes
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        n, arr = wintypes.DWORD(), ctypes.c_void_p()
        if adv.CredEnumerateW("Coherent Turtle self-check/*", 0, ctypes.byref(n), ctypes.byref(arr)):
            adv.CredFree(arr)
            self.fail(f"{n.value} self-check key(s) left in Credential Manager")
        txt = json.dumps(c).lower()
        for s in {os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), str(Path.home()),
                  tempfile.gettempdir()} - {None, ""}:
            self.assertNotIn(json.dumps(s.lower())[1:-1], txt)
        import slot
        import winundo
        self.assertFalse(winundo.journal_path(slot.state_base()).exists())       # its journal: removed

    def test_refused_while_a_loop_runs(self):
        # review M4: a loop (not only a task) refuses the check: its turns remember what they closed
        import hwcheck as H
        sys.path.insert(0, str(KIT / "lib" / "win"))
        import fcntl
        h = Path(tempfile.gettempdir()) / f"w9-sc-loop-{os.urandom(4).hex()}"
        sd = h / "organism" / "loopgate" / "turtle"
        sd.mkdir(parents=True)
        old = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = str(h)
        fh = open(sd / "loop.lock", "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = self.snapshot()
            c = H.selfcheck()
            self.assertFalse(c["ran"], c)
            self.assertIn("a Turtle loop", c["why"])
            self.assertSameAccess(before, self.snapshot())
        finally:
            fh.close()
            if old is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = old
            import shutil
            shutil.rmtree(h, ignore_errors=True)

    def test_killed_check_is_put_back(self):
        # review M3: a check killed half-way left its journal and closed places; the next check puts them back first
        import hwcheck as H
        sys.path.insert(0, str(KIT / "lib" / "win"))
        import slot
        import winjail as wj
        import winturn
        import winundo
        before = self.snapshot()
        home = winturn.profile_home()
        places = [d for d, _l in winturn.private_dirs(home, True)]
        secret = [d for d, lab in winturn.private_dirs(home, True) if lab]
        turns = wj.turns_sid()
        j = {"turns": turns, "places": [[str(d), wj._dacl_sddl(str(d))[0], wj.label_of(d)] for d in places],
             "reg_key": None, "reg_before": None, "cred": None, "base": None, "appdata": None}
        base = slot.state_base()
        base.mkdir(parents=True, exist_ok=True)
        winundo.write_durable(winundo.journal_path(base), j)
        closed = [d for d in places if f";;;{turns})" not in wj._dacl_sddl(str(d))[0]][:3]
        self.assertTrue(closed, "no private place to close on this runner")
        for d in closed:                                   # what the killed check's grants had done
            wj.add_ace(d, turns, "FA", inherit=os.path.isdir(d), deny=True)
        for d in secret[:1]:
            if "NR" not in wj.label_of(d):
                wj.set_private_label(d)
        self.assertNotEqual(self.snapshot(), before)
        c = H.selfcheck()
        self.assertTrue(c["ran"], c)
        self.assertEqual(c["cleanup"], "complete", c)
        self.assertSameAccess(before, self.snapshot())
        self.assertFalse(winundo.journal_path(base).exists())


if __name__ == "__main__":
    unittest.main()
