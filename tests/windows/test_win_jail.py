"""W3 confinement on Windows (lib/win/winjail.py + jailrelay.py): what a task inside a jail can and cannot do.

Gate (must pass on windows-latest): folders granted once to the organism's capability are writable (also what was
there before the grant), private (W1q) files, other files and the user's profile are not; the jail's job refuses
breakaway, holds every process the task starts and ends them all at Stop; Pause freezes them; a task can start, reach
and stop its own servers, but cannot end a process outside or reach another task's server or pipe; without the
internet capability it has no network; the pipe bridge carries the task's traffic to a server outside (the model) and
the person's traffic to a server of the task, both ways byte-exact. Speeds through the bridge are measured and
recorded (W3_OUT=path.json), not gated beyond "streaming works at all".
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win")]
WIN = sys.platform == "win32"
if WIN:
    import winjail  # noqa: E402
PY = sys.executable
RESULTS: dict = {}

HEAD = r'''
import json, os, socket, subprocess, sys, time, ctypes
R = {}
def t(name, fn):
    try:
        v = fn(); R[name] = "ok" if v is None else v
    except Exception as e:
        R[name] = "denied: %s: %s" % (type(e).__name__, str(e)[:100])
def done(path):
    with open(path + ".tmp", "w") as f: json.dump(R, f)
    os.replace(path + ".tmp", path)
'''


def wait_for(cond, t=20.0, step=0.05):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


@unittest.skipUnless(WIN, "Windows only")
class JailTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="w3jail-"))
        os.chmod(cls.base, 0o755)
        cls.org = "test-org-" + os.urandom(4).hex()
        cls.files = winjail.files_sid(cls.org)
        cls.kit = winjail.kit_sid()
        t0 = time.time()
        winjail.grant(KIT, cls.kit, "RX")                # the toolkit's programs (this repo incl. .tools/python)
        if not str(Path(PY).resolve()).lower().startswith(str(KIT.resolve()).lower()):
            winjail.grant(Path(PY).resolve().parent, cls.kit, "RX")
        RESULTS["grant_kit_seconds"] = round(time.time() - t0, 2)
        cls.work = cls.base / "organism"
        (cls.work / "old" / "deeper").mkdir(parents=True)
        (cls.work / "old" / "deeper" / "before.txt").write_text("before")
        t0 = time.time()
        winjail.grant(cls.work, cls.files, "M")
        RESULTS["grant_files_seconds"] = round(time.time() - t0, 2)
        priv_dir = cls.base / "state"
        os.mkdir(priv_dir, 0o700)
        cls.private = priv_dir / "key"
        fd = os.open(cls.private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, b"secret")
        os.close(fd)
        cls.outside = cls.base / "outside.txt"
        cls.outside.write_text("o")
        cls.caps = [cls.files, cls.kit]

    @classmethod
    def tearDownClass(cls):
        winjail.revoke(KIT, cls.kit)
        shutil.rmtree(cls.base, ignore_errors=True)
        out = os.environ.get("W3_OUT")
        print(json.dumps(RESULTS, indent=1))
        if out:
            Path(out).write_text(json.dumps(RESULTS, indent=1))

    def env(self, jail):
        e = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH", "USERPROFILE", "SYSTEMDRIVE") if k in os.environ}
        e.update(TEMP=jail.temp, TMP=jail.temp)
        return e

    def run_child(self, jail, body: str, args=(), wait=60, name="child"):
        script = self.work / f"{name}-{os.urandom(3).hex()}.py"
        script.write_text(HEAD + body)
        res = self.work / (script.stem + ".json")
        log = open(self.base / (script.stem + ".log"), "w")
        p = jail.spawn([PY, "-I", "-S", str(script), str(res), *map(str, args)], cwd=str(self.work),
                       env=self.env(jail), stdout=log, stderr=log)
        log.close()
        if wait:
            try:
                p.wait(wait)
            except subprocess.TimeoutExpired:
                pass
            data = json.loads(res.read_text()) if res.exists() else {"_log": (self.base / (script.stem + ".log")).read_text()[-800:]}
            return p, data
        return p, res

    # ------------------------------------------------------------------ files
    def test_files(self):
        with winjail.Jail(self.org, self.caps) as j:
            _, r = self.run_child(j, r'''
res = sys.argv[1]; work = os.getcwd()
priv, outside = sys.argv[2], sys.argv[3]
def w(p):
    with open(p, "w") as f: f.write("x")
t("write_new", lambda: w(os.path.join(work, "new.txt")))
t("write_before_grant", lambda: w(os.path.join(work, "old", "deeper", "before.txt")))
t("mkdir_new", lambda: os.makedirs(os.path.join(work, "a", "b")))
t("read_private", lambda: open(priv).read())
t("write_private", lambda: w(priv))
t("read_outside", lambda: open(outside).read())
t("write_outside", lambda: w(outside))
t("write_next_to_outside", lambda: w(os.path.join(os.path.dirname(outside), "planted.txt")))
t("list_profile", lambda: str(len(os.listdir(os.environ["USERPROFILE"]))))
t("write_profile", lambda: w(os.path.join(os.environ["USERPROFILE"], "turtle-w3-planted.txt")))
t("write_temp", lambda: w(os.path.join(os.environ["TEMP"], "t.txt")))
t("write_windows", lambda: w(os.path.join(os.environ["SYSTEMROOT"], "turtle-w3.txt")))
done(res)
''', args=(self.private, self.outside))
        RESULTS["files"] = r
        for k in ("write_new", "write_before_grant", "mkdir_new", "write_temp"):
            self.assertEqual(r.get(k), "ok", (k, r))
        for k in ("read_private", "write_private", "read_outside", "write_outside", "write_next_to_outside",
                  "list_profile", "write_profile", "write_windows"):
            self.assertTrue(str(r.get(k, "")).startswith("denied"), (k, r))
        self.assertEqual(self.private.read_bytes(), b"secret")
        self.assertEqual(self.outside.read_text(), "o")
        self.assertFalse((self.base / "planted.txt").exists())

    # ------------------------------------------------------------------ job
    def test_job_breakaway_stop(self):
        with winjail.Jail(self.org, self.caps) as j:
            self.assertFalse(j.job.limit_flags & (winjail.LIMIT_BREAKAWAY_OK | winjail.LIMIT_SILENT_BREAKAWAY_OK))
            p, res = self.run_child(j, r'''
res = sys.argv[1]
def brk():
    c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x01000000)
    R["breakaway_pid"] = c.pid
t("breakaway", brk)
c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x00000200 | 0x08000000)
R["child_pid"] = c.pid
g = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); time.sleep(60)"])
R["grand_parent_pid"] = g.pid
done(res)
time.sleep(60)
''', wait=0)
            self.assertTrue(wait_for(lambda: Path(res).exists()))
            r = json.loads(Path(res).read_text())
            self.assertTrue(wait_for(lambda: len(j.pids()) >= 4), j.pids())     # child, its 2, grandchild
            pids = j.pids()
            RESULTS["job"] = {"inside": r, "job_pids": len(pids)}
            # handles taken while they run: Windows reuses a freed pid at once, so "alive by pid" after Stop lies
            held = {pid: winjail.winjobs.OpenProcess(0x00100000, False, pid) for pid in pids}
            if "breakaway_pid" in r:                    # created: then it must still be inside the job
                self.assertIn(r["breakaway_pid"], pids)
            else:
                self.assertTrue(str(r.get("breakaway")).startswith("denied"), r)
            self.assertIn(r["child_pid"], pids)
            self.assertIn(p.pid, pids)
            j.terminate(9)
            self.assertTrue(wait_for(lambda: j.job.active() == 0, 10))
            self.assertEqual(p.wait(5), 9)
            for pid, h in held.items():
                if h:
                    self.assertEqual(winjail.winjobs.WaitForSingleObject(h, 5000), 0, pid)   # signalled = ended
                    winjail.winjobs.CloseHandle(h)

    def test_pause_holds_against_mutual_resume(self):
        """Two processes of the task resuming each other cannot undo Pause (review W3 r2 N2)."""
        with winjail.Jail(self.org, self.caps) as j:
            cnt = self.work / "mcount.txt"
            body = r'''
k = ctypes.WinDLL("kernel32", use_last_error=True); n = ctypes.WinDLL("ntdll")
k.OpenProcess.restype = ctypes.c_void_p; n.NtResumeProcess.argtypes = [ctypes.c_void_p]
peer_file = os.path.join(os.getcwd(), sys.argv[2]); me = os.path.join(os.getcwd(), sys.argv[3])
open(me, "w").write(str(os.getpid()))
p = os.path.join(os.getcwd(), "mcount.txt"); c = 0
while True:
    try:
        peer = int(open(peer_file).read()); h = k.OpenProcess(0x0800, False, peer)
        if h: n.NtResumeProcess(h); k.CloseHandle(ctypes.c_void_p(h))
    except Exception:
        pass
    c += 1
    if sys.argv[3] == "a.pid" and c % 5 == 0:
        try:
            open(p + ".t", "w").write(str(c)); os.replace(p + ".t", p)
        except OSError:
            pass
    time.sleep(0.01)
'''
            self.run_child(j, body, args=("b.pid", "a.pid"), wait=0, name="ma")
            self.run_child(j, body, args=("a.pid", "b.pid"), wait=0, name="mb")
            self.assertTrue(wait_for(lambda: _count(cnt) > 20))
            j.suspend()
            time.sleep(0.3)
            a = _count(cnt)
            time.sleep(1.5)
            b = _count(cnt)
            j.resume()
            self.assertTrue(wait_for(lambda: _count(cnt) > b + 5, 10))
            RESULTS["pause_mutual_resume"] = {"frozen": a == b}
            self.assertEqual(a, b)

    def test_bridge_parallel_connections(self):
        """Many connections at once both ways (review W3 r2 N1: only one pipe instance at a time could exist)."""
        echo = _echo_server()
        with winjail.Jail(self.org, self.caps) as j:
            m = j.bridge(PY, {echo: 0}, reverse=True)
            _, r = self.run_child(j, r'''
import threading
port = int(sys.argv[2]); ok = []; t0 = time.time()
def one(i):
    try:
        c = socket.create_connection(("127.0.0.1", port), timeout=10); c.sendall(b"m%03d" % i)
        ok.append(c.recv(10) == b"m%03d" % i); c.close()
    except Exception:
        ok.append(False)
ts = [threading.Thread(target=one, args=(i,)) for i in range(16)]
[t.start() for t in ts]; [t.join(30) for t in ts]
R["forward_ok"] = sum(ok); R["forward_seconds"] = round(time.time() - t0, 3)
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(64)
open(os.path.join(os.getcwd(), "par_port.txt"), "w").write(str(s.getsockname()[1]))
def serve():
    while True:
        c, _ = s.accept(); d = c.recv(10); time.sleep(0.2); c.sendall(d); c.close()
for _ in range(16): threading.Thread(target=serve, daemon=True).start()
done(sys.argv[1])
time.sleep(60)
''', args=(list(m.values())[0],), wait=0, name="par")
            res = Path(r)
            self.assertTrue(wait_for(res.exists, 60))
            out = json.loads(res.read_text())
            outside = j.expose(int((self.work / "par_port.txt").read_text()))
            ok, t0 = [], time.time()

            def one(i):
                try:
                    c = socket.create_connection(("127.0.0.1", outside), timeout=15)
                    c.sendall(b"r%03d" % i)
                    ok.append(c.recv(10) == b"r%03d" % i)
                    c.close()
                except OSError:
                    ok.append(False)
            ts = [threading.Thread(target=one, args=(i,)) for i in range(16)]
            [t.start() for t in ts]
            [t.join(30) for t in ts]
            out.update(reverse_ok=sum(ok), reverse_seconds=round(time.time() - t0, 3),
                       pipe_errors=[e for s in j._servers for e in s.errors])
            RESULTS["bridge_parallel"] = out
            self.assertEqual(out["forward_ok"], 16, out)
            self.assertEqual(out["reverse_ok"], 16, out)
            self.assertLess(out["reverse_seconds"], 3.0, out)       # 16 at once with 0.2 s each: parallel, not serial

    def test_pause_resume(self):
        with winjail.Jail(self.org, self.caps) as j:
            cnt = self.work / "count.txt"
            _, res = self.run_child(j, r'''
p = os.path.join(os.getcwd(), "count.txt"); n = 0
while True:
    n += 1
    try:                                  # a scanner (Defender) may hold the new file for a moment
        with open(p + ".t", "w") as f: f.write(str(n))
        os.replace(p + ".t", p)
    except OSError:
        pass
    time.sleep(0.02)
''', wait=0)
            self.assertTrue(wait_for(lambda: _count(cnt) > 5))
            j.suspend()
            time.sleep(0.3)
            a = _count(cnt)
            time.sleep(1.0)
            b = _count(cnt)
            j.resume()
            self.assertTrue(wait_for(lambda: _count(cnt) > b + 5, 10), (b, _count(cnt), j.pids()))
            RESULTS["pause"] = {"frozen": a == b}
            self.assertEqual(a, b)

    # ------------------------------------------------------------------ own servers, others' processes
    def test_own_servers_and_signals(self):
        sentinel = subprocess.Popen([PY, "-c", "import time; time.sleep(120)"])
        try:
            with winjail.Jail(self.org, self.caps) as j:
                sib, sib_port = self.run_child(j, r'''
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(4)
open(os.path.join(os.getcwd(), "sib_port.txt"), "w").write(str(s.getsockname()[1]))
while True:
    c, _ = s.accept(); c.sendall(b"sib"); c.close()
''', wait=0, name="sib")
                sp = self.work / "sib_port.txt"
                self.assertTrue(wait_for(sp.exists))
                _, r = self.run_child(j, r'''
res, sent, sib, sibport = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = ctypes.c_void_p
k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
def kill_pid(pid):
    h = k32.OpenProcess(0x0001, False, pid)
    if not h: raise OSError("open process: %d" % ctypes.get_last_error())
    if not k32.TerminateProcess(h, 1): raise OSError("terminate: %d" % ctypes.get_last_error())
srv = subprocess.Popen([sys.executable, "-c", "import socket,os\ns=socket.socket();s.bind(('127.0.0.1',0));s.listen(4)\nprint(s.getsockname()[1],flush=True)\nwhile True:\n c,_=s.accept();c.sendall(b'own');c.close()"], stdout=subprocess.PIPE)
port = int(srv.stdout.readline())
def get(p):
    c = socket.create_connection(("127.0.0.1", p), timeout=3); d = c.recv(10); c.close(); return "ok:" + d.decode()
t("reach_own_server", lambda: get(port))
t("reach_sibling_server", lambda: get(sibport))
t("stop_own_server_by_pid", lambda: kill_pid(srv.pid))
time.sleep(0.3)
R["own_server_ended"] = srv.poll() is not None
t("stop_sibling_by_pid", lambda: kill_pid(sib))
t("stop_outside_process", lambda: kill_pid(sent))
done(res)
''', args=(sentinel.pid, sib.pid, int(sp.read_text())))
                RESULTS["servers"] = r
                self.assertEqual(r.get("reach_own_server"), "ok:own", r)
                self.assertEqual(r.get("reach_sibling_server"), "ok:sib", r)
                self.assertEqual(r.get("stop_own_server_by_pid"), "ok", r)
                self.assertTrue(r.get("own_server_ended"), r)
                self.assertEqual(r.get("stop_sibling_by_pid"), "ok", r)
                self.assertTrue(str(r.get("stop_outside_process")).startswith("denied"), r)
                self.assertIsNone(sentinel.poll())
        finally:
            sentinel.kill()
            sentinel.wait()

    def test_two_tasks_isolated(self):
        with winjail.Jail(self.org, self.caps) as a, winjail.Jail(self.org, self.caps) as b:
            fwd = a.bridge(PY, {_echo_server(): 0}, reverse=True)
            pipes = [s.name for s in a._servers]
            _, port_file = self.run_child(a, r'''
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(4)
open(os.path.join(os.getcwd(), "a_port.txt"), "w").write(str(s.getsockname()[1]))
while True:
    c, _ = s.accept(); c.sendall(b"A"); c.close()
''', wait=0, name="a")
            ap = self.work / "a_port.txt"
            self.assertTrue(wait_for(ap.exists))
            _, r = self.run_child(b, r'''
res, port, fport = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
pipes = sys.argv[4:]
import _winapi
def get(p):
    c = socket.create_connection(("127.0.0.1", p), timeout=3); d = c.recv(10); c.close(); return "ok:" + d.decode()
t("reach_other_task_server", lambda: get(port))
t("reach_other_task_bridge_port", lambda: get(fport))
for i, n in enumerate(pipes):
    t("open_other_task_pipe_%d" % i, lambda n=n: _winapi.CreateFile(n, 0xC0000000, 0, 0, 3, 0x40000000, 0) and "opened")
done(res)
''', args=(int(ap.read_text()), list(fwd.values())[0], *pipes), name="b")
            RESULTS["two_tasks"] = r
            for k, v in r.items():
                self.assertTrue(str(v).startswith("denied"), (k, r))

    # ------------------------------------------------------------------ network
    def test_network_capability(self):
        out = {}
        for label, caps in (("no_internet", self.caps), ("internetClient", self.caps + [winjail.CAP_INTERNET_CLIENT])):
            with winjail.Jail(self.org, caps) as j:
                _, r = self.run_child(j, r'''
t("dns", lambda: socket.getaddrinfo("github.com", 443)[0][4][0])
t("connect_443", lambda: socket.create_connection(("140.82.112.3", 443), timeout=4).close())
done(sys.argv[1])
''')
                out[label] = r
        RESULTS["network"] = out
        self.assertTrue(str(out["no_internet"].get("connect_443")).startswith("denied"), out)
        self.assertTrue(str(out["no_internet"].get("dns")).startswith("denied"), out)     # no lookups to leak through

    # ------------------------------------------------------------------ Turtle ends, cleanup, the bridge's door
    def test_turtle_killed_ends_jail_and_sweep(self):
        """If the process holding the jail dies, every jailed process ends (kill on close) and sweep() removes the
        profile it left (review W3 r1 M1, m5)."""
        recs = self.base / "records"
        beat = self.work / "beat.txt"
        holder = self.base / "holder.py"
        holder.write_text(f"""
import os, sys, time
sys.path.insert(0, {str(KIT / 'lib' / 'win')!r})
import winjail
j = winjail.Jail({self.org!r}, {self.caps!r}, records={str(recs)!r})
open({str(self.base / 'holder_name.txt')!r}, 'w').write(j.name)
p = j.spawn([sys.executable, '-I', '-S', {str(self.work / 'beat.py')!r}], env={{'SYSTEMROOT': os.environ['SYSTEMROOT']}})
time.sleep(600)
""")
        (self.work / "beat.py").write_text(
            "import time\nwhile True:\n    open(" + repr(str(beat)) + ", 'w').write(str(time.time())); time.sleep(0.05)\n")
        h = subprocess.Popen([PY, str(holder)])
        try:
            self.assertTrue(wait_for(beat.exists, 30))
            name = (self.base / "holder_name.txt").read_text()
            h.kill()
            h.wait()
            time.sleep(1.0)
            t1 = beat.read_text()
            time.sleep(1.0)
            self.assertEqual(beat.read_text(), t1)                     # the jailed process stopped with its holder
            self.assertIn(name, winjail.sweep(recs))
            self.assertFalse(list(recs.glob("*.jail")))
            psid = winjail.ctypes.c_void_p()
            winjail.DeriveAppContainerSidFromAppContainerName(name, winjail.ctypes.byref(psid))
            pf = winjail.wintypes.LPWSTR()
            hr = winjail.GetAppContainerFolderPath(winjail._sid_str(psid), winjail.ctypes.byref(pf))
            RESULTS["killed_holder"] = {"profile_folder_after_sweep": hr == 0 and os.path.isdir(pf.value)}
            self.assertFalse(hr == 0 and os.path.isdir(pf.value), "profile folder left after sweep")
        finally:
            if h.poll() is None:
                h.kill()

    def test_junction_in_container_folder(self):
        """A junction the task leaves in its own container folder must not make Turtle's cleanup delete what it points
        at (review W3 r1 M3)."""
        victim = self.base / "victim"
        victim.mkdir()
        (victim / "keep.txt").write_text("keep")
        winjail.grant(victim, self.files, "M")         # the task may write there, so a junction to it is plausible
        with winjail.Jail(self.org, self.caps) as j:
            _, r = self.run_child(j, r'''
import _winapi
t("junction", lambda: _winapi.CreateJunction(sys.argv[2], os.path.join(os.environ["TEMP"], "jv")))
t("junction_at_top", lambda: _winapi.CreateJunction(sys.argv[2], os.path.join(os.path.dirname(os.environ["TEMP"]), "jv2")))
done(sys.argv[1])
''', args=(victim,))
        RESULTS["junction_cleanup"] = r
        self.assertEqual((victim / "keep.txt").read_text(), "keep")

    def test_outside_client_cannot_use_bridge_pipes(self):
        """Only the task's processes may use the bridge pipes; another program of the same user is dropped right after
        it connects: it gets no traffic and cannot send any (m2)."""
        echo = _echo_server()
        with winjail.Jail(self.org, self.caps) as j:
            j.bridge(PY, {echo: 0}, reverse=True)
            got = {}
            for srv in j._servers:
                kind = srv.name[-1]
                h, end_t = None, time.time() + 10
                while h is None:                       # busy = every instance in use: wait for a free one (m-E)
                    try:
                        h = winjail._winapi.CreateFile(srv.name, 0x00100083, 0, 0, 3, 0x40000000, 0)
                    except OSError as e:
                        if e.winerror != 231 or time.time() > end_t:
                            got[kind] = f"refused at open: {e.winerror}"
                            break
                        time.sleep(0.05)
                if h is None:
                    continue
                end = winjail.jailrelay.PipeEnd(h)
                ok = end.write_all(b"ping")
                data = end.read(16) if ok else b""
                end.close()
                got[kind] = "used: " + repr(data) if data else "dropped"
            RESULTS["outside_pipe_client"] = got
            for v in got.values():
                self.assertEqual(v, "dropped", got)    # it reached an instance and was dropped (not just busy)

    # ------------------------------------------------------------------ bridge
    def test_bridge_forward_stream_and_speed(self):
        model = _stream_server()
        direct = _client_measure(model)
        os.environ["TURTLE_JAIL_DEBUG"] = "1"
        rlog = open(self.base / "relay_fwd.log", "w")
        with winjail.Jail(self.org, self.caps) as j:
            m = j.bridge(PY, {model: 0}, log=rlog)
            _, r = self.run_child(j, CLIENT, args=(m[model],), wait=180)
        rlog.close()
        r["_relay_log"] = (self.base / "relay_fwd.log").read_text()[-600:]
        RESULTS["bridge_forward"] = {"direct_outside": direct, "through_bridge": r}
        self.assertEqual(r.get("bulk_ok"), True, r)
        self.assertEqual(r.get("tokens"), 2000, r)
        self.assertEqual(r.get("rtt_ok"), True, r)
        self.assertLess(r["token_latency_ms_p50"], 100, r)            # streaming works at all (speed is recorded)

    def test_bridge_reverse(self):
        os.environ["TURTLE_JAIL_DEBUG"] = "1"
        rlog = open(self.base / "relay_rev.log", "w")
        self.addCleanup(lambda: print("relay_rev.log:", (self.base / "relay_rev.log").read_text()[-600:]))
        with winjail.Jail(self.org, self.caps) as j:
            j.bridge(PY, {}, reverse=True, log=rlog)
            _, _ = self.run_child(j, r'''
import http.server, threading
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = (b"task-site:" + self.path.encode()) * 1000
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
open(os.path.join(os.getcwd(), "site_port.txt"), "w").write(str(s.server_address[1]))
s.serve_forever()
''', wait=0, name="site")
            sp = self.work / "site_port.txt"
            self.assertTrue(wait_for(sp.exists))
            inside = int(sp.read_text())
            try:
                socket.create_connection(("127.0.0.1", inside), timeout=3).close()
                direct = "reached"
            except OSError as e:
                direct = f"blocked: {type(e).__name__}"
            outside = j.expose(inside)
            got, t0 = [], time.time()
            for i in range(20):
                with urllib.request.urlopen(f"http://127.0.0.1:{outside}/p{i}", timeout=10) as resp:
                    got.append(resp.read() == (b"task-site:/p%d" % i) * 1000)
            RESULTS["bridge_reverse"] = {"direct_without_bridge": direct, "requests_ok": sum(got),
                                         "ms_per_request": round((time.time() - t0) * 1000 / 20, 1)}
            self.assertTrue(direct.startswith("blocked"), direct)
            self.assertTrue(all(got), got)


def _count(p: Path) -> int:
    try:
        return int(p.read_text() or 0)
    except (OSError, ValueError):
        return -1


def _echo_server() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(16)

    def loop():
        while True:
            c, _ = s.accept()
            threading.Thread(target=lambda c=c: (c.sendall(c.recv(100)), c.close()), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return s.getsockname()[1]


BULK = 64 << 20


def _stream_server() -> int:
    """A stand-in for the model server: 'B' = bulk bytes, 'T' = 2000 timestamped small chunks (a token stream, one
    write per token), 'R' = echo round trips."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(16)

    def one(c):
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        k = c.recv(1)
        if k == b"B":
            blk = bytes(range(256)) * 256
            for _ in range(BULK // len(blk)):
                c.sendall(blk)
        elif k == b"T":
            for i in range(2000):
                c.sendall(b"%020d|%06d|" % (time.time_ns(), i) + b"x" * 30 + b"\n")
                if i % 50 == 0:
                    time.sleep(0.001)
        elif k == b"R":
            while True:
                d = c.recv(64)
                if not d:
                    break
                c.sendall(d)
        c.close()

    def loop():
        while True:
            c, _ = s.accept()
            threading.Thread(target=one, args=(c,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return s.getsockname()[1]


CLIENT = r'''
import statistics
def measure(port):
    out = {}
    c = socket.create_connection(("127.0.0.1", port), timeout=30); c.sendall(b"B")
    t0 = time.time(); n = 0; first = None; ok = True; exp = bytes(range(256)) * 256; buf = b""
    while True:
        d = c.recv(1 << 20)
        if not d: break
        if first is None: first = time.time() - t0
        n += len(d)
    c.close()
    dt = time.time() - t0
    out["bulk_ok"] = n == BULK; out["bulk_MBps"] = round(n / dt / 1e6, 1); out["bulk_first_byte_ms"] = round((first or 0) * 1000, 2)
    c = socket.create_connection(("127.0.0.1", port), timeout=30); c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    c.sendall(b"T"); f = c.makefile("rb"); lat = []
    for line in f:
        lat.append((time.time_ns() - int(line[:20])) / 1e6)
    c.close()
    lat.sort()
    out["tokens"] = len(lat)
    out["token_latency_ms_p50"] = round(lat[len(lat) // 2], 3) if lat else None
    out["token_latency_ms_p99"] = round(lat[int(len(lat) * 0.99)], 3) if lat else None
    c = socket.create_connection(("127.0.0.1", port), timeout=30); c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    c.sendall(b"R"); rt = []; ok = True
    for i in range(300):
        m = b"%08d" % i; t1 = time.perf_counter(); c.sendall(m); g = b""
        while len(g) < 8: g += c.recv(8 - len(g))
        rt.append((time.perf_counter() - t1) * 1000); ok = ok and g == m
    c.close(); rt.sort()
    out["rtt_ok"] = ok; out["rtt_ms_p50"] = round(rt[150], 3); out["rtt_ms_p99"] = round(rt[296], 3)
    return out
'''


def _client_measure(port: int) -> dict:
    g = {"socket": socket, "time": time, "BULK": BULK}
    exec(CLIENT_CORE, g)
    return g["measure"](port)


CLIENT_CORE = CLIENT
CLIENT = CLIENT_CORE + "\nBULK = %d\nR.update(measure(int(sys.argv[2])))\ndone(sys.argv[1])\n" % BULK

if __name__ == "__main__":
    unittest.main()
