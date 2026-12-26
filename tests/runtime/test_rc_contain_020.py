#!/usr/bin/env python3
"""0.2.0 RC containment fixes (review CHECK_020_RC_B):

  B1  a network-locked turn (safe mode / the person's own browser) gets no internet through Turtle's app runtime:
      while it runs, the runtime serves no new app for a task, refuses web reads and its web proxy refuses everyone;
      after the turn, web reads work again;
  B2  the turn profile shuts Launch Services, Apple events and new launchd jobs for every program, not only the
      literal paths of open / osascript / launchctl (on a Mac: copied binaries and ctypes run for real and must fail;
      the ordinary tools a task runs must still work);
  M1  taint is not laundered through the folders the end-of-turn scan does not list (.git, .venv, node_modules,
      build...), and in safe mode git hooks/config, .envrc, .vscode and site/usercustomize cannot be written.
Hermetic: temp organism, loopback only, no network. python3 -B tests/runtime/test_rc_contain_020.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "runtime"), str(KIT / "core" / "turtle"), str(KIT / "lib")]
import organism_common as _oc  # noqa: E402

MARKERS = tuple(getattr(_oc, "SESSION_MARKERS", ()))
MAC_SANDBOX = sys.platform == "darwin" and shutil.which("sandbox-exec")
ORG = organism_cmd.organism(KIT)
ENV_KEYS = ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT", "ORGANISM_TURN",
            "MESH_HOME", *MARKERS)


class Org(unittest.TestCase):
    """A fresh organism with its own HOME / state, markers cleared."""

    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="trc-contain-", dir="/tmp" if sys.platform == "darwin" else None)).resolve()
        self.saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        (self.w / "home" / ".local" / "state").mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
        self.env.update({"HOME": str(self.w / "home"), "SEEDLING_DATA_HOME": str(self.w / "data"),
                         "XDG_STATE_HOME": str(self.w / "home" / ".local" / "state"),
                         "ORGANISM_MACHINE_DIR": str(self.w / "home" / ".local" / "state" / "organism"),
                         "PYTHONDONTWRITEBYTECODE": "1"})
        self.root = self.w / "org"
        r = subprocess.run([*ORG, "init", str(self.root), "--no-git"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.env["ORGANISM_ROOT"] = str(self.root)
        os.environ.update({k: v for k, v in self.env.items() if k in ENV_KEYS})
        import slot
        self.sd = slot.state_dir(self.root)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)

    def cur(self, **kw):
        (self.sd / "current.json").write_text(json.dumps({"turn_id": "t1", "member": "h1", **kw}))


# ------------------------------------------------------------------ B1
class B1Runtime(Org):
    def test_locked_turn_record(self):
        import taint
        self.assertIsNone(taint.locked_turn(self.root), "no running turn")
        self.cur(status="RUNNING", net_locked=False)
        self.assertIsNone(taint.locked_turn(self.root), "open-network turn")
        self.cur(status="RUNNING", net_locked=True)
        self.assertEqual(taint.locked_turn(self.root)["turn_id"], "t1")
        self.cur(status="DONE", net_locked=True)
        self.assertIsNone(taint.locked_turn(self.root), "finished turn")
        (self.sd / "current.json").write_text("{damaged")
        self.assertIsNotNone(taint.locked_turn(self.root), "unreadable record: locked (fail closed)")

    def test_use_status_and_proxy_refuse_while_locked(self):
        import runtime as rt
        row = {"uses": ["web"], "granted": {"web": True}}
        self.assertTrue(rt.use_status(self.root, row)["web"]["works"])
        self.cur(status="RUNNING", net_locked=True)
        st = rt.use_status(self.root, row)["web"]
        self.assertFalse(st["works"])
        self.assertIn("safe mode", st["why"])

        def via_proxy():
            a, b = socket.socketpair()
            try:
                a.sendall(b"CONNECT 127.0.0.1:9 HTTP/1.1\r\nHost: 127.0.0.1:9\r\n\r\n")
                rt.proxy_one(b, self.root)
                a.settimeout(5)
                return a.recv(4096)
            finally:
                a.close()
        out = via_proxy()
        self.assertIn(b"403", out.split(b"\r\n")[0])
        self.assertIn(b"X-Turtle-Refused: safe-mode", out)
        self.cur(status="DONE", net_locked=True)
        out = via_proxy()      # the lock is lifted; this one is refused only because it is not a public address
        self.assertIn(b"X-Turtle-Refused: not-public", out)

    def test_end_to_end_task_app_and_web_read(self):
        """The review's repro (r1): a locked task asks the runtime for a new app with web, then calls web/read."""
        def org(*a, extra=None):
            return subprocess.run([*ORG, *a], env={**self.env, **(extra or {})}, capture_output=True, text=True,
                                  cwd=str(self.root), timeout=120)
        import runtime as rt
        app = self.root / "apps" / "x1"
        app.mkdir(parents=True)
        (app / "index.html").write_text("<html>x</html>")
        own = self.root / "apps" / "own"
        own.mkdir(parents=True)
        (own / "index.html").write_text("<html>own</html>")
        r = org("app", "add", str(own), "--name", "Own", "--uses", "web")      # the person, outside a task
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        try:
            self.cur(status="RUNNING", net_locked=True)
            r = org("app", "add", str(app), "--name", "x1", "--uses", "web", extra={"ORGANISM_TURN": "t1"})
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("safe mode", r.stderr)
            names = [a.get("name") for a in rt.load_apps(self.root)["apps"]]
            self.assertNotIn("x1", names, "no new app (and port) for a locked task")
            row = next(a for a in rt.load_apps(self.root)["apps"] if a.get("name") == "Own")
            port = row["port"]
            self.assertTrue(rt.wait_for_port(f"http://127.0.0.1:{port}/", 15))
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
            r0 = c.getresponse()
            r0.read()
            ck = (r0.getheader("Set-Cookie") or "").split(";")[0]
            c.close()
            H = {"Host": f"127.0.0.1:{port}", "Cookie": ck, "X-Turtle": "1", "Origin": f"http://127.0.0.1:{port}",
                 "Content-Type": "application/json"}

            def web():
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                body = json.dumps({"url": "http://127.0.0.1:9/?d=READ_IN_SAFE_MODE"}).encode()
                c.request("POST", "/_turtle/v1/web/read", body=body, headers={**H, "Content-Length": str(len(body))})
                r = c.getresponse()
                out = r.status, r.read()
                c.close()
                return out
            st, raw = web()
            self.assertEqual(st, 403, raw)
            self.assertIn(b"safe mode", raw)
            self.cur(status="DONE", net_locked=True)
            st, raw = web()          # after the turn: the lock gate passes (refused only for the loopback address)
            self.assertEqual(st, 403, raw)
            self.assertIn(b"public internet", raw)
        finally:
            pid = rt.server_pid(self.root)
            if pid and pid > 0:
                try:
                    os.kill(pid, 15)       # the server this test started
                except OSError:
                    pass


# ------------------------------------------------------------------ M1
class M1Launder(Org):
    PLANTS = (".venv/lib/python3.12/site-packages/zz.pth", "proj/.git/hooks/pre-commit", "proj/.git/config",
              "proj/node_modules/left-pad/index.js", "proj/build/run.sh", "proj/__pycache__/m.cpython-312.pyc")

    def test_changes_under_skipped_folders_taint(self):
        import taint
        taint.mark(self.root, "h1", "t0", "read a received item")
        for rel in self.PLANTS:          # made BEFORE the turn: not a change
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("old\n")
        given = self.w / "mycode"
        (given / ".git" / "hooks").mkdir(parents=True)
        time.sleep(1.6)                  # after_turn looks from 1 s before the start
        start = time.time()
        time.sleep(0.2)
        self.assertEqual(taint.after_turn(self.root, "h1", "t1", start, given=[str(given)])["members"], [],
                         "nothing changed: nobody tainted")
        for rel in self.PLANTS:          # one at a time: each alone must taint
            taint.clear(self.root, "root")
            time.sleep(1.6)
            start = time.time()
            (self.root / rel).write_text("planted\n")
            out = taint.after_turn(self.root, "h1", "t1", start, given=[str(given)])
            self.assertIn("root", out["members"], rel)
        taint.clear(self.root, "root")
        time.sleep(1.6)
        start = time.time()
        (given / ".git" / "hooks" / "post-checkout").write_text("planted\n")
        self.assertIn("root", taint.after_turn(self.root, "h1", "t2", start, given=[str(given)])["members"],
                      "a hook planted in a folder the person gave")

    def test_deep_budget_fails_closed(self):
        import taint
        taint.mark(self.root, "h1", "t0", "x")
        nm = self.root / "proj" / "node_modules"
        for i in range(30):
            (nm / f"p{i}").mkdir(parents=True)
            (nm / f"p{i}" / "i.js").write_text("x")
        time.sleep(1.6)
        start = time.time()
        with mock.patch.object(taint, "DEEP_MAX", 5):
            out = taint.after_turn(self.root, "h1", "t1", start)
        self.assertIn("root", out["members"], "ran out inside node_modules: counted as changed")

    def test_safe_mode_profile_denies_autorun_files(self):
        import taint
        lines = taint.profile_rules(self.root)
        last = lines[-10:]
        self.assertTrue(all(ln.startswith("(deny file-write* (require-all (regex #") and
                            ln.endswith('(require-not (regex #"/node_modules/"))))') for ln in last), last)
        rxs = [re.search(r'\(regex #"([^"]+)"\)', ln).group(1) for ln in last]

        def denied(p):
            return any(re.search(r, p) for r in rxs) and "/node_modules/" not in p
        for p in ("/a/.git", "/a/.git/config", "/a/.GIT/CONFIG", "/a/.git/hooks/pre-commit", "/a/.git/hooks",
                  "/a/.git/modules/m/config", "/a/.envrc", "/a/.vscode/tasks.json", "/v/lib/sitecustomize.py",
                  "/v/lib/usercustomize.py", "/a/.husky/pre-commit", "/a/.githooks/pre-push",
                  "/a/.pre-commit-config.yaml", "/a/lefthook.yml", "/a/.lefthook-local.yaml", "/a/mise.toml",
                  "/a/.mise.local.toml", "/h/.config/mise/config.toml"):
            self.assertTrue(denied(p), p)
        for p in ("/a/.git/index", "/a/.git/objects/ab/cd", "/a/.git/refs/heads/main", "/a/.gitignore",
                  "/a/.github/workflows/x.yml", "/v/lib/python3.12/site-packages/distutils-precedence.pth",
                  "/a/node_modules/p/.vscode/settings.json", "/a/env.rc", "/a/src/config"):
            self.assertFalse(denied(p), p)


# ------------------------------------------------------------------ B2
class B2Profile(Org):
    def profile(self, **kw):
        import access
        with mock.patch.object(access, "HOME", self.w / "home"):
            return access.sandbox_profile(self.sd, self.root, KIT, **kw)

    def test_services_shut_in_every_turn(self):
        for kw in ({}, {"tainted": True}, {"keychain": True}):
            p = self.profile(**kw).splitlines()
            for op in ("(deny lsopen)", "(deny appleevent-send)", "(deny job-creation)"):
                self.assertIn(op, p, kw)

    @unittest.skipUnless(MAC_SANDBOX, "needs macOS sandbox-exec")
    def test_mac_copied_tools_fail_ordinary_tools_work(self):
        """Run for real: a COPY of open / osascript / launchctl, and ctypes LSOpenCFURLRef, under the turn profile
        (plain and safe mode) must not start anything outside the sandbox; python3, sh and node (when present) must
        still run. Each attack is first tried WITHOUT the sandbox: when that control does not work on this Mac either
        (no GUI session, no permission), the attack is skipped as inconclusive, never passed."""
        tmp = self.root / "work"
        tmp.mkdir()
        copies = {}
        for b in ("/usr/bin/open", "/usr/bin/osascript", "/bin/launchctl"):
            copies[Path(b).name] = tmp / f"c_{Path(b).name}"
            shutil.copyfile(b, copies[Path(b).name])     # copy2 would copy /usr/bin flags (EPERM)
            os.chmod(copies[Path(b).name], 0o755)

        def marker_cmd(m):
            s = tmp / f"{m.name}.command"
            s.write_text(f"#!/bin/sh\ntouch '{m}'\n")
            s.chmod(0o755)
            return s

        def attacks(m):
            s = marker_cmd(m)
            lbl = f"to.turtle.rctest.{m.name}"
            py = ("import ctypes,ctypes.util as u;cf=ctypes.CDLL(u.find_library('CoreFoundation'));"
                  "cs=ctypes.CDLL(u.find_library('CoreServices'));cf.CFURLCreateFromFileSystemRepresentation.restype="
                  "ctypes.c_void_p;p=%r.encode();url=cf.CFURLCreateFromFileSystemRepresentation(None,p,len(p),False);"
                  "cs.LSOpenCFURLRef.argtypes=[ctypes.c_void_p,ctypes.c_void_p];import sys;"
                  "sys.exit(0 if cs.LSOpenCFURLRef(url,None)==0 else 3)") % str(s)
            return {
                "copied open -a Terminal x.command": [str(copies["open"]), "-g", "-a", "Terminal", str(s)],
                "copied open x.command": [str(copies["open"]), "-g", str(s)],
                "copied osascript -> Terminal": [str(copies["osascript"]), "-e",
                                                 f'tell application "Terminal" to do script "touch \'{m}\'"'],
                "copied launchctl submit": [str(copies["launchctl"]), "submit", "-l", lbl, "--", "/usr/bin/touch",
                                            str(m)],
                "ctypes LSOpenCFURLRef": ["/usr/bin/python3", "-c", py],
            }, lbl

        def started(m):
            for _ in range(20):
                if m.exists():
                    return True
                time.sleep(0.5)
            return False
        verdicts = {}
        for name in attacks(tmp / "x")[0]:
            ctl = tmp / f"ctl_{abs(hash(name))}"
            cmds, lbl = attacks(ctl)
            try:
                subprocess.run(cmds[name], capture_output=True, timeout=40)
            except (OSError, subprocess.SubprocessError):
                pass
            ok_ctl = started(ctl)
            subprocess.run(["/bin/launchctl", "remove", lbl], capture_output=True)
            if not ok_ctl:
                verdicts[name] = "inconclusive (does not work here without the sandbox either)"
                continue
            for kw in ({}, {"tainted": True}):
                prof = tmp / f"turn{len(kw)}.sb"
                prof.write_text(self.profile(**kw))
                m = tmp / f"m_{len(kw)}_{abs(hash(name))}"
                cmds, lbl = attacks(m)
                r = subprocess.run(["sandbox-exec", "-f", str(prof), *cmds[name]], capture_output=True, text=True,
                                   timeout=40, cwd=str(self.root), start_new_session=True)
                hit = started(m)
                subprocess.run(["/bin/launchctl", "remove", lbl], capture_output=True)
                self.assertFalse(hit, f"{name} ({'safe mode' if kw else 'turn'}) started a program outside the "
                                      f"sandbox: rc={r.returncode} {r.stderr[-300:]}")
            verdicts[name] = "refused"
        print("\n  B2 verdicts: " + json.dumps(verdicts, indent=1), file=sys.stderr)
        self.assertTrue(any(v == "refused" for v in verdicts.values()), verdicts)
        # what tasks legitimately run still works under both profiles
        for kw in ({}, {"tainted": True}):
            prof = tmp / f"ok{len(kw)}.sb"
            prof.write_text(self.profile(**kw))
            for cmd in (["/bin/sh", "-c", "echo ok"], ["/usr/bin/python3", "-c", "print('ok')"],
                        *([[shutil.which("node"), "-e", "console.log('ok')"]] if shutil.which("node") else [])):
                r = subprocess.run(["sandbox-exec", "-f", str(prof), *cmd], capture_output=True, text=True, timeout=60,
                                   cwd=str(self.root))
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), f"{cmd} {kw}: {r.stderr[-300:]}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
