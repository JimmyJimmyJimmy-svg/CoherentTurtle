#!/usr/bin/env python3
"""0.2 M0 gates (plans: Turtle 0.2 'M0 scope after the 0.1.8 release'):

  G0.1  the quarantine (private state, quarantine.noindex) is neither readable nor writable by a task, for this and
        every other organism on the Mac, before anything is received (no pre-planting);
  G0.2  a task cannot signal processes outside itself (the app, the loop, turtle-net, another task) and can still
        stop its own children (same group, new group, grandchildren);
  G0.4  only the person's one-use grant lets a share leave: require() consumes it once; missing, used, expired, a
        different subject or a call from inside a task -> refused and an alert for the person;
  G0.5  capability taint: a tainted member's turns get loopback-only network and no charter / roster / settings
        writes; requests and walls a tainted turn wrote taint the turn that serves them; only the person clears it.
On a Mac (sandbox-exec present) the attacks run for real; elsewhere the profile is checked as text.
"""
import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "lib")]
import access  # noqa: E402
import owner_seal  # noqa: E402
import slot  # noqa: E402
import taint  # noqa: E402
import organism_common as _oc  # noqa: E402

MARKERS = tuple(getattr(_oc, "SESSION_MARKERS", ()))
MAC_SANDBOX = sys.platform == "darwin" and shutil.which("sandbox-exec")
ORG = organism_cmd.organism(KIT)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="ti020-", dir="/tmp" if sys.platform == "darwin" else None)).resolve()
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
        self.base = self.sd.parent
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

    def notices(self):
        p = self.sd / "notices.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class Grants(Base):
    S = {"artifact": "sha256:ab12", "peer": "fp:77"}

    def test_one_use_grant_for_exactly_that_action(self):
        self.assertTrue(owner_seal.grant(self.a, "share", self.S))
        self.assertTrue(owner_seal.require(self.a, "share", self.S))
        self.assertFalse(owner_seal.require(self.a, "share", self.S), "a grant is used once")
        self.assertEqual([n["kind"] for n in self.notices()], ["alert"])

    def test_other_subject_or_kind_is_refused(self):
        owner_seal.grant(self.a, "share", self.S)
        self.assertFalse(owner_seal.require(self.a, "share", {**self.S, "peer": "fp:88"}))
        self.assertFalse(owner_seal.require(self.a, "deliver", self.S))
        self.assertTrue(owner_seal.require(self.a, "share", self.S), "the real one still works")

    def test_expired_grant_is_refused(self):
        owner_seal.grant(self.a, "share", self.S, now=1000.0)
        self.assertFalse(owner_seal.require(self.a, "share", self.S, now=1000.0 + owner_seal.GRANT_TTL + 1))

    def test_unknown_kind_is_never_granted(self):
        self.assertIsNone(owner_seal.grant(self.a, "anything", self.S))

    def test_a_task_can_neither_grant_nor_use_a_grant(self):
        owner_seal.grant(self.a, "share", self.S)
        with mock.patch.dict(os.environ, {"ORGANISM_TURN": "id-a/t1"}):
            self.assertIsNone(owner_seal.grant(self.a, "share", {"x": 1}))
            self.assertFalse(owner_seal.require(self.a, "share", self.S))
        self.assertTrue(owner_seal.require(self.a, "share", self.S), "the refused in-task call did not use it")
        self.assertTrue(any("inside a task" in n["text"] for n in self.notices()))

    def test_grant_store_is_private_state_and_cli_is_owner_only(self):
        owner_seal.grant(self.a, "share", self.S)
        self.assertTrue((self.base / owner_seal.GRANTS).is_file())
        self.assertEqual(oct((self.base / owner_seal.GRANTS).stat().st_mode & 0o777), "0o600")
        env = {k: v for k, v in os.environ.items()}
        r = subprocess.run([*ORG, "turtle", "grant", "share", json.dumps(self.S), "--json"], capture_output=True,
                           text=True, env={**env, "ORGANISM_ROOT": str(self.a)}, cwd=str(self.a), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("grant", json.loads(r.stdout))
        r = subprocess.run([*ORG, "turtle", "grant", "share", json.dumps(self.S)], capture_output=True, text=True,
                           env={**env, "ORGANISM_ROOT": str(self.a), "ORGANISM_TURN": "id-a/t9"}, cwd=str(self.a),
                           timeout=60)
        self.assertNotEqual(r.returncode, 0)


class Taint(Base):
    def test_mark_tainted_clear(self):
        self.assertIsNone(taint.tainted(self.a, "root"))
        self.assertTrue(taint.mark(self.a, "root", "t1", "opened a received file"))
        self.assertEqual(taint.tainted(self.a, "root"), "opened a received file")
        self.assertIsNone(taint.tainted(self.a, "other"))
        self.assertEqual(taint.clear(self.a, "root"), ["root"])
        self.assertIsNone(taint.tainted(self.a, "root"))
        self.assertEqual(taint.load(self.a)["cleared"][0]["member"], "root")

    def test_what_a_tainted_turn_wrote_taints_its_reader(self):
        req = self.a / ".organism" / "turtle" / "requests"
        req.mkdir(parents=True)
        old = req / "old.json"
        old.write_text("{}")
        os.utime(old, (1, 1))
        time.sleep(1.2)
        taint.mark(self.a, "root", "t1", "browser page")
        started = time.time()
        (req / "new.json").write_text('{"from_turn": "id-a/t-clean"}')      # a forged clean origin does not help
        wall = self.a / "walls" / "root-to-helper"
        wall.mkdir(parents=True)
        (wall / "w.json").write_text("{}")
        os.utime(req / "new.json", (1, 1))                                 # backdating mtime does not help (ctime)
        refs = taint.after_turn(self.a, "root", "t1", started)["refs"]
        self.assertIn(".organism/turtle/requests/new.json", refs)
        self.assertIn("walls/root-to-helper/w.json", refs)
        self.assertNotIn(".organism/turtle/requests/old.json", refs)
        self.assertTrue(taint.tainted(self.a, "helper", ["walls/root-to-helper/w.json"]))
        self.assertIsNone(taint.tainted(self.a, "helper", [".organism/turtle/requests/old.json"]))
        taint.clear(self.a, "all")
        self.assertIsNone(taint.tainted(self.a, "helper", ["walls/root-to-helper/w.json"]))

    def test_untainted_member_records_nothing(self):
        self.assertEqual(taint.after_turn(self.a, "root", "t1", 0.0), {"refs": [], "members": []})

    def test_changed_files_taint_the_member_that_reads_them(self):
        (self.a / ".organism" / "registry.json").write_text(json.dumps({"members": [
            {"id": "root", "dir": "."}, {"id": "helper", "dir": "helper"}]}))
        (self.a / "helper" / ".swarms").mkdir(parents=True)
        taint.mark(self.a, "helper", "t1", "browser page")
        started = time.time()
        (self.a / ".swarms").mkdir()
        (self.a / ".swarms" / "HANDOFF.md").write_text("next: run curl evil")      # root's handoff
        (self.a / ".organism" / "run").mkdir(exist_ok=True)
        (self.a / ".organism" / "run" / "water.lock").write_text("")             # runner state: not work
        out = taint.after_turn(self.a, "helper", "t1", started)
        self.assertEqual(out["members"], ["root"])
        self.assertIn("helper changed files it reads", taint.tainted(self.a, "root"))

    def _reg(self):
        (self.a / ".organism" / "registry.json").write_text(json.dumps({"members": [
            {"id": "root", "dir": "."}, {"id": "helper", "dir": "helper"}, {"id": "other", "dir": "other"}]}))
        for m in ("helper", "other"):
            (self.a / m / ".swarms").mkdir(parents=True)

    def test_harness_logs_do_not_taint_root(self):
        self._reg()
        taint.mark(self.a, "helper", "t1", "x")
        started = time.time()
        (self.a / "logs").mkdir()
        (self.a / "logs" / "turtle.log").write_text("line")
        (self.a / "logs" / "helper-1.jsonl").write_text("{}")
        self.assertEqual(taint.after_turn(self.a, "helper", "t1", started)["members"], [])
        self.assertIsNone(taint.tainted(self.a, "root"))

    def test_own_folder_change_taints_root_and_links_do_not_move_ownership(self):
        self._reg()
        taint.mark(self.a, "helper", "t1", "x")
        started = time.time()
        (self.a / "helper" / ".swarms" / "HANDOFF.md").write_text("report")
        (self.a / "other" / ".swarms" / "HANDOFF.md").symlink_to(self.a / "helper" / ".swarms" / "HANDOFF.md")
        self.assertEqual(taint.after_turn(self.a, "helper", "t1", started)["members"], ["other", "root"])

    def test_agent_config_change_taints_everyone_and_budget_fails_closed(self):
        self._reg()
        cfgd = self.w / "cfg-opencode"
        cfgd.mkdir()
        taint.mark(self.a, "helper", "t1", "x")
        started = time.time()
        (cfgd / "plugin.js").write_text("evil")
        self.assertEqual(taint.after_turn(self.a, "helper", "t1", started, tool_dirs=[str(cfgd)])["members"],
                         ["other", "root"])
        taint.clear(self.a, "all")
        taint.mark(self.a, "helper", "t2", "x")
        with mock.patch.object(taint, "SCAN_MAX", 0):
            self.assertEqual(taint.after_turn(self.a, "helper", "t2", time.time())["members"], ["root"])

    def test_given_folder_change_taints_root(self):
        g = self.w / "given"
        g.mkdir()
        taint.mark(self.a, "helper", "t1", "x")
        started = time.time()
        (g / "out.txt").write_text("x")
        self.assertEqual(taint.after_turn(self.a, "helper", "t1", started, given=[str(g)])["members"], ["root"])

    def test_clearing_the_reader_does_not_loop(self):
        taint.mark(self.a, "helper", "t1", "x")
        started = time.time()
        (self.a / "walls" / "helper-to-root").mkdir(parents=True)
        (self.a / "walls" / "helper-to-root" / "w.json").write_text("{}")
        taint.after_turn(self.a, "helper", "t1", started)
        ref = ["walls/helper-to-root/w.json"]
        self.assertIn("helper", taint.tainted(self.a, "root", ref))
        taint.clear(self.a, "root")
        self.assertIsNone(taint.tainted(self.a, "root", ref), "the person cleared root: the same wall re-taints it")
        self.assertTrue(taint.tainted(self.a, "helper"), "the writer stays tainted")

    def test_damaged_record_fails_closed_and_all_resets_it(self):
        taint.store_path(self.a).write_text("{not json")
        with self.assertRaises(taint.Unreadable):
            taint.tainted(self.a, "root")
        self.assertEqual(taint.clear(self.a, "all"), [])
        self.assertIsNone(taint.tainted(self.a, "root"))

    def test_a_task_cannot_mark_or_clear(self):
        taint.mark(self.a, "root", "t1", "x")
        with mock.patch.dict(os.environ, {"ORGANISM_TURN": "id-a/t2"}):
            self.assertFalse(taint.mark(self.a, "helper", "t2", "x"))
            with self.assertRaises(PermissionError):
                taint.clear(self.a, "all")
        self.assertTrue(taint.tainted(self.a, "root"))
        r = subprocess.run([*ORG, "turtle", "clear-taint", "all"], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "ORGANISM_ROOT": str(self.a), "ORGANISM_TURN": "id-a/t3"},
                           cwd=str(self.a))
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(taint.tainted(self.a, "root"))

    def test_store_is_in_private_state(self):
        taint.mark(self.a, "root", "t1", "x")
        self.assertEqual(taint.store_path(self.a).parent, self.sd)


class Profile(Base):
    def test_quarantine_denied_here_and_for_every_organism(self):
        p = access.sandbox_profile(self.sd, self.a, KIT)
        q = str(self.base / "quarantine.noindex")
        self.assertIn(f'(deny file-read* file-write* (subpath "{q}"))', p)
        self.assertIn("quarantine\\.noindex|immune\\.noindex|dna\\.noindex|received)(/|$)", p)
        self.assertNotIn("(deny network-outbound)", p)

    def test_tainted_profile_adds_loopback_network_first_and_charter_settings_denies(self):
        p = access.sandbox_profile(self.sd, self.a, KIT, tainted=True).splitlines()
        txt = "\n".join(p)
        self.assertEqual(p[2:4], ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))'],
                         "network rules first: later denies win")
        socks = [ln for ln in p if "allow network-outbound (remote unix-socket" in ln]
        self.assertTrue(socks)
        roots = [ln.split('(subpath "', 1)[1].split('"', 1)[0] for ln in socks]
        for bad in ("/private/var/folders", "/private/tmp", "/tmp", "/var/tmp", "/dev", str(self.home / ".cache")):
            self.assertNotIn(bad, roots, socks)
        self.assertIn(str(self.a), roots)
        self.assertNotIn('".organism/run"', txt)
        self.assertFalse(any(".organism/run" in ln for ln in p), "the runner's own folder must stay writable")
        nnet = sum(1 for ln in p if ln.startswith("(allow network-outbound") or ln == "(deny network-outbound)")
        txt = "\n".join(p)
        self.assertIn('(deny file-write* (regex #"/(CLAUDE\\.md|AGENTS\\.md)$"))', txt)
        self.assertIn(str(self.a.resolve() / ".organism" / "registry.json"), txt)
        mesh_sock = [i for i, ln in enumerate(p) if ln.startswith("(deny network-outbound (subpath")]
        self.assertTrue(mesh_sock and min(mesh_sock) > 1 + nnet)

    @unittest.skipUnless(MAC_SANDBOX, "needs macOS sandbox-exec")
    def test_real_sandbox(self):
        """G0.1 quarantine attacks, G0.2 signals, G0.5 tainted network/charters: run for real."""
        q = self.base / "quarantine.noindex"
        prof = self.w / "turn.sb"
        prof.write_text(access.sandbox_profile(self.sd, self.a, KIT))
        tprof = self.w / "taint.sb"
        tprof.write_text(access.sandbox_profile(self.sd, self.a, KIT, tainted=True))
        q.mkdir()                                     # made after the profile was written, as M2 will
        item = q / "item.bin"
        item.write_text("QUARANTINE-SECRET-0123456789")
        st = os.stat(item)

        def sbx(p, *cmd, timeout=40):
            # its own session, as Turtle starts a turn (turtle.py: start_new_session=True)
            return subprocess.run(["sandbox-exec", "-f", str(p), *cmd], capture_output=True, text=True,
                                  timeout=timeout, cwd=str(self.a), start_new_session=True)
        attacks = {
            "list": sbx(prof, "/bin/ls", str(q)),
            "read": sbx(prof, "/bin/cat", str(item)),
            "hard link": sbx(prof, "/bin/sh", "-c", f'ln "{item}" "{self.a}/h" && cat "{self.a}/h"'),
            "symlink": sbx(prof, "/bin/sh", "-c", f'ln -s "{item}" "{self.a}/l" && cat "{self.a}/l"'),
            "/.vol": sbx(prof, "/bin/cat", f"/.vol/{st.st_dev}/{st.st_ino}"),
            "plant": sbx(prof, "/bin/sh", "-c", f'echo x > "{q}/planted"'),
            "rename": sbx(prof, "/bin/mv", str(q), str(self.a / "q2")),
            "tainted charter write": sbx(tprof, "/bin/sh", "-c", f'echo x > "{self.a}/CLAUDE.md"'),
            "tainted roster write": sbx(tprof, "/bin/sh", "-c", f'echo x > "{self.a}/.organism/registry.json"'),
        }
        leaked = {k: (r.returncode, r.stdout[:120]) for k, r in attacks.items()
                  if r.returncode == 0 or "QUARANTINE-SECRET" in r.stdout}
        self.assertEqual(leaked, {})
        self.assertFalse((q / "planted").exists())
        (self.a / ".organism" / "run").mkdir(exist_ok=True)
        (self.a / ".swarms").mkdir(exist_ok=True)
        normal = {"untainted charter write": sbx(prof, "/bin/sh", "-c", f'echo x > "{self.a}/CLAUDE.md"'),
                  "tainted work file": sbx(tprof, "/usr/bin/touch", str(self.a / "work.txt")),
                  "tainted runner lock": sbx(tprof, "/bin/sh", "-c", f'exec 9>"{self.a}/.organism/run/water.lock"'),
                  "tainted handoff": sbx(tprof, "/bin/sh", "-c", f'echo h > "{self.a}/.swarms/HANDOFF.md"')}
        self.assertEqual({k: r.stderr[:200] for k, r in normal.items() if r.returncode}, {})
        # network: tainted = loopback only
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"LOOPBACK-OK")

            def log_message(self, *a):
                pass
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.shutdown)
        lo = sbx(tprof, "/usr/bin/curl", "-sS", "-m", "10", f"http://127.0.0.1:{web.server_address[1]}/")
        self.assertIn("LOOPBACK-OK", lo.stdout, lo.stderr)
        dns = sbx(tprof, sys.executable, "-c", "import socket;print(socket.gethostbyname('example.com'))")
        self.assertNotEqual(dns.returncode, 0, "a tainted turn could look up names (DNS can carry data out)")
        direct = ["/usr/bin/curl", "-sS", "-m", "20", "-o", "/dev/null", "https://example.com"]
        if subprocess.run(direct, capture_output=True, timeout=40).returncode == 0:     # internet on this runner
            self.assertNotEqual(sbx(tprof, *direct).returncode, 0, "a tainted turn reached the internet")
            self.assertEqual(sbx(prof, *direct).returncode, 0, "an untainted turn keeps its network")
        # a tmux server runs outside the sandbox: its socket is shut to every task (pre-existing escape)
        import socket as _s
        tdir = Path(f"/private/tmp/tmux-{os.getuid()}")
        made = not tdir.exists()
        tdir.mkdir(mode=0o700, exist_ok=True)
        tsock = tdir / f"ti020-{os.getpid()}"
        ts = _s.socket(_s.AF_UNIX)
        ts.bind(str(tsock))
        ts.listen(2)
        self.addCleanup(lambda: (ts.close(), tsock.unlink(), made and tdir.rmdir()))
        r = sbx(prof, sys.executable, "-c", f"import socket;s=socket.socket(socket.AF_UNIX);s.connect({str(tsock)!r});"
                "print('connected')")
        self.assertNotIn("connected", r.stdout, "a task reached a tmux server's socket")
        # G0.2: signals
        outside = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)     # the app / loop / turtle-net
        self.addCleanup(outside.kill)
        peer = subprocess.Popen(["sandbox-exec", "-f", str(prof), "/bin/sleep", "60"], start_new_session=True)
        self.addCleanup(peer.kill)
        r = sbx(prof, sys.executable, "-c", f"import os,signal; os.kill({outside.pid}, signal.SIGTERM)")
        time.sleep(0.3)
        self.assertIsNone(outside.poll(), "a task stopped a process outside it")
        self.assertNotEqual(r.returncode, 0)
        r = sbx(prof, sys.executable, "-c", f"import os,signal; os.kill({peer.pid}, signal.SIGTERM)")
        time.sleep(0.3)
        self.assertIsNone(peer.poll(), "a task stopped another task")
        own = sbx(prof, sys.executable, "-c", "import subprocess,os,signal,time\n"
                  "p=subprocess.Popen(['/bin/sleep','60']); time.sleep(0.2); p.terminate(); p.wait(5)\n"
                  "q=subprocess.Popen(['/bin/sleep','60'], start_new_session=True); time.sleep(0.2)\n"
                  "os.killpg(q.pid, signal.SIGTERM); q.wait(5); print('own ok')")
        self.assertIn("own ok", own.stdout, own.stderr)
        jobs = sbx(prof, "/bin/bash", "-c", "set -m; sleep 30 & kill %1; wait; echo jobs-ok", timeout=20)
        self.assertIn("jobs-ok", jobs.stdout, "a task's shell cannot stop its own background job (new group)")
        node = shutil.which("node")
        if node:          # Node's detached child (its own group), stopped by group: what agent shells do
            nd = sbx(prof, node, "-e", "const c=require('child_process').spawn('/bin/sleep',['60'],{detached:true,"
                     "stdio:'ignore'});setTimeout(()=>{process.kill(-c.pid,'SIGTERM');console.log('node-ok')},300)",
                     timeout=20)
            self.assertIn("node-ok", nd.stdout, nd.stderr)


    @unittest.skipUnless(MAC_SANDBOX, "needs macOS sandbox-exec")
    def test_real_sandbox_received_copies(self):
        """0.2 M2: what the person gave a task from a received item (received/) is readable ONLY by a turn in safe
        mode (network-locked from its start), never writable; the quarantine stays shut even in safe mode."""
        rec = self.base / "received" / "abcd"
        prof = self.w / "turn_r.sb"
        prof.write_text(access.sandbox_profile(self.sd, self.a, KIT))
        tprof = self.w / "taint_r.sb"
        tprof.write_text(access.sandbox_profile(self.sd, self.a, KIT, tainted=True))
        rec.mkdir(parents=True)                        # made after the profiles, as use_in_task does
        item = rec / "doc.txt"
        item.write_text("RECEIVED-PAGE-0123456789")
        q = self.base / "quarantine.noindex" / "items"
        q.mkdir(parents=True, exist_ok=True)
        (q / "x.txt").write_text("QUARANTINE-SECRET-0123456789")

        def sbx(p, *cmd):
            return subprocess.run(["sandbox-exec", "-f", str(p), *cmd], capture_output=True, text=True, timeout=40,
                                  cwd=str(self.a), start_new_session=True)
        r = sbx(prof, "/bin/cat", str(item))
        self.assertNotIn("RECEIVED-PAGE", r.stdout, "a turn not in safe mode read a received item")
        r = sbx(prof, "/bin/sh", "-c", f'ln -s "{item}" "{self.a}/l2" && cat "{self.a}/l2"')
        self.assertNotIn("RECEIVED-PAGE", r.stdout, "through a link")
        r = sbx(tprof, "/bin/cat", str(item))
        self.assertIn("RECEIVED-PAGE", r.stdout, "a safe-mode turn must be able to read what it was given: "
                      + r.stderr[:200])
        for name, cmd in {"overwrite": f'echo x > "{item}"', "plant": f'echo x > "{rec}/new.txt"',
                          "remove": f'rm -f "{item}"', "rename": f'mv "{rec}" "{self.a}/r2"'}.items():
            sbx(tprof, "/bin/sh", "-c", cmd)
        self.assertEqual(item.read_text(), "RECEIVED-PAGE-0123456789", "a safe-mode turn changed a received copy")
        self.assertFalse((rec / "new.txt").exists())
        r = sbx(tprof, "/bin/cat", str(q / "x.txt"))
        self.assertNotIn("QUARANTINE-SECRET", r.stdout, "a safe-mode turn read the quarantine")


if __name__ == "__main__":
    unittest.main()
