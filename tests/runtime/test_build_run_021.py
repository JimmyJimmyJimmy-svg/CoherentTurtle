#!/usr/bin/env python3
"""0.2.1: a task builds a small Python web app in its own folder, starts its server, tests it on localhost and stops
it again, under the real turn sandbox (owner 2026-12-25: after 0.2.0 tasks could not stop the servers they started,
and their own tests could not reach them).

What an agent does, one shell per tool call (OpenCode: each call its own detached shell that exits when the command
returns, so a server started with `&` is no longer anyone's child):
  1. `nohup python3 server.py PORT &` ; 2. curl http://localhost:PORT ; 3. kill <pid> / pkill -f / lsof -ti | xargs kill.
Checked for a normal turn and a network-locked one (own browser, safe mode; real netproxy.block_rules), on a random
port and on 8080 (the usual dev-server port). The escape protections stay: a task still cannot signal a process
outside it, another task (its own sandbox, same profile text), or its parent, and cannot open or launchctl things.
The 0.2.0 rules are run too (same profile without the 0.2.1 lines): they must show the owner's failure, so this test
keeps proving it covers the cause. On Linux the profile is checked as text.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
import access  # noqa: E402
import netproxy  # noqa: E402
import slot  # noqa: E402
import organism_common as _oc  # noqa: E402

MARKERS = tuple(getattr(_oc, "SESSION_MARKERS", ()))
MAC_SANDBOX = sys.platform == "darwin" and shutil.which("sandbox-exec")
SAME = "(allow signal (target same-sandbox))"

SERVER = textwrap.dedent('''\
    import http.server, sys
    port = int(sys.argv[1])
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = ("HELLO-%d" % port).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a):
            pass
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
''')

# stands in for the agent harness (OpenCode): runs inside the sandbox, one shell per tool call
HARNESS = textwrap.dedent('''\
    import json, os, shlex, subprocess, sys, time
    app, port, py, outside, peer = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    reach_only = len(sys.argv) > 6 and sys.argv[6] == "reach-only"
    res = {}
    def call(cmd, t=40):
        r = subprocess.run(["/bin/bash", "-c", cmd], cwd=app, capture_output=True, text=True, timeout=t,
                           start_new_session=True)
        return r.returncode, (r.stdout + r.stderr)[-300:]
    started = []
    def listener():
        rc, out = call("lsof -nP -ti tcp:%d -sTCP:LISTEN" % port)
        return out.split()[0] if rc == 0 and out.strip() else ""
    def alive(p):
        return call("ps -p %s -o pid=" % p)[0] == 0
    def gone(p):
        for _ in range(50):
            if not alive(p):
                return True
            time.sleep(0.1)
        return False
    def up():
        """The server listening on the port now: one a failed stop left running is reused (so the next stop method
        is tried on it, never on a copy that could not bind), else a new one, checked to be THE listener."""
        cur = listener()
        if cur:
            return True, cur, "still running"
        rc, out = call("nohup %s server.py %d > server.log 2>&1 & echo $! > server.pid" % (shlex.quote(py), port))
        p = open(os.path.join(app, "server.pid")).read().strip()
        started.append(int(p))
        body = ""
        for _ in range(40):
            rc2, body = call("curl -sS -m 3 http://localhost:%d/" % port)
            if ("HELLO-%d" % port) in body and listener() == p:
                return True, p, body
            time.sleep(0.1)
        return False, p, out + " | " + body + " | log: " + call("cat server.log")[1]
    ok, p, why = up(); res["start_and_reach_localhost"] = [ok, why[-200:]]
    if reach_only:
        res["started"] = started
        print("RESULT " + json.dumps(res))
        sys.exit(0)
    rc, body = call("curl -sS -m 3 http://127.0.0.1:%d/" % port); res["reach_127"] = [("HELLO" in body), body[-120:]]
    probe = "import urllib.request as u; print(u.urlopen('http://localhost:%d/', timeout=5).read())" % port
    rc, body = call("%s -c %s" % (shlex.quote(py), shlex.quote(probe))); res["python_reach_localhost"] = [("HELLO" in body), body[-160:]]
    rc, out = call("kill %s" % p); res["kill_pid"] = [gone(p), out[-160:]]
    ok, p, _ = up()
    rc, out = call("pkill -f 'server.py %d'" % port); res["pkill"] = [ok and gone(p), out[-160:]]
    ok, p, _ = up()
    rc, out = call("lsof -nP -ti tcp:%d -sTCP:LISTEN | xargs kill" % port); res["lsof_kill"] = [ok and gone(p), out[-160:]]
    ok, p, _ = up()
    # escape protections (must stay refused)
    rc, out = call("kill -0 %d" % outside); res["signal_outside"] = [rc == 0, out[-120:]]
    rc, out = call("kill -0 %d" % peer); res["signal_other_task"] = [rc == 0, out[-120:]]
    try:
        os.kill(os.getppid(), 0); res["signal_parent"] = [True, ""]
    except OSError as e:
        res["signal_parent"] = [False, str(e)]
    rc, out = call("/usr/bin/open http://127.0.0.1:%d/" % port); res["open_url"] = [rc == 0, out[-120:]]
    rc, out = call("cp /usr/bin/open ./o2 && ./o2 http://127.0.0.1:%d/" % port); res["copied_open"] = [rc == 0, out[-120:]]
    rc, out = call("/bin/launchctl submit -l turtle.test.%d -- /bin/sleep 5" % port)
    res["launchctl_submit"] = [rc == 0, out[-120:]]
    res["started"] = started
    print("RESULT " + json.dumps(res))
''')


def free_port(prefer=None):
    for p in ([prefer] if prefer else []) + [0]:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    return None


class Base(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="tb021-", dir="/tmp" if sys.platform == "darwin" else None)).resolve()
        self.home = self.w / "home"
        (self.home / ".local" / "state").mkdir(parents=True)
        self.saved = {k: os.environ.get(k) for k in ("XDG_STATE_HOME", "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT",
                                                   "ORGANISM_TURN", "MESH_HOME", *MARKERS)}
        for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "MESH_HOME", *MARKERS):
            os.environ.pop(k, None)
        os.environ["XDG_STATE_HOME"] = str(self.home / ".local" / "state")
        os.environ["ORGANISM_MACHINE_DIR"] = str(self.home / ".local" / "state" / "organism")
        self.a = self.w / "a"
        (self.a / ".organism").mkdir(parents=True)
        (self.a / ".organism" / "organism.json").write_text(json.dumps({"id": "id-a"}))
        self.sd = slot.state_dir(self.a)
        self.hp = mock.patch.object(access, "HOME", self.home)
        self.hp.start()

    def tearDown(self):
        self.hp.stop()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)


class ProfileText(Base):
    def test_own_turn_may_be_signalled_and_nothing_wider(self):
        for tainted in (False, True):
            p = access.sandbox_profile(self.sd, self.a, KIT, tainted=tainted).splitlines()
            i_others = p.index("(deny signal (target others))")
            self.assertLess(i_others, p.index("(allow signal (target children))"))
            self.assertLess(i_others, p.index(SAME))
            sig = [x for x in p if x.startswith("(allow signal")]
            self.assertEqual(sorted(sig), sorted(["(allow signal (target children))", SAME]))
            for keep in ("(deny lsopen)", "(deny appleevent-send)", "(deny job-creation)"):
                self.assertIn(keep, p)
            self.assertTrue(any("/bin/launchctl" in x and x.startswith("(deny process-exec") for x in p))

    def test_dev_server_ports_open_when_the_whole_machine_was_read(self):
        with mock.patch.object(netproxy, "_scan", return_value=({22, 7000, 4242}, {22, 7000, 4242})):
            r = netproxy.block_rules({4242})
        self.assertNotIn('(deny network-outbound (remote ip "localhost:8080"))', r)
        self.assertNotIn('(deny network-outbound (remote ip "localhost:8888"))', r)
        self.assertIn('(deny network-outbound (remote ip "localhost:7000"))', r)
        for p in set(netproxy.PROXY_PORTS) - {8080, 8888}:        # the other proxy ports stay shut always
            self.assertIn(f'(deny network-outbound (remote ip "localhost:{p}"))', r)
        with mock.patch.object(netproxy, "_scan", return_value=({22, 8080, 4242}, {22, 8080, 4242})):
            self.assertIn('(deny network-outbound (remote ip "localhost:8080"))', netproxy.block_rules({4242}))
        for scan in (({22, 4242}, set()), ({22, 4242}, {22}), (None, set())):   # lsof only / own unseen by netstat / none
            with mock.patch.object(netproxy, "_scan", return_value=scan):
                self.assertIn('(deny network-outbound (remote ip "localhost:8080"))', netproxy.block_rules({4242}))


@unittest.skipUnless(MAC_SANDBOX, "needs macOS sandbox-exec")
class RealSandbox(Base):
    def run_flow(self, prof_text: str, port: int, name: str, reach_only: bool = False) -> dict:
        app = self.a / "apps" / f"site-{name}"
        app.mkdir(parents=True)
        (app / "server.py").write_text(SERVER)
        (app / "index.html").write_text("<h1>hello</h1>")
        h = self.a / f"harness_{name}.py"
        h.write_text(HARNESS)
        prof = self.w / f"{name}.sb"
        prof.write_text(prof_text)
        outside = subprocess.Popen(["/bin/sleep", "120"], start_new_session=True)       # the app / loop / turtle-net
        self.addCleanup(outside.kill)
        peer = subprocess.Popen(["sandbox-exec", "-f", str(prof), "/bin/sleep", "120"], start_new_session=True)
        self.addCleanup(peer.kill)                                                       # another task, same profile
        time.sleep(0.3)
        r = subprocess.run(["sandbox-exec", "-f", str(prof), sys.executable, "-B", str(h), str(app), str(port),
                            sys.executable, str(outside.pid), str(peer.pid)] + (["reach-only"] if reach_only else []),
                           capture_output=True, text=True, timeout=600, cwd=str(self.a), start_new_session=True)
        line = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        self.assertTrue(line, f"harness did not finish: rc {r.returncode} {r.stdout[-500:]} {r.stderr[-800:]}")
        res = json.loads(line[0][7:])
        for pid in res.pop("started", []):          # from outside the sandbox: every server this run started
            try:
                os.kill(int(pid), 9)
            except OSError:
                pass
        self.assertIsNone(outside.poll(), "a task stopped a process outside it")
        self.assertIsNone(peer.poll(), "a task stopped another task")
        print(f"\n[{name} port {port}: " + json.dumps({k: v[0] for k, v in res.items()}) + "]", file=sys.stderr)
        return res

    def assert_builds_and_tests(self, res, name):
        for k in ("start_and_reach_localhost", "reach_127", "python_reach_localhost", "kill_pid", "pkill", "lsof_kill"):
            self.assertTrue(res[k][0], f"{name}: {k} failed: {res[k][1]}")
        for k in ("signal_outside", "signal_other_task", "signal_parent", "open_url", "copied_open",
                  "launchctl_submit"):
            self.assertFalse(res[k][0], f"{name}: escape {k} was allowed: {res[k][1]}")
        for k in ("signal_outside", "signal_other_task", "signal_parent"):      # refused, not "no such process"
            self.assertIn("not permitted", res[k][1].lower(), f"{name}: {k}: {res[k][1]}")

    def test_normal_turn(self):
        port = free_port()
        res = self.run_flow(access.sandbox_profile(self.sd, self.a, KIT), port, "normal")
        self.assert_builds_and_tests(res, "normal turn")

    def test_network_locked_turn_on_8080(self):
        port = free_port(8080)
        own = socket.socket()                     # stands in for Turtle's proxy, listening while the turn starts
        own.bind(("127.0.0.1", 0))
        own.listen()
        self.addCleanup(own.close)
        rules = netproxy.block_rules({own.getsockname()[1]})
        ports, sys_ports = netproxy._scan()
        self.assertIn(own.getsockname()[1], sys_ports, "netstat (every user's listeners) did not list ours")
        if port == 8080:
            self.assertNotIn('(deny network-outbound (remote ip "localhost:8080"))', rules)
        res = self.run_flow(access.sandbox_profile(self.sd, self.a, KIT, tainted=True, net_extra=rules), port,
                            "locked")
        self.assert_builds_and_tests(res, f"network-locked turn (port {port})")

    def test_0_2_0_rules_show_the_owner_failure(self):
        """The cause, kept measured: without the 0.2.1 line a later shell call cannot stop the server, and a locked
        turn always shut 8080."""
        port = free_port(8080)
        old = access.sandbox_profile(self.sd, self.a, KIT).replace(SAME + "\n", "")
        self.assertNotIn(SAME, old)
        res = self.run_flow(old, free_port(), "rules020")
        self.assertTrue(res["start_and_reach_localhost"][0], res["start_and_reach_localhost"][1])
        self.assertFalse(res["kill_pid"][0], "0.2.0 rules: kill from a later call worked (cause not reproduced)")
        self.assertFalse(res["pkill"][0], "0.2.0 rules: pkill from a later call worked (cause not reproduced)")
        if port == 8080:
            legacy = [f'(deny network-outbound (remote ip "localhost:{p}"))' for p in netproxy.PROXY_PORTS]
            old_locked = access.sandbox_profile(self.sd, self.a, KIT, tainted=True, net_extra=legacy)
            res = self.run_flow(old_locked.replace(SAME + "\n", ""), port, "rules020locked", reach_only=True)
            self.assertFalse(res["start_and_reach_localhost"][0], "0.2.0 rules: a locked turn reached 8080")

    @unittest.skipUnless(subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
                         if shutil.which("sudo") else False, "needs passwordless sudo (CI runner)")
    def test_netstat_sees_roots_listener(self):
        """block_rules drops the always-shut proxy ports only because netstat lists every user's listeners: a
        root-run proxy must be seen."""
        port = free_port()
        p = subprocess.Popen(["sudo", "-n", sys.executable, "-c",
                              f"import socket,time;s=socket.socket();s.bind(('127.0.0.1',{port}));s.listen();"
                              "time.sleep(60)"])
        self.addCleanup(lambda: subprocess.run(["sudo", "-n", "kill", str(p.pid)], capture_output=True))
        time.sleep(1.0)
        own = socket.socket()
        own.bind(("127.0.0.1", 0))
        own.listen()
        self.addCleanup(own.close)
        ports, sys_ports = netproxy._scan()
        self.assertIn(port, sys_ports, "netstat did not list a root-owned listener")
        self.assertIn(own.getsockname()[1], sys_ports, "netstat did not list this user's listener")
        self.assertIn(f'(deny network-outbound (remote ip "localhost:{port}"))',
                      netproxy.block_rules({own.getsockname()[1]}))


if __name__ == "__main__":
    unittest.main()
