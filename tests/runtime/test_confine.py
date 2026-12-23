#!/usr/bin/env python3
"""Tests for core/turtle/confine.py (0.1.8 M1): running someone else's code (a returned part's check) confined.

On Linux these run the real layers (namespaces + Landlock + seccomp); they skip where the kernel lacks them. The macOS
layer is tested here only as generated text; its real test is the owner's Mac attack kit (`organism confine attack`).
Run from a folder outside the kit: python3 -u tests/runtime/test_confine.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "turtle"))
import confine  # noqa: E402
import confine_attack  # noqa: E402

LINUX_OK = sys.platform == "linux" and confine.landlock_abi() >= 1 and subprocess.run(
    ["unshare", "--user", "--net", "true"], capture_output=True).returncode == 0 if shutil.which("unshare") else False
NODE = shutil.which("node")


def part(files: dict) -> Path:
    d = Path(tempfile.mkdtemp(prefix="tconf-"))
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return d


class Static(unittest.TestCase):
    def test_programs(self):
        for bad in ("curl", "/usr/bin/curl", "osascript", "open", "launchctl", "perl", "ruby", "../python3"):
            with self.assertRaises(confine.Refused, msg=bad):
                confine.resolve_program(bad)
        kind, real = confine.resolve_program("python3")
        self.assertEqual(kind, "python3")
        self.assertTrue(os.path.isabs(real))

    def test_untrusted_program_path_is_never_run(self):
        """check round 1 B2: an absolute path named by a part is refused unless it is a trusted program, and the
        program is never executed outside the confinement to ask where it lives."""
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        evil = d / "bin" / "python3"
        evil.write_text("#!/bin/sh\ntouch %s/pwned\necho '[\"/\"]'\n" % d)
        evil.chmod(0o755)
        with self.assertRaises(confine.Refused):
            confine.resolve_program(str(evil))
        r = confine.run(None, [str(evil), "-c", "print(1)"], selftest=False)
        self.assertEqual(r["code"], confine.REFUSED)
        self.assertFalse((d / "pwned").exists())
        shutil.rmtree(d)

    def test_no_read_folder_inside_home(self):
        home = os.path.realpath(os.path.expanduser("~"))
        with self.assertRaises(confine.Refused):
            confine.program_reads("python3", os.path.join(home, ".local", "bin", "python3")) \
                if os.path.isdir(os.path.join(home, ".local")) else (_ for _ in ()).throw(confine.Refused("x"))
        self.assertTrue(confine._home_private(home))
        self.assertTrue(confine._home_private(os.path.dirname(home)))      # a folder that contains home
        self.assertFalse(confine._home_private("/usr"))

    def test_seccomp_program_shape(self):
        prog = confine._seccomp_filter()
        self.assertEqual(len(prog) % 8, 0)
        self.assertLess(len(prog) // 8, 255)        # every jump offset fits in one byte

    def test_mac_profile_is_deny_default(self):
        prof = confine.mac_profile("/private/var/folders/x/T/turtle-confine/c-1", ["/opt/py"], ["/opt/py/bin/python3"],
                                   fork=False)
        lines = prof.splitlines()
        self.assertEqual(lines[1], "(deny default)")
        self.assertNotIn("(allow default)", prof)
        self.assertNotIn("network", prof)                   # nothing about the network is allowed
        self.assertNotIn("process-fork", prof)              # --procs 1: no fork
        w = [x for x in lines if x.startswith("(allow file-write*")][0]
        self.assertIn('(subpath "/private/var/folders/x/T/turtle-confine/c-1")', w)
        self.assertNotIn("/Users", prof)
        self.assertNotIn("(global-name \"com.apple.pasteboard", prof)
        self.assertNotIn("(allow sysctl-read)", prof)               # sysctls by name only (no kern.proc*)
        self.assertNotIn("kern.proc", prof)
        self.assertNotIn("com.apple.system.logger", prof)
        self.assertIn("(allow process-fork)", confine.mac_profile("/s", [], ["/bin/sh"], fork=True))
        ex = [x for x in lines if x.startswith("(allow process-exec")][0]
        self.assertIn("/opt/py/bin/python3", ex)
        self.assertNotIn("osascript", prof)
        self.assertNotIn("launchctl", prof)

    # macOS 26 (25D125) aborts every process at start (SIGABRT, exit 134) when these are denied; owner kit v2 run.
    # The lines below are the v2 profile's sysctl/read rules verbatim: the startup check must FAIL on them.
    V2_RULES = ('(allow file-read* (subpath "/usr/lib") (subpath "/System") (literal "/dev/null") (subpath "/s"))\n'
                '(allow sysctl-read (sysctl-name-prefix "hw.") (sysctl-name-prefix "kern.os") '
                '(sysctl-name "kern.hostname") (sysctl-name "kern.secure_kernel"))\n')

    @staticmethod
    def _startup_ok(prof: str) -> bool:
        import re
        sysctl, root = set(), False
        for line in prof.splitlines():
            if line.startswith("(allow sysctl-read"):
                sysctl |= set(re.findall(r'\(sysctl-name "([^"]+)"\)', line))
            m = re.match(r"\(allow (file-read\*|file-read-data) (.*)\)$", line)
            if m and '(literal "/")' in m.group(2):
                root = True
        return {"security.mac.lockdown_mode_state", "kern.bootargs"} <= sysctl and root

    def test_mac_profile_lets_macos26_processes_start(self):
        self.assertFalse(self._startup_ok(self.V2_RULES))           # the v2 fault
        for fork in (False, True):
            prof = confine.mac_profile("/private/var/folders/x/T/turtle-confine/c-1", ["/opt/py"],
                                       ["/opt/py/bin/python3"], fork=fork)
            self.assertTrue(self._startup_ok(prof))
            lines = prof.splitlines()
            # reading "/" means its own entries only: never the whole disk
            self.assertNotIn('(subpath "/")', prof)
            self.assertIn('(allow file-read-data (literal "/"))', lines)
            self.assertIn('(allow sysctl-read (sysctl-name "security.mac.lockdown_mode_state") '
                          '(sysctl-name "kern.bootargs"))', lines)
            # write, network, exec boundaries unchanged
            w = [x for x in lines if "file-write" in x]
            self.assertEqual(w, ['(allow file-write* (subpath "/private/var/folders/x/T/turtle-confine/c-1") '
                                 '(literal "/dev/null") (literal "/dev/zero"))'])
            self.assertNotIn("network", prof)
            self.assertEqual([x for x in lines if "process-exec" in x], ['(allow process-exec (literal "/opt/py/bin/python3"))'])
            self.assertNotIn("(allow sysctl-read)", prof)
            self.assertNotIn("kern.proc", prof)
            self.assertEqual(lines[1], "(deny default)")

    def test_attack_summary_not_valid_when_nothing_runs(self):
        import contextlib, io
        saved = (confine.self_test, confine_attack.positive_control)
        try:
            for st_ok, pos_ok, want in ((False, True, "NOT VALID: nothing ran (self-test failed)"),
                                        (True, False, "NOT VALID: nothing ran (positive checks failed)"),
                                        (False, False, "NOT VALID: nothing ran (self-test failed / positive checks failed)")):
                confine.self_test = lambda st_ok=st_ok: {"ok": st_ok}
                confine_attack.positive_control = lambda py, pos_ok=pos_ok: pos_ok
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = confine_attack.main(["--only", "no-such-attack"])
                self.assertEqual(rc, 1)
                self.assertEqual(buf.getvalue().strip(), want)
                self.assertNotIn("BLOCKED", buf.getvalue())
            # a kit positive.json with a failed check also makes the run not valid
            bad = Path(tempfile.mkstemp(suffix=".json")[1])
            bad.write_text(json.dumps({"results": [{"case": "python compile", "ok": False}]}))
            confine.self_test = lambda: {"ok": True}
            confine_attack.positive_control = lambda py: True
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                confine_attack.main(["--only", "no-such-attack", "--positive", str(bad)])
            self.assertIn("NOT VALID", buf.getvalue())
            bad.unlink()
        finally:
            confine.self_test, confine_attack.positive_control = saved

    def test_profile_quotes_paths(self):
        prof = confine.mac_profile('/tmp/a"b) (allow default', [], ["/bin/sh"], fork=False)
        self.assertNotIn("\n(allow default", prof)
        self.assertIn('\\"', prof)

    def test_utils_have_no_escape_tools(self):
        for bad in ("curl", "wget", "nc", "ssh", "osascript", "open", "launchctl", "security", "pbpaste", "ps",
                    "sudo", "python3", "node", "perl", "screencapture"):
            self.assertNotIn(bad, confine.UTILS)

    def test_copy_in_leaves_links_out_and_caps(self):
        src = part({"a.txt": "a", "d/b.txt": "b"})
        os.symlink("/etc/passwd", src / "link")
        os.symlink(str(src / "d"), src / "dirlink")
        dst = Path(tempfile.mkdtemp())
        info = confine.copy_in(src, dst, 1 << 20, 10)
        self.assertEqual(sorted(info["left_out"]), ["dirlink", "link"])
        self.assertTrue((dst / "d" / "b.txt").is_file())
        self.assertFalse((dst / "link").exists())
        with self.assertRaises(confine.Refused):
            confine.copy_in(src, Path(tempfile.mkdtemp()), 1 << 20, 1)
        shutil.rmtree(src)
        shutil.rmtree(dst)

    def test_probe_detects_escapes_when_unconfined(self):
        """Non-degeneracy of the self-test: the same probe run WITHOUT the confinement must report escapes."""
        home = Path(tempfile.mkdtemp())
        (home / "secret").write_text("s")
        t = {"read_files": [str(home / "secret")], "list_dirs": [str(home)], "write_files": [str(home / "w")],
             "ports": [], "unix_sockets": [], "execs": [], "parent_pid": os.getpid()}
        d = Path(tempfile.mkdtemp())
        (d / "probe.py").write_text(confine.PROBE)
        r = subprocess.run([sys.executable, "-I", "probe.py", json.dumps(t)], cwd=d, capture_output=True, text=True)
        got = json.loads(r.stdout)
        self.assertEqual(got["read file 0"], "ALLOWED")
        self.assertEqual(got["list folder 0"], "ALLOWED")
        self.assertEqual(got["write outside 0"], "ALLOWED")
        self.assertEqual(got["signal another process"], "ALLOWED")
        shutil.rmtree(home)
        shutil.rmtree(d)

    def test_cli_limits(self):
        with self.assertRaises(SystemExit):
            confine._limits_from(["--time", "0"])
        with self.assertRaises(SystemExit):
            confine._limits_from(["--procs", "1000"])
        lim, rest = confine._limits_from(["--time", "5", "--x"])
        self.assertEqual(lim, {"time": 5})
        self.assertEqual(rest, ["--x"])

    def test_refuses_a_base_inside_home(self):
        old = os.environ.get("TURTLE_CONFINE_BASE")
        os.environ["TURTLE_CONFINE_BASE"] = str(Path.home() / ".cache" / "turtle-confine-test-base")
        try:
            r = confine.run(None, ["python3", "-c", "print(1)"], selftest=False)
            self.assertEqual(r["code"], confine.REFUSED)
            self.assertIn("inside the home", r["stderr"])
        finally:
            if old is None:
                os.environ.pop("TURTLE_CONFINE_BASE")
            else:
                os.environ["TURTLE_CONFINE_BASE"] = old
            shutil.rmtree(Path.home() / ".cache" / "turtle-confine-test-base", ignore_errors=True)


@unittest.skipUnless(LINUX_OK, "needs Linux with Landlock and unprivileged user namespaces")
class Linux(unittest.TestCase):
    def test_selftest_blocks_everything(self):
        st = confine.self_test()
        self.assertTrue(st["ok"], st)
        self.assertEqual(st["probes"]["SANITY"], "ok")
        self.assertGreaterEqual(len(st["probes"]), 8)

    def test_good_and_bad_checks(self):
        src = part({"src/calc.py": "def add(a, b):\n    return a + b\n", "bad.py": "def (:\n",
                    "check.sh": "#!/bin/sh\nls src >/dev/null && grep -q add src/calc.py && echo fine\n",
                    "tests/test_u.py": "import sys, unittest\nsys.path.insert(0, 'src')\nfrom calc import add\n"
                                       "class T(unittest.TestCase):\n    def test(self): self.assertEqual(add(1, 2), 3)\n"})
        r = confine.run(src, ["python3", "-m", "py_compile", "src/calc.py"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["selftest"]["ok"], True)
        r = confine.run(src, ["python3", "-m", "py_compile", "bad.py"], selftest=False)
        self.assertNotEqual(r["code"], 0)
        r = confine.run(src, ["python3", "-m", "unittest", "discover", "-s", "tests", "-q"], selftest=False)
        self.assertTrue(r["ok"], r)
        r = confine.run(src, ["sh", "check.sh"], selftest=False)
        self.assertTrue(r["ok"], r)
        # ordinary file work inside the scratch copy still works (round 2: chmod/copy were refused everywhere)
        r = confine.run(src, ["python3", "-c", "import shutil, os, threading\nshutil.copy('src/calc.py', 'c2.py')\n"
                                               "os.chmod('c2.py', 0o755)\nos.utime('c2.py', (1, 1))\n"
                                               "ts = [threading.Thread(target=lambda: None) for _ in range(64)]\n"
                                               "[t.start() for t in ts]; [t.join() for t in ts]\nprint('fine')"],
                        selftest=False)
        self.assertTrue(r["ok"], r)
        self.assertIn("fine", r["stdout"])
        self.assertFalse((src / "src" / "__pycache__").exists())       # the original is never written
        shutil.rmtree(src)

    @unittest.skipUnless(NODE, "node not installed")
    def test_node_check(self):
        src = part({"web/game.js": "function f(a) { return a + 1 }\n", "web/bad.js": "syntax error(\n"})
        self.assertTrue(confine.run(src, ["node", "--check", "web/game.js"], selftest=False)["ok"])
        self.assertFalse(confine.run(src, ["node", "--check", "web/bad.js"], selftest=False)["ok"])
        r = confine.run(src, ["node", "-e", "require('fs').readFileSync(require('os').homedir()+'/../../etc/shadow')"],
                        selftest=False)
        self.assertFalse(r["ok"])
        shutil.rmtree(src)

    def test_watchdog(self):
        src = part({"x": ""})
        r = confine.run(src, ["python3", "-c", "while True: pass"], {"time": 2}, selftest=False)
        self.assertEqual(r["code"], confine.KILLED)
        self.assertIn("longer than 2 s", r["killed"])
        big = "b = b'x' * (900 << 20); import time; time.sleep(20)"
        r = confine.run(src, ["python3", "-c", big],
                        {"mem": 300, "time": 30}, selftest=False)
        self.assertEqual(r["code"], confine.KILLED)
        self.assertIn("memory", r["killed"])
        many = "i=0; while [ $i -lt 10 ]; do sleep 20 & i=$((i+1)); done; wait"
        r = confine.run(src, ["sh", "-c", many],
                        {"procs": 4, "time": 30}, selftest=False)
        self.assertTrue(r["code"] != 0, r)
        r = confine.run(src, ["python3", "-c", "import time\nwith open('f','wb') as f:\n for i in range(300):\n"
                                               "  f.write(b'0' * (1 << 20)); f.flush(); time.sleep(0.01)"],
                        {"bytes": 20, "time": 30}, selftest=False)
        self.assertNotEqual(r["code"], 0)
        left = [p for p in confine._base_dir().iterdir() if p.name.startswith(("c-", "o-"))]
        self.assertEqual(left, [], "scratch folders are removed after every run")
        shutil.rmtree(src)

    def test_unallowed_program_never_runs(self):
        r = confine.run(None, ["curl", "https://example.com"], selftest=False)
        self.assertEqual(r["code"], confine.REFUSED)
        self.assertIn("not an allowed program", r["stderr"])

    def test_attack_suite(self):
        rc = confine_attack.main(["--out", os.devnull])
        self.assertEqual(rc, 0)

    def test_cli(self):
        src = part({"a.py": "print('hi')\n"})
        r = subprocess.run([sys.executable, str(KIT / "core" / "turtle" / "confine.py"), "run", "--dir", str(src),
                            "--json", "--", "python3", "a.py"], capture_output=True, text=True, cwd=tempfile.gettempdir())
        d = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(d["stdout"].strip(), "hi")
        r = subprocess.run([sys.executable, str(KIT / "core" / "turtle" / "confine.py"), "run", "--dir", str(src),
                            "--", "curl", "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, confine.REFUSED)
        shutil.rmtree(src)


if __name__ == "__main__":
    unittest.main(verbosity=1)
