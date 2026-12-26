"""Process groups (lib/win/winjobs.py via seedling_win) and the Windows process backend (lib/win/winproc.py) on Windows.

What the toolkit relies on, measured, not assumed: a start_new_session child and everything it starts are one group from
their first instruction; killpg ends all of it; the group outlives its leader while a member runs and disappears with
its last member (keeper); a new session leaves the caller's group; a process in no group has pgid -1; organism_proc answers (environment
marker, argv, cwd, parent, start token, zombie state, ports, file holders) and the slot finds and sweeps a marked
process. Skips on other systems. Run with the toolkit's pinned Windows Python (seedling-win.pth loads lib/win).
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "turtle")]
PY = sys.executable


def wait_for(cond, t=10.0, step=0.05):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def gone(pid):
    try:
        os.kill(pid, 0)
        return False
    except ProcessLookupError:
        return True
    except PermissionError:
        return False


def spawn_tree(d, extra=""):
    """A group leader (new session) that starts a long-lived grandchild and writes its pid to d/kid."""
    kid = os.path.join(d, "kid")
    code = ("import subprocess,sys,time\n"
            f"k=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'])\n"
            f"open(r'{kid}.tmp','w').write(str(k.pid)); __import__('os').replace(r'{kid}.tmp', r'{kid}')\n"
            f"{extra}\n"
            "time.sleep(120)\n")
    p = subprocess.Popen([PY, "-c", code], start_new_session=True, stdin=subprocess.DEVNULL)
    assert wait_for(lambda: os.path.exists(kid)), "grandchild never started"
    return p, int(Path(kid).read_text())


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinJobs(unittest.TestCase):
    def setUp(self):
        import winjobs
        self.J = winjobs
        self.d = tempfile.mkdtemp()
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
            try:
                p.kill()
            except OSError:
                pass

    def tree(self, extra=""):
        p, k = spawn_tree(self.d, extra)
        self.procs.append(p)
        return p, k

    def test_layer_loaded(self):
        import seedling_win
        seedling_win.check()                       # the toolkit's entry gate passes
        self.assertEqual(os.killpg.__module__, "winjobs")
        self.assertEqual(subprocess.Popen._execute_child.__module__, "seedling_win")

    def test_signal_names(self):
        self.assertEqual(signal.SIGKILL, 9)
        self.assertEqual(signal.SIGHUP, signal.SIGBREAK)
        old = signal.signal(signal.SIGHUP, lambda *a: None)          # a real handler can be installed
        signal.signal(signal.SIGHUP, old)
        a = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        b = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        c = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.procs += [a, b, c]
        os.kill(a.pid, signal.SIGKILL)
        b.send_signal(signal.SIGKILL)
        c.send_signal(signal.SIGHUP)
        self.assertEqual(a.wait(10), 9)
        self.assertIsNotNone(b.wait(10))
        self.assertIsNotNone(c.wait(10))

    def test_group_from_first_instruction(self):
        # the child's very first statement asks for its own group: it must already lead one (created suspended,
        # assigned, then resumed: no window where it runs outside the group)
        r = subprocess.run([PY, "-c", "import os; print(os.getpgid(0) == os.getpid())"], start_new_session=True,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "True", r.stderr)

    def test_plain_popen_unchanged(self):
        p = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.procs.append(p)
        self.assertNotEqual(os.getpgid(p.pid), p.pid)              # leads no group: callers use os.kill on it
        self.assertFalse(self.J.exists(p.pid))                     # no group was made for it

    def test_killpg_ends_whole_tree(self):
        p, k = self.tree()
        self.assertEqual(os.getpgid(p.pid), p.pid)
        self.assertEqual(os.getpgid(k), p.pid)                     # the grandchild is in the leader's group
        self.assertEqual(sorted(self.J.members(p.pid)), sorted([p.pid, k]))   # the keeper is not a member
        os.killpg(p.pid, signal.SIGTERM)
        self.assertTrue(wait_for(lambda: gone(k)), "grandchild survived killpg")
        self.assertEqual(p.wait(10), signal.SIGTERM)               # exit code = the signal number (os.kill's rule)

    def test_group_outlives_leader_then_vanishes(self):
        p, k = self.tree(extra="sys.exit(0)")
        p.wait(30)
        self.assertFalse(gone(k))
        os.killpg(p.pid, 0)                                        # the group still exists: no error
        self.assertEqual(os.getpgid(k), p.pid)
        import organism_proc as proc
        self.assertEqual(proc.group_members(p.pid), [k])
        os.killpg(p.pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: gone(k)))
        # the keeper lets go once the job is empty: the name and the leader pid are released
        self.assertTrue(wait_for(lambda: not self.J.exists(p.pid), 15), "keeper kept an empty group")
        with self.assertRaises(ProcessLookupError):
            os.killpg(p.pid, 0)

    def test_listed_among_groups(self):
        p, k = self.tree(extra="sys.exit(0)")
        p.wait(30)
        self.assertIn(p.pid, self.J.groups())                      # found by name even with the leader gone
        self.assertEqual(self.J.table().get(k), p.pid)

    def test_measure_environment(self):
        import ctypes
        b = ctypes.c_int()
        ctypes.windll.kernel32.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(b))
        print(f"\n[measured] test process in a job: {bool(b.value)}; breakaway allowed: {self.J.breakaway_ok()}")

    def test_members_cannot_be_hidden_by_name(self):
        # review r2 M2: a task naming its process like a keeper must still count as a member of its group
        code = "import time; time.sleep(60)  # -I -S -B jobkeep.py"
        p = subprocess.Popen([PY, "-c", code, " -I -S -B ", "jobkeep.py"], start_new_session=True)
        self.procs.append(p)
        self.assertEqual(self.J.members(p.pid), [p.pid])

    def test_new_session_leaves_callers_group(self):
        inner = os.path.join(self.d, "inner")
        extra = ("import winjobs\n"
                 "q=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'], start_new_session=True)\n"
                 f"open(r'{inner}.tmp','w').write(str(q.pid)+' '+str(winjobs.breakaway_ok()))\n"
                 f"__import__('os').replace(r'{inner}.tmp', r'{inner}')")
        p, k = self.tree(extra=extra)
        self.assertTrue(wait_for(lambda: os.path.exists(inner)))
        qs, bk = Path(inner).read_text().split()
        q = int(qs)
        print(f"\n[measured] breakaway from inside a seedling group: {bk}")
        self.addCleanup(lambda: os.killpg(q, signal.SIGKILL) if not gone(q) else None)
        self.assertEqual(os.getpgid(q), q)                         # leads its own group either way
        os.killpg(p.pid, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: gone(k)))
        if bk == "True":                                           # POSIX: setsid left the caller's group
            self.assertNotIn(q, self.J.members(p.pid))
            time.sleep(1)
            self.assertFalse(gone(q), "a new session died with the group it left")
        else:                                                      # a foreign job refuses breakaway: nested
            self.assertTrue(wait_for(lambda: gone(q)))

    def test_group_of_exited_leader_without_members_vanishes(self):
        # leader starts a new session and exits: its own group must not be kept alive by that session or a keeper
        inner = os.path.join(self.d, "inner2")
        code = ("import subprocess,sys,winjobs\n"
                "q=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'], start_new_session=True)\n"
                f"open(r'{inner}','w').write(str(q.pid)+' '+str(winjobs.breakaway_ok()))\n")
        p = subprocess.Popen([PY, "-c", code], start_new_session=True)
        self.procs.append(p)
        p.wait(60)
        qs, bk = Path(inner).read_text().split()
        q = int(qs)
        self.addCleanup(lambda: os.killpg(q, signal.SIGKILL) if not gone(q) else None)
        if bk == "True":
            self.assertTrue(wait_for(lambda: not self.J.exists(p.pid), 15), "group kept after its last member")
        else:
            self.assertEqual(self.J.members(p.pid), [q])           # nested; the inner keeper is never listed

    def test_setsid_group_vanishes_after_exit(self):
        r = subprocess.run([PY, "-c", "import os; os.setsid(); print(os.getpid())"], capture_output=True, text=True,
                           timeout=60)
        pid = int(r.stdout.strip())
        self.assertTrue(wait_for(lambda: not self.J.exists(pid), 15), "setsid group outlived its only process")

    def test_join_before_first_instruction(self):
        # cmd /c exit lives a few milliseconds: if it ran before joining, the join would find it gone and Popen raise
        p, k = self.tree()
        for _ in range(40):
            subprocess.run(["cmd.exe", "/c", "exit"], process_group=p.pid, timeout=30)
        h = self.J.open_job(p.pid)
        buf = (__import__("ctypes").c_ubyte * 48)()
        self.assertTrue(self.J.QueryInformationJobObject(h, 1, buf, 48, None))
        self.J.CloseHandle(h)
        self.assertGreaterEqual(int.from_bytes(bytes(buf[36:40]), "little"), 42)    # TotalProcesses

    def test_failure_after_create_ends_child(self):
        flag = os.path.join(self.d, "ran")
        orig = self.J.make_group

        def boom(*a):
            raise OSError(5, "forced")
        self.J.make_group = boom
        try:
            with self.assertRaises(OSError):
                subprocess.Popen([PY, "-c", f"open(r'{flag}','w').write('x')"], start_new_session=True)
        finally:
            self.J.make_group = orig
        time.sleep(2)
        self.assertFalse(os.path.exists(flag), "the child ran although its group could not be made")

    def test_ungrouped_and_missing(self):
        self.assertEqual(os.getpgid(0), os.getpgid(os.getpid()))
        p = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.procs.append(p)
        self.assertEqual(os.getpgid(p.pid), self.J.NO_GROUP)
        with self.assertRaises(ProcessLookupError):                # POSIX: no group with that id -> ESRCH
            os.killpg(p.pid, signal.SIGTERM)
        self.assertIsNone(p.poll())                                # and the lone process was not touched
        with self.assertRaises(OSError):
            os.killpg(self.J.NO_GROUP, signal.SIGTERM)             # never "the caller's group"
        p.kill()
        p.wait(10)
        with self.assertRaises(ProcessLookupError):
            os.getpgid(999999999)

    def test_setsid_and_process_group(self):
        code = ("import os,subprocess,sys\n"
                "a = os.getpgid(0) == os.getpid()\n"
                "os.setsid()\n"
                "b = os.getpgid(0) == os.getpid()\n"
                "try:\n    os.setsid(); c = 'no error'\nexcept PermissionError:\n    c = 'EPERM'\n"
                "j = subprocess.Popen([sys.executable,'-c','import os; print(os.getpgid(0))'], process_group=os.getpid(),"
                " stdout=subprocess.PIPE, text=True)\n"
                "print(a, b, c, j.communicate()[0].strip() == str(os.getpid()))\n")
        r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "False True EPERM True", r.stderr)   # in no group before setsid

    def test_failed_group_leaves_nothing_running(self):
        # a stale group with the name the next child would get cannot exist while its keeper holds the pid; force
        # the failure path instead: joining a group that does not exist must refuse before anything runs
        with self.assertRaises(ProcessLookupError):
            subprocess.Popen([PY, "-c", "import time; time.sleep(60)"], process_group=999999)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WinProc(unittest.TestCase):
    def setUp(self):
        import organism_proc as proc
        self.P = proc
        self.d = tempfile.mkdtemp()
        self.kids = []

    def tearDown(self):
        for k in self.kids:
            try:
                k.kill()
                k.wait(10)
            except OSError:
                pass

    def child(self, code, **kw):
        p = subprocess.Popen([PY, "-c", code], **kw)
        self.kids.append(p)
        return p

    def test_backend_and_records(self):
        self.assertEqual(self.P.backend(), "windows")
        cwd = os.path.realpath(self.d)
        p = self.child("import time; time.sleep(60)", cwd=cwd, env={**os.environ, "ORGANISM_TURN": "wt/abc"})
        self.assertTrue(wait_for(lambda: self.P.environ(p.pid) and b"ORGANISM_TURN=wt/abc" in self.P.environ(p.pid)))
        e = self.P.environ(p.pid)
        self.assertIsNotNone(e, f"W1-env: params() notes {self.P._IMPL.W.FAILS[-3:] if hasattr(self.P, '_IMPL') else ''}")
        self.assertIn(b"ORGANISM_TURN=wt/abc\0", e)
        self.assertEqual(self.P.argv(p.pid)[1:], ["-c", "import time; time.sleep(60)"])
        self.assertEqual(os.path.normcase(self.P.cwd(p.pid)), os.path.normcase(cwd))
        self.assertEqual(self.P.ppid(p.pid), os.getpid())
        t = self.P.start_token(p.pid)
        self.assertTrue(t and t == self.P.start_token(p.pid))
        self.assertEqual(self.P.state(p.pid), "R")
        self.assertGreater(self.P.rss_kb(p.pid) or 0, 0)
        self.assertIn(p.pid, self.P.procs())
        self.assertEqual(self.P.procs()[p.pid]["ppid"], os.getpid())
        self.assertIn(p.pid, self.P.pids())
        self.assertTrue(self.P.exe(p.pid).lower().endswith(".exe"))
        p.kill()
        time.sleep(0.5)
        self.assertEqual(self.P.state(p.pid), "Z")                 # exited, Popen still holds it: POSIX zombie
        p.wait(10)
        self.assertFalse(self.P.alive(p.pid))

    def test_empty_environment(self):
        """A process started with no environment reads as an empty one (b"\\0"), never as unknown: the read accepts an
        empty block once two reads agree (review W6b-1 M4: a block being replaced also reads as zeros)."""
        ping = os.path.join(os.environ.get("SYSTEMROOT", "C:\\Windows"), "System32", "PING.EXE")
        p = subprocess.Popen([ping, "-n", "30", "127.0.0.1"], env={}, stdout=subprocess.DEVNULL)
        self.kids.append(p)
        got = []
        self.assertTrue(wait_for(lambda: got.append(self.P.environ(p.pid)) or got[-1] is not None, 5),
                        f"notes {self.P._IMPL.W.FAILS[-2:]}")
        self.assertEqual(got[-1], b"\0")

    def test_machine(self):
        m = self.P.memory()
        self.assertGreater(m["total_mb"], 1000)
        self.assertGreater(m["available_mb"], 0)
        b = self.P.boot_id()
        self.assertTrue(b.startswith("win-") and b == self.P.boot_id())
        self.assertGreaterEqual(self.P.cpu_seconds([os.getpid()]), 0.0)

    def test_ports(self):
        code = ("import socket,sys,time\ns=socket.socket(); s.bind(('127.0.0.1',0)); s.listen()\n"
                "print(s.getsockname()[1], flush=True); time.sleep(60)\n")
        p = self.child(code, stdout=subprocess.PIPE, text=True)
        port = int(p.stdout.readline())
        self.assertIn(port, self.P.listening_ports())
        self.assertEqual(self.P.port_pids(port), [p.pid])

    def test_ports_ipv6(self):
        code = ("import socket,sys,time\ns=socket.socket(socket.AF_INET6); s.bind(('::1',0)); s.listen()\n"
                "print(s.getsockname()[1], flush=True); time.sleep(60)\n")
        p = self.child(code, stdout=subprocess.PIPE, text=True)
        port = int(p.stdout.readline())
        self.assertIn(port, self.P.listening_ports())
        self.assertEqual(self.P.port_pids(port), [p.pid])

    def test_group_members_fast_path(self):
        p = self.child("import time; time.sleep(60)", start_new_session=True)
        self.assertEqual(self.P.group_members(p.pid), [p.pid])
        q = self.child("import time; time.sleep(60)")
        self.assertEqual(self.P.group_members(q.pid), [])          # leads no group
        self.assertEqual(self.P.procs()[q.pid]["pgid"], -1)

    def test_fd_holders(self):
        f = os.path.join(self.d, "held")
        Path(f).write_text("x")
        p = self.child(f"import time; fh=open(r'{f}'); print('ok', flush=True); time.sleep(60)",
                       stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), "ok")
        self.assertIn(p.pid, self.P.fd_holders(f))

    def test_slot_marked_and_sweep(self):
        import slot
        root = Path(self.d) / "org"
        (root / ".organism").mkdir(parents=True)
        (root / ".organism" / "organism.json").write_text(json.dumps({"id": "wintest"}))
        oid = slot.org_id(root)
        p = self.child("import time; time.sleep(60)", env={**os.environ, slot.MARK: f"{oid}/t1"},
                       start_new_session=True)
        self.assertTrue(wait_for(lambda: p.pid in slot.marked(root, "t1")))
        self.assertNotIn(p.pid, slot.marked(root, "t2"))
        found = slot.sweep(root, "t1", grace=2)
        self.assertIn(p.pid, found)
        self.assertIsNotNone(p.wait(10))
        self.assertEqual(slot.marked(root, "t1"), [])

    def test_slot_inherits_nothing_on_windows(self):
        import slot
        root = Path(self.d) / "org2"
        (root / ".organism").mkdir(parents=True)
        s = slot.try_take(root, "test", "t9")
        self.assertIsNotNone(s)
        try:
            self.assertEqual(s.inherit, ())
            self.assertTrue(slot.is_held(root))
        finally:
            s.release()
        self.assertFalse(slot.is_held(root))


if __name__ == "__main__":
    unittest.main()
