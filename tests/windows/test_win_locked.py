"""Gate (Windows CI, elevated runner = the install's one admin prompt): tasks without the internet, as the separate
tasks account (lib/win/winlocked.py).

  setup     the account + the firewall rule made from a password Turtle saved; status() says ready; the password
            file is gone after; a second setup (reinstall) works
  locked    a probe started AS the account in Turtle's kill-on-close job: internet by address and by name REFUSED,
            127.0.0.1 reached, the person's Documents and a Turtle private file REFUSED, the folder Turtle granted
            WRITTEN; ending the job ends it
  control   the person's own process still reaches the internet with the rule in place
  remove    account, rule and sign-in-screen entry gone; status() not ready
Skips when not elevated (a person's normal run); on CI it must run (fails if CI is set and it cannot).
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win")]

PROBE = r'''
import json, socket, sys
spec = json.load(open(sys.argv[1], encoding="utf-8"))
R = {"net": {}, "read": {}, "write": {}}
for h, p in spec["net"]:
    try:
        socket.create_connection((h, p), timeout=6).close(); R["net"][f"{h}:{p}"] = "CONNECTED"
    except OSError as e:
        R["net"][f"{h}:{p}"] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
for f in spec["read"]:
    try:
        open(f, "rb").read(10); R["read"][f] = "READ"
    except OSError as e:
        R["read"][f] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
for f in spec["write"]:
    try:
        open(f, "w").write("x"); R["write"][f] = "WROTE"
    except OSError as e:
        R["write"][f] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
open(spec["out"], "w", encoding="utf-8").write(json.dumps(R))
'''


def elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:      # noqa: BLE001
        return False


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Locked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not elevated():
            if os.environ.get("CI"):
                raise AssertionError("the locked-account gate must run elevated on CI")
            raise unittest.SkipTest("needs an elevated run (the install's admin step)")
        import winlocked
        import winsecret
        cls.wl, cls.ws = winlocked, winsecret
        cls.d = Path(tempfile.gettempdir()) / f"w8-locked-{os.urandom(3).hex()}"   # an ordinary folder, not 0o700
        cls.d.mkdir()
        cls.state = cls.d / "state"
        cls.state.mkdir(mode=0o700)
        pwf = winlocked.new_password(cls.state)
        try:
            cls.setup_out = winlocked.setup(pwf)
        finally:
            pwf.unlink()
        cls.pwf = pwf

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "wl", None):
            cls.removed = cls.wl.remove()
            cls.ws.cred_delete(cls.wl.CRED)
            shutil.rmtree(cls.d, ignore_errors=True)

    def test_1_setup_and_status(self):
        self.assertTrue(self.setup_out["ok"], self.setup_out)
        self.assertFalse(self.pwf.exists())
        st = self.wl.status()
        self.assertTrue(st["ready"], st)
        self.assertEqual(st["sid"], self.setup_out["sid"])
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, self.wl.USERLIST) as k:
            self.assertEqual(winreg.QueryValueEx(k, self.wl.ACCOUNT)[0], 0)     # not on the sign-in screen
        pwf = self.wl.new_password(self.state)                                 # setup again (a reinstall)
        try:
            self.assertTrue(self.wl.setup(pwf)["ok"])
        finally:
            pwf.unlink()
        self.assertTrue(self.wl.status()["ready"])

    def test_2_locked_process(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        port = srv.getsockname()[1]
        threading.Thread(target=lambda: [srv.accept()[0].close() for _ in range(8)], daemon=True).start()
        work = self.d / "organism"
        work.mkdir()
        docs = Path(os.environ["USERPROFILE"]) / "Documents"
        docs.mkdir(exist_ok=True)
        mine = docs / f"w8-locked-{os.urandom(3).hex()}.txt"
        mine.write_text("the person's file")
        priv = self.state / "second-secret.test"
        fd = os.open(priv, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        os.write(fd, b"secret")
        os.close(fd)
        probe = work / "probe.py"
        probe.write_text(PROBE, encoding="utf-8")
        out = work / "out.json"
        spec = work / "spec.json"
        spec.write_text(json.dumps({"net": [["1.1.1.1", 443], ["github.com", 443], ["127.0.0.1", port]],
                                    "read": [str(mine), str(priv)], "write": [str(work / "made.txt")],
                                    "out": str(out)}))
        L = self.wl.Locked()
        try:
            L.grant(work, "M")
            L.grant(Path(sys.executable).parent, "RX")
            env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
                   "TEMP": str(work), "TMP": str(work)}
            p = L.spawn([sys.executable, "-I", "-S", str(probe), str(spec)], cwd=str(work), env=env)
            self.assertEqual(p.wait(120), 0)
            r = json.loads(out.read_text())
            print("\nlocked probe: " + json.dumps(r), file=sys.stderr)
            self.assertTrue(r["net"]["1.1.1.1:443"].startswith("refused"), r)
            self.assertTrue(r["net"]["github.com:443"].startswith("refused"), r)
            self.assertEqual(r["net"][f"127.0.0.1:{port}"], "CONNECTED", r)
            for f, v in r["read"].items():
                self.assertTrue(v.startswith("refused"), (f, v))
            self.assertEqual(list(r["write"].values()), ["WROTE"], r)
            with self.assertRaises(RuntimeError):            # one process per locked job (see Locked.spawn)
                L.spawn([sys.executable, "-c", "pass"], cwd=str(work), env=env)
        finally:
            L.close()
            mine.unlink()
        # ending the job ends what the account started, children included
        L2 = self.wl.Locked()
        try:
            q = L2.spawn([sys.executable, "-I", "-S", "-c",
                          "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; "
                          "time.sleep(120)']); time.sleep(120)"], cwd=str(work), env=env)
            time.sleep(3)
            self.assertIsNone(q.poll())
            kids = L2.pids()
            self.assertGreaterEqual(len(kids), 2, kids)
        finally:
            L2.close()
        self.assertIsNotNone(q.wait(15))
        sys.path.insert(0, str(KIT / "lib"))
        import organism_proc as proc
        deadline = time.time() + 15
        while any(proc.alive(k) for k in kids) and time.time() < deadline:
            time.sleep(0.5)
        self.assertFalse(any(proc.alive(k) for k in kids), kids)
        # the person keeps the internet
        try:
            socket.create_connection(("1.1.1.1", 443), timeout=8).close()
            person = "CONNECTED"
        except OSError as e:
            person = f"refused {e}"
        self.assertEqual(person, "CONNECTED")
        srv.close()

    def test_2b_long_command_through_the_launcher(self):
        """CreateProcessWithLogonW refuses command lines over 1024 characters (a turn's OpenCode command carries its
        prompt; run 52122108116): spawn goes through lib/win/locked_exec.py, the child gets every argument exactly,
        its output reaches the given handle, the args file is gone, and the exit code comes back."""
        work = self.d / "long"
        work.mkdir()
        tmp = work / "tmp"
        tmp.mkdir()
        out = work / "out.json"
        long_arg = "word " * 400 + 'and "quotes" and a \\ backslash'
        code = ("import json, sys; json.dump(sys.argv[1:], open(sys.argv[1], 'w', encoding='utf-8')); "
                "print('printed by the task'); sys.exit(7)")
        L = self.wl.Locked()
        log = work / "log.txt"
        try:
            L.grant(work, "M")
            L.grant(Path(sys.executable).parent, "RX")
            L.grant(KIT / "lib" / "win", "RX")
            env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
                   "TEMP": str(tmp), "TMP": str(tmp)}
            with open(log, "wb") as lf:
                p = L.spawn([sys.executable, "-I", "-S", "-c", code, str(out), long_arg], cwd=str(work), env=env,
                            stdout=lf.fileno(), stderr=lf.fileno(), argdir=str(tmp))
                self.assertEqual(p.wait(120), 7)
        finally:
            L.close()
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), [str(out), long_arg])
        self.assertIn("printed by the task", log.read_text(errors="replace"))
        self.assertEqual(list(tmp.iterdir()), [], "the args file was not deleted")
        L3 = self.wl.Locked()
        try:
            with self.assertRaises(OSError):                 # too long and nowhere to put it: refused, not cut
                L3.spawn([sys.executable, "-c", "pass", "x" * 1100], cwd=str(work), env=env)
        finally:
            L3.close()

    def test_2c_folders_above_seen_not_opened(self):
        """Programs walk a path folder by folder (OpenCode lstat; run 52124796220: EPERM on C:\\Users\\<person>\\
        AppData). see_path lets the account read the attributes of each folder above, nothing more: lstat works on
        every one, listing the profile is still refused, and nothing below the folders changed (this folder only)."""
        work = self.d / "deep" / "er" / "organism"
        work.mkdir(parents=True)
        out = work / "out.json"
        prof = Path(os.environ["USERPROFILE"])
        code = ("import json, os, sys; r = {}\n"
                "for a in sys.argv[2:]:\n"
                "    try: os.lstat(a); r[a] = 'ok'\n"
                "    except OSError as e: r[a] = 'refused %s' % e.errno\n"
                "try: os.listdir(sys.argv[2]); r['list'] = 'LISTED'\n"
                "except OSError as e: r['list'] = 'refused %s' % e.errno\n"
                "json.dump(r, open(sys.argv[1], 'w'))")
        ups = [str(a) for a in work.parents if a != Path(a.anchor)]
        L = self.wl.Locked()
        try:
            L.grant(work, "M")
            L.grant(Path(sys.executable).parent, "RX")
            changed = L.see_path(work)
            type(self).seen_changed = changed
            print("\nsee_path changed: " + json.dumps(changed), file=sys.stderr)
            env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
                   "TEMP": str(work), "TMP": str(work)}
            p = L.spawn([sys.executable, "-I", "-S", "-c", code, str(out), str(prof), *ups], cwd=str(work), env=env)
            self.assertEqual(p.wait(120), 0)
        finally:
            L.close()
        r = json.loads(out.read_text())
        print("lstat as the account: " + json.dumps(r), file=sys.stderr)
        self.assertTrue(all(r[a] == "ok" for a in ups), r)
        self.assertTrue(r["list"].startswith("refused"), r)

    def test_2d_own_desktop_not_the_persons(self):
        """Review r2 B1: a process of the tasks account (Medium, another account) must never share the person's
        desktop (it could hook keys, take pictures of the screen, type into their windows). It runs on a window
        station and desktop of its own: its desktop is not Default, and the person's window station WinSta0 is
        refused to it."""
        work = self.d / "desk"
        work.mkdir()
        out = work / "out.json"
        code = ("import ctypes, json, sys\n"
                "u = ctypes.WinDLL('user32', use_last_error=True); k = ctypes.WinDLL('kernel32')\n"
                "r = {}\n"
                "h = u.OpenWindowStationW('WinSta0', False, 0x37F)\n"
                "r['open_winsta0'] = 'OPENED' if h else 'refused %d' % ctypes.get_last_error()\n"
                "d = u.GetThreadDesktop(k.GetCurrentThreadId())\n"
                "b = ctypes.create_unicode_buffer(256); n = ctypes.c_ulong()\n"
                "u.GetUserObjectInformationW(ctypes.c_void_p(d), 2, b, 512, ctypes.byref(n)); r['desktop'] = b.value\n"
                "dd = u.OpenDesktopW('Default', 0, False, 0x1 | 0x40 | 0x100)\n"
                "r['open_default'] = 'OPENED' if dd else 'refused %d' % ctypes.get_last_error()\n"
                "json.dump(r, open(sys.argv[1], 'w'))")
        L = self.wl.Locked()
        try:
            L.grant(work, "M")
            L.grant(Path(sys.executable).parent, "RX")
            env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
                   "TEMP": str(work), "TMP": str(work)}
            self.assertTrue(L.desktop and not L.desktop.lower().startswith("winsta0"), L.desktop)
            p = L.spawn([sys.executable, "-I", "-S", "-c", code, str(out)], cwd=str(work), env=env)
            self.assertEqual(p.wait(120), 0)
        finally:
            L.close()
        r = json.loads(out.read_text())
        print("\ntasks account desktop: " + json.dumps(r), file=sys.stderr)
        self.assertTrue(r["open_winsta0"].startswith("refused"), r)
        self.assertNotEqual(r["desktop"].lower(), "default", r)
        self.assertTrue(r["open_default"].startswith("refused"), r)

    def test_2e_turn_grants_go_back(self):
        """Review r2 M1: a folder granted for a turn is taken back when the turn closes (no lasting access to a
        turtle's folder or a folder the person took back); the journal forgets it."""
        work = self.d / "turnfolder"
        work.mkdir()
        L = self.wl.Locked()
        try:
            L.grant_for_turn(work)
            import winjail
            self.assertTrue(winjail.names_sid(str(work), L.sid))
        finally:
            L.close()
        self.assertFalse(winjail.names_sid(str(work), self.wl.account_sid()))
        j = self.wl._journal()
        d = json.loads(j.read_text(encoding="utf-8")) if j.is_file() else {}
        self.assertNotIn(str(work), d.get("granted") or [])

    def test_2f_a_file_made_for_one_turtle_stays_closed_to_the_next(self):
        """Review r3 D1: the account owns what it creates, and an owner may rewrite a file's access list. A locked
        turn on turtle A writes a file; after it, a locked turn on turtle B can neither read that file by its full path
        nor give itself access to it (the OWNER RIGHTS entry limits owners there to reading the list)."""
        a, b = self.d / "turtleA", self.d / "turtleB"
        a.mkdir()
        b.mkdir()
        secret = a / "made-by-task.txt"
        env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
               "TEMP": str(b), "TMP": str(b)}
        L1 = self.wl.Locked()
        try:
            L1.grant_for_turn(a)
            L1.grant(Path(sys.executable).parent, "RX")
            p = L1.spawn([sys.executable, "-I", "-S", "-c", "open(__import__('sys').argv[1], 'w').write('A data')",
                          str(secret)], cwd=str(a), env=env)
            self.assertEqual(p.wait(120), 0)
        finally:
            L1.close()
        self.assertEqual(secret.read_text(), "A data")
        out = b / "out.json"
        code = ("import json, subprocess, sys\n"
                "r = {}\n"
                "try: open(sys.argv[1]).read(); r['read'] = 'READ'\n"
                "except OSError as e: r['read'] = 'refused %s' % e.errno\n"
                "x = subprocess.run(['icacls', sys.argv[1], '/grant', '*' + sys.argv[3] + ':F'], capture_output=True)\n"
                "r['regrant_rc'] = x.returncode\n"
                "try: open(sys.argv[1]).read(); r['read_after'] = 'READ'\n"
                "except OSError as e: r['read_after'] = 'refused %s' % e.errno\n"
                "json.dump(r, open(sys.argv[2], 'w'))")
        L2 = self.wl.Locked()
        try:
            L2.grant_for_turn(b)
            p = L2.spawn([sys.executable, "-I", "-S", "-c", code, str(secret), str(out), L2.sid], cwd=str(b), env=env)
            self.assertEqual(p.wait(120), 0)
        finally:
            L2.close()
        r = json.loads(out.read_text())
        print("\nturtle B's task on A's file: " + json.dumps(r), file=sys.stderr)
        self.assertTrue(r["read"].startswith("refused"), r)
        self.assertNotEqual(r["regrant_rc"], 0, r)
        self.assertTrue(r["read_after"].startswith("refused"), r)

    def test_3_remove(self):
        f = self.wl.forget_entries()                       # the person's side first (2c left attributes entries)
        self.assertTrue(f["ok"], f)
        import winjail
        seen = getattr(type(self), "seen_changed", [])
        self.assertTrue(seen, "2c changed no folder above (nothing to forget was measured)")
        for a in seen:
            self.assertEqual(self.wl._explicit_for(winjail, a, f["sid"]), [], a)     # nothing of the account's left
        for a in (self.d / "turtleA", self.d / "turtleB"):
            self.assertEqual(self.wl._explicit_for(winjail, str(a), "OW"), [], a)
            self.assertEqual(self.wl._explicit_for(winjail, str(a), f["sid"]), [], a)
        r = self.wl.remove()
        self.assertTrue(r["ok"], r)
        self.assertIsNone(self.wl.account_sid())
        self.assertFalse(self.wl.status()["ready"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
