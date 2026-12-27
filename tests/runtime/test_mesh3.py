#!/usr/bin/env python3
"""turtle-mesh-2 over the internet carrier (Turtle 0.1.6 milestones N1+N2, PRELIMINARY).

Everything runs on this machine on loopback only: a relay and pairing rendezvous (`turtle-net relay`, HTTP on
127.0.0.1) and one turtle-net per turtle bound to 127.0.0.1. No test opens a socket on a public interface (checked).
Needs a turtle-net built with the `relay` feature: TURTLE_NET_BIN=<path>, or
core/mesh/turtle-net/target/debug/turtle-net (cargo build --features relay). Skipped when absent.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "mesh"))
import project as P  # noqa: E402

BIN = Path(os.environ.get("TURTLE_NET_BIN") or KIT / "core" / "mesh" / "turtle-net" / "target" / "debug" / "turtle-net")
# TURTLE_NET_TEST_RELAY="https://host/#<rendezvous id>": use that real relay instead of one on loopback, and run every
# turtle relay-only, so pairing and sync cross the internet (cross-network test; no relay feature needed then)
REMOTE = os.environ.get("TURTLE_NET_TEST_RELAY", "").strip()
HAVE = BIN.is_file() and (bool(REMOTE) or
                          subprocess.run([str(BIN), "relay"], capture_output=True, text=True).stderr.find("--http") >= 0)
if os.environ.get("CI") and os.environ.get("TURTLE_NET_BIN") and not HAVE:
    raise SystemExit(f"TURTLE_NET_BIN={BIN} is set on CI but is not a turtle-net with the relay feature")
LOCAL_ONLY = unittest.skipIf(bool(REMOTE), "needs a relay process on this machine")


def udp_tcp_binds(pids):
    """Local addresses of every inet socket held by these processes (Linux /proc; elsewhere: skipped)."""
    inodes = {}
    for pid in pids:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                t = os.readlink(f"/proc/{pid}/fd/{fd}")
                if t.startswith("socket:["):
                    inodes[t[8:-1]] = pid
        except OSError:
            pass
    out = []
    for f in ("udp", "tcp", "udp6", "tcp6"):
        try:
            rows = Path(f"/proc/net/{f}").read_text().splitlines()[1:]
        except OSError:
            continue
        for r in rows:
            c = r.split()
            if c[9] in inodes:
                ip, port = c[1].split(":")
                out.append((f, ip, int(port, 16), c[3]))
    return out


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                                   # a zombie (our child, not yet reaped) counts as gone
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return True


WIN = sys.platform == "win32"
CTL = "ctl.pipe" if WIN else "ctl.sock"        # W7: on Windows the marker file naming turtle-net's private pipe


def ctl_ask(d: Path, reqs, timeout=60):
    """Send each request to the turtle-net serving data folder d; returns the answers (Unix socket or Windows pipe)."""
    out = []
    if WIN:
        import winpipe
        name, pid = (d / "ctl.pipe").read_text().strip(), int((d / "turtle-net.pid").read_text().strip())
        for req in reqs:
            out.append(json.loads(winpipe.ask(name, (json.dumps(req) + "\n").encode(), timeout, pid)))
        return out
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    s.connect(str(d / CTL))
    for req in reqs:
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            buf += s.recv(65536)
        out.append(json.loads(buf))
    s.close()
    return out


def _kill_quiet(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


@unittest.skipUnless(HAVE, "turtle-net with the relay feature is not built")
class Internet(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-mesh3-"))
        self.relay = None
        if REMOTE:
            self.relay_url, _, self.rv = REMOTE.partition("#")
        else:
            self.start_relay()

    def start_relay(self, *extra):
        self.tap = self.w / "rendezvous.tap"
        self.relay = subprocess.Popen([str(BIN), "relay", "--http", "127.0.0.1:0", "--bind", "127.0.0.1:0",
                                       "--key", str(self.w / "relay"), "--tap", str(self.tap), *extra],
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        up = json.loads(self.relay.stdout.readline())
        self.relay_url, self.rv = up["relay"], up["rendezvous"]

    def tearDown(self):
        for who in ("a", "b", "c"):
            if (self.w / who).exists():
                self.run_(who, "net", "stop", ok=None)
        if self.relay:
            self.relay.send_signal(signal.SIGTERM)
            self.relay.wait(timeout=10)
        shutil.rmtree(self.w, ignore_errors=True)

    def env(self, who, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_ROOT",)}
        env.update(MESH_HOME=str(self.w / who), TURTLE_NET_BIN=str(BIN), TURTLE_NET_RELAY=self.relay_url,
                   TURTLE_NET_RENDEZVOUS=self.rv, TURTLE_NET_BIND="127.0.0.1:0")
        if REMOTE:
            env["TURTLE_NET_RELAY_ONLY"] = "1"
        env.update(extra)
        return env

    def run_(self, who, *args, ok=True, **extra):
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), "project", *args],
                           capture_output=True, text=True, env=self.env(who, **extra), cwd=str(self.w), timeout=180)
        if ok is None:
            return r
        if ok and r.returncode != 0:
            self.fail(f"{who} {args}: {r.stderr}")
        if not ok:
            self.assertNotEqual(r.returncode, 0, f"{who} {args} should be refused: {r.stdout}")
            return r.stderr
        return json.loads(r.stdout) if r.stdout.lstrip().startswith("{") else r.stdout

    def on(self, who, name, net=True):
        fid = self.run_(who, "on", "--agree", P.EXPLAIN_VERSION, "--name", name)["fid"]
        if net:
            self.run_(who, "net", "on", "--agree", P.NET_EXPLAIN_VERSION)
        return fid

    def ctl(self, who, req):
        return ctl_ask(self.w / who / "net", [req])[0]

    def net_pid(self, who):
        st = self.run_(who, "net", "status")
        return st["status"]["pid"] if st["running"] else None

    def setup_project(self, **bob_env):
        self.fa, self.fb = self.on("a", "Ann"), self.on("b", "Bob")
        self.pid = self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "A small shop app.")["id"]
        self.run_("a", "domain", self.pid, "--add", "web", "--paths", "web/", "--charter", "The web front end.")
        self.run_("a", "domain", self.pid, "--add", "api", "--paths", "api/", "--charter", "The api.")
        code = self.run_("a", "invite", self.pid, "--domain", "web")["code"]
        self.assertRegex(code, r"^[0-9]{1,4}-[a-z]+-[a-z]+$")
        look = self.run_("b", "look", "--code", code, **bob_env)
        self.assertIn("information and will never", look)
        self.assertNotIn("--folder", look)
        agree = look.strip().splitlines()[-1].split("--agree ")[1]
        self.run_("b", "join", "--code", code, "--agree", agree, **bob_env)
        self.run_("a", "sync")
        req = self.run_("a", "show", self.pid)["join_requests"]
        self.assertEqual([r["name"] for r in req], ["Bob"])
        self.run_("a", "admit", self.pid, req[0]["fingerprint"], "--yes")
        st = self.run_("b", "sync", **bob_env)
        self.assertEqual(st["synced"]["Shop"]["status"], "active", st)
        return code

    # ------------------------------------------------------------------ N1: sync over the internet carrier

    def test_project_over_internet_both_ways_loopback_only(self):
        self.setup_project()
        sh = self.run_("b", "show", self.pid)
        self.assertEqual(sh["carrier"], "internet")
        self.assertEqual(sorted(m["name"] for m in sh["members"]), ["Ann", "Bob"])
        # the project's files live in each turtle's PRIVATE net folder, never a shared one
        self.assertEqual(Path(sh["folder"]).resolve(), (self.w / "b" / "net").resolve())
        self.run_("b", "wall", self.pid, "note", "--to", "*", "--subject", "hello", "--text", "from Bob")
        out = self.run_("a", "sync")
        self.assertGreaterEqual(out["internet"]["files_received"], 1, out)
        notes = self.run_("a", "show", self.pid)["notes"]
        self.assertEqual([n["subject"] for n in notes], ["hello"])
        self.run_("a", "wall", self.pid, "note", "--to", "web", "--subject", "back", "--text", "from Ann")
        self.run_("b", "sync")
        self.assertIn("back", [n["subject"] for n in self.run_("b", "show", self.pid)["notes"]])
        # turtle-net's folder holds no mesh-2 secret: identity seed, prekeys and record key stay in projects/
        secrets_a = [json.loads((self.w / "a" / "projects" / "identity.json").read_text())["seed"]] + \
            [k["priv"] for k in json.loads((self.w / "a" / "projects" / "prekeys.json").read_text())]
        for f in (self.w / "a" / "net").rglob("*"):
            if f.is_file() and not f.is_socket():
                data = f.read_bytes()
                for sec in secrets_a:
                    self.assertNotIn(sec.encode(), data, f)
                    self.assertNotIn(bytes.fromhex(sec), data, f)
        # C1: nothing of ours listens on a public interface
        pids = [self.net_pid("a"), self.net_pid("b")] + ([self.relay.pid] if self.relay else [])
        binds = udp_tcp_binds(pids)
        if Path("/proc/net/udp").exists():
            self.assertTrue(binds)
            loop = {"0100007F", "00000000000000000000000001000000"}
            for proto, ip, port, state in binds:
                listening = proto.startswith("udp") or state == "0A"
                if listening:
                    self.assertIn(ip, loop, f"{proto} socket on {ip}:{port} is not loopback")

    def test_relay_only_turtle_has_no_udp_socket_and_still_syncs(self):
        self.setup_project(TURTLE_NET_RELAY_ONLY="1")
        st = self.ctl("b", {"op": "status"})
        self.assertTrue(st["relay_only"])
        self.assertEqual(st["bound"], [])                              # peers can only see the relay's address
        self.run_("b", "wall", self.pid, "note", "--to", "*", "--subject", "hidden", "--text", "via relay",
                  TURTLE_NET_RELAY_ONLY="1")
        self.run_("a", "sync")
        self.assertIn("hidden", [n["subject"] for n in self.run_("a", "show", self.pid)["notes"]])

    def test_transport_refuses_forged_paths_and_unknown_peers(self):
        self.setup_project()
        tag = json.loads((self.w / "a" / "projects" / self.pid / "state.json").read_text())["tag"]
        # Bob writes into his own private folder as if he were Ann (her outbox) and the convener (manifest)
        bdir = self.w / "b" / "net" / "turtle-project" / tag
        (bdir / "manifest" / "v0099.msg").write_text("x" * 1024)
        forged = bdir / "out" / self.fa / "0000000099.msg"
        forged.write_text("y" * 1024)
        # turtle-net serves Bob's peers only Bob's own outbox, so nothing forged even reaches Ann
        a_tag = self.w / "a" / "net" / "turtle-project" / tag
        self.run_("a", "sync")
        self.assertFalse((a_tag / "manifest" / "v0099.msg").exists())
        self.assertFalse((a_tag / "out" / self.fa / "0000000099.msg").exists())
        # and if a peer offers paths it may not write, the receiving side refuses them (accept list per peer)
        ea = self.ctl("a", {"op": "status"})["endpoint"]
        rogue = {"tags": {tag: {"serve": [f"out/{self.fa}/", "manifest/"],
                                "peers": {ea: {"accept": [f"out/{self.fb}/"], "relay": None}}}}}
        self.assertTrue(self.ctl("b", {"op": "config", **rogue})["ok"])
        out = self.run_("a", "sync")
        self.assertGreaterEqual(out["internet"]["refused_by_transport"], 2, out)
        self.assertFalse((a_tag / "manifest" / "v0099.msg").exists())
        self.assertFalse((a_tag / "out" / self.fa / "0000000099.msg").exists())
        # an unpaired turtle is refused right after the handshake
        # (a stranger's turtle-net, started by hand: `net status` never starts one that nothing needs)
        stranger = subprocess.Popen([str(BIN), "run", "--dir", str(self.w / "c" / "net"), "--relay", self.relay_url,
                                     "--bind", "127.0.0.1:0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (stranger.kill(), stranger.wait()))
        ec = json.loads(stranger.stdout.readline())["endpoint"]
        self.assertNotEqual(ec, ea)
        before = self.ctl("a", {"op": "status"})["refused_unknown"]
        r = self.ctl("c", {"op": "config", "tags": {tag: {"serve": [], "peers": {ea: {"accept": [f"out/{self.fa}/"],
                                                                                         "relay": None}}}}})
        self.assertTrue(r["ok"])
        got = self.ctl("c", {"op": "sync"})["pulled"][0]["result"]
        self.assertIn("error", got)
        self.assertGreater(self.ctl("a", {"op": "status"})["refused_unknown"], before)
        self.assertFalse((self.w / "c" / "net" / "turtle-project" / tag / "out" / self.fa).exists())

    @LOCAL_ONLY
    def test_peer_named_relay_is_never_dialed_unless_allowed(self):
        """F1 (0.1.6.1): a linked peer names a relay of its own choosing in its binding. Relay only must never dial
        it (it would see this Mac's address); otherwise only a relay on our allow-list (--peer-relay) is used.
        Positive control: an allow-listed relay IS dialed, so a count of 0 means refused, not unreachable."""
        hits = []
        evil = socket.socket()
        evil.bind(("127.0.0.1", 0))
        evil.listen(16)
        evil.settimeout(0.5)
        self.addCleanup(evil.close)
        stop = threading.Event()

        def accept():
            while not stop.is_set():
                try:
                    c, _ = evil.accept()
                    hits.append(1)
                    c.close()
                except OSError:
                    continue
        th = threading.Thread(target=accept, daemon=True)
        th.start()
        self.addCleanup(stop.set)
        evil_url = f"http://127.0.0.1:{evil.getsockname()[1]}/"

        def counted(name, *flags):
            d = self.w / name
            proc = subprocess.Popen([str(BIN), "run", "--dir", str(d), "--relay", self.relay_url, *flags],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.addCleanup(lambda: (proc.kill(), proc.wait()))
            json.loads(proc.stdout.readline())
            cfg = {"op": "config", "tags": {"0123456789abcdef0123": {"serve": ["out/x/"], "peers": {
                self.rv: {"accept": ["out/y/"], "relay": evil_url}}}}}
            ctl_ask(d, [cfg, {"op": "sync"}])
            time.sleep(1)
            n = len(hits)
            hits.clear()
            return n

        self.assertEqual(counted("ro", "--relay-only"), 0)
        self.assertEqual(counted("ro2", "--relay-only", "--peer-relay", evil_url), 0)   # relay only beats the list
        self.assertEqual(counted("direct", "--bind", "127.0.0.1:0"), 0)                 # not on the allow-list
        self.assertGreater(counted("allowed", "--bind", "127.0.0.1:0", "--peer-relay", evil_url), 0)

    def test_turtle_net_does_not_outlive_its_socket_and_stale_copies_are_stopped(self):
        """F7 (0.1.6.1): turtle-net writes a pid file and exits when its control socket is removed or replaced;
        net.start stops a stale turtle-net named in the pid file before starting a new one."""
        d = self.w / "lone"
        proc = subprocess.Popen([str(BIN), "run", "--dir", str(d), "--relay", self.relay_url, "--bind", "127.0.0.1:0"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        up = json.loads(proc.stdout.readline())
        self.assertEqual(int((d / "turtle-net.pid").read_text()), up["pid"])
        (d / CTL).unlink()
        self.assertEqual(proc.wait(timeout=15), 0)
        # a hung copy (stopped with SIGSTOP: it cannot answer) is replaced, not left behind
        self.on("a", "Ann")
        self.run_("a", "net", "status")
        self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "A small shop app.")
        if WIN:                                     # no SIGSTOP on Windows: the hung-copy half is POSIX only
            return
        old = self.net_pid("a")
        os.kill(old, signal.SIGSTOP)
        self.addCleanup(lambda: _kill_quiet(old))
        (self.w / "a" / "net" / CTL).unlink()
        new = self.net_pid("a")
        self.assertNotEqual(new, old)
        os.kill(old, signal.SIGCONT)
        for _ in range(50):
            if not _alive(old):
                break
            time.sleep(0.1)
        self.assertFalse(_alive(old), "stale turtle-net still running")

    def test_empty_files_from_an_honest_peer_do_not_stop_the_pull(self):
        """C2 (0.1.6.1 re-check): 0-byte files listed by an honest peer are skipped, never counted as misses, so the
        real files listed after them still arrive in the first pull."""
        tag = "00112233445566778899"
        procs = {}
        for n in ("v", "h"):
            proc = subprocess.Popen([str(BIN), "run", "--dir", str(self.w / n), "--relay", self.relay_url,
                                     "--bind", "127.0.0.1:0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.addCleanup(lambda pr=proc: (pr.kill(), pr.wait()))
            procs[n] = json.loads(proc.stdout.readline())["endpoint"]
        d = self.w / "h" / "turtle-project" / tag / "out" / "h"
        d.mkdir(parents=True)
        for i in range(6):
            (d / f"{i:010d}.msg").write_bytes(b"")
        for i in range(6, 16):
            (d / f"{i:010d}.msg").write_bytes(b"x" * 100)

        def ctl(n, req):
            return ctl_ask(self.w / n, [req], 90)[0]
        ctl("h", {"op": "config", "tags": {tag: {"serve": ["out/h/"], "peers": {procs["v"]: {"accept": ["out/v/"],
                                                                                         "relay": None}}}}})
        ctl("v", {"op": "config", "tags": {tag: {"serve": ["out/v/"], "peers": {procs["h"]: {"accept": ["out/h/"],
                                                                                         "relay": None}}}}})
        r = ctl("v", {"op": "sync"})["pulled"][0]["result"]
        self.assertEqual((r.get("got"), r.get("partial")), (10, False), r)

    def test_relay_settings_accept_only_public_https_names(self):
        lan, ten = ".".join(["192", "168", "1", "5"]), ".".join(["10", "0", "0", "2"])   # built at run time (leak gate)
        old = f"http://{lan}:3340/"
        for good in ("https://relay.example.com", "https://relay.turtle.example.net/", "https://r.example.org:8443/"):
            self.assertTrue(P.relay_ok(good), good)
        for bad in ("http://relay.example.com/", "https://127.0.0.1/", f"https://{ten}:443/", "https://[::1]/",
                    "https://localhost/", "https://relay/", "https://nas.local/", "https://box.lan/",
                    "https://x.internal/", "https://0x7f000001/", "https://1.2.3.4.example/x", "ftp://relay.example/",
                    "https://relay.example.com:0/", "https://relay.example.com:70000/", ""):
            self.assertFalse(P.relay_ok(bad), bad)
        self.on("a", "Ann")
        for bad in ("http://relay.example/#" + "ab" * 32, f"https://{lan}/#" + "ab" * 32):
            self.assertIn("public", self.mesh_("a", "settings", "--relay", bad, ok=False))
        # a setting saved by 0.1.6 that fails the check is ignored, not used
        (self.w / "a" / "net").mkdir(exist_ok=True)
        (self.w / "a" / "net" / "settings.json").write_text(json.dumps({"relay": old}))
        env = {k: v for k, v in self.env("a").items() if k != "TURTLE_NET_RELAY"}
        r = subprocess.run([sys.executable, "-B", "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import net; "
                            "print(json.dumps([net.settings(), net.allowed_relays()]))", str(KIT / "core" / "mesh")],
                           capture_output=True, text=True, env=env, timeout=60)
        st, allowed = json.loads(r.stdout)
        self.assertEqual(st["relay_ignored"], old)
        self.assertNotEqual(st["relay"], old)
        self.assertNotIn(old, allowed)

    def test_cut_closes_the_peer_and_mesh_off_leaves_no_socket(self):
        self.setup_project()
        b_pid = self.net_pid("b")
        self.run_("a", "cut", self.pid, self.run_("a", "show", self.pid)["members"][1]["fingerprint"])
        self.run_("b", "wall", self.pid, "note", "--to", "*", "--subject", "after cut", "--text", "x")
        self.run_("a", "sync")
        self.assertNotIn("after cut", [n["subject"] for n in self.run_("a", "show", self.pid)["notes"]])
        out = self.run_("b", "sync")                                   # Ann's turtle-net no longer lets Bob in
        self.assertGreaterEqual(out["internet"]["peers_unreachable"], 1, out)
        tag = json.loads((self.w / "a" / "projects" / self.pid / "state.json").read_text())["tag"]
        self.assertEqual(self.ctl("a", {"op": "config", **{"tags": {}}})["ok"], True)
        # projects off: turtle-net stops and no socket of it remains
        self.run_("b", "off")
        self.assertFalse((self.w / "b" / "net" / CTL).exists())
        time.sleep(0.3)
        self.assertFalse(Path(f"/proc/{b_pid}").exists() and "turtle-net" in Path(f"/proc/{b_pid}/cmdline").read_text(
            errors="replace"), "turtle-net still running after projects off")
        self.assertTrue(tag)

    def test_internet_needs_its_own_yes(self):
        self.on("a", "Ann", net=False)
        err = self.run_("a", "new", "--internet", "--name", "S", "--binder", "x.", ok=False)
        self.assertIn("internet connections are off", err)
        self.assertFalse((self.w / "a" / "net" / CTL).exists())
        ex = self.run_("a", "net", "explain", "--json")
        self.assertEqual(ex["version"], P.NET_EXPLAIN_VERSION)
        text = json.dumps(ex)
        for must in ("internet address", "accepts incoming connections", "relay", "Relay only", "fingerprints"):
            self.assertIn(must, text)
        self.run_("a", "net", "on", "--agree", "0" * 12, ok=False)
        self.run_("a", "net", "on", "--agree", P.NET_EXPLAIN_VERSION)
        pid = self.run_("a", "new", "--internet", "--name", "S", "--binder", "x.")["id"]
        self.assertTrue(self.run_("a", "net", "status")["running"])
        self.run_("a", "net", "off")                                   # the yes is withdrawn: nothing listens
        self.assertFalse(self.run_("a", "net", "status")["running"])
        self.run_("a", "show", pid)
        self.assertFalse(self.run_("a", "net", "status")["running"])

    def test_folder_projects_never_start_turtle_net(self):
        self.on("a", "Ann")
        share = self.w / "share"
        share.mkdir()
        pid = self.run_("a", "new", "--folder", str(share), "--name", "F", "--binder", "x.")["id"]
        self.run_("a", "sync")
        self.run_("a", "show", pid)
        self.assertFalse((self.w / "a" / "net" / CTL).exists())
        self.assertFalse(self.run_("a", "net", "status")["running"])

    # ------------------------------------------------------------------ N2: pairing by code

    @LOCAL_ONLY
    def test_wrong_code_burns_the_nameplate_and_rendezvous_sees_only_ciphertext(self):
        self.on("a", "Ann")
        self.on("b", "Bob-unique-marker")
        pid = self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "Secret-binder-marker.")["id"]
        self.run_("a", "domain", pid, "--add", "web", "--paths", "web/")
        code = self.run_("a", "invite", pid, "--domain", "web")["code"]
        np, w1, w2 = code.split("-")
        wrong = f"{np}-{'abandon' if w1 != 'abandon' else 'ability'}-{w2}"
        err = self.run_("b", "look", "--code", wrong, ok=False)
        self.assertIn("does not match", err)
        err = self.run_("b", "look", "--code", code, ok=False)            # one guess per code: it is burned
        self.assertIn("no one is waiting", err)
        self.run_("a", "sync")
        log = self.run_("a", "record", pid)["rows"]
        self.assertTrue(any(r["kind"] == "pairing" and r["result"] == "failed" for r in log), log[-3:])
        # a good pairing, then check the rendezvous tap: bytes passed, none of them readable
        code = self.run_("a", "invite", pid, "--domain", "web")["code"]
        self.assertIn("Secret-binder-marker", self.run_("b", "look", "--code", code))
        tapped = self.tap.read_bytes()
        self.assertGreater(len(tapped), 1000)
        for marker in (b"Bob-unique-marker", b"Secret-binder-marker", b"turtle-pair-card", b"turtle-project-invite"):
            self.assertNotIn(marker, tapped)

    @LOCAL_ONLY
    def test_code_expires(self):
        self.relay.send_signal(signal.SIGTERM)
        self.relay.wait(timeout=10)
        self.start_relay("--slot-secs", "2")
        self.on("a", "Ann")
        self.on("b", "Bob")
        pid = self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "x.")["id"]
        self.run_("a", "domain", pid, "--add", "web", "--paths", "web/")
        code = self.run_("a", "invite", pid, "--domain", "web")["code"]
        time.sleep(3.5)
        self.assertIn("no one is waiting", self.run_("b", "look", "--code", code, ok=False))
        self.run_("a", "sync")
        self.assertEqual(self.run_("a", "net", "status")["needed"], True)   # the project itself still uses it

    def test_cards_and_bindings_are_checked(self):
        home = self.w / "unit" / "projects"
        os.environ["MESH_HOME"] = str(self.w / "unit")
        try:
            with P.Home(home, create=True) as h:
                P.cmd_on(h, P.EXPLAIN_VERSION, "Unit", None)
                card = P.join_card(h, "ab" * 32, "http://127.0.0.1:1/")
                self.assertEqual(P.check_card(card)["name"], "Unit")
                for bad in ({**card, "name": "Mallory"},                                   # changed after signing
                            {**card, "net": {**card["net"], "endpoint": "cd" * 32}},       # swapped transport key
                            {**card, "extra": 1}):                                         # unexpected field
                    with self.assertRaises(P.Refused):
                        P.check_card(bad)
                old = dict(card["net"])
                old["not_after"] = int(time.time()) - 10
                body = {k: old[k] for k in ("endpoint", "relay", "not_after")}
                old["sig"] = P.C.ed_sign(h.seed(), P.TRANSPORT_CTX + P.canon(body)).hex()
                with self.assertRaisesRegex(P.Refused, "expired"):
                    P.check_binding(old, h.pub())
                self.assertEqual(P.check_binding(old, h.pub(), live=False), old)    # history still verifies
                with self.assertRaises(P.Refused):
                    P.make_binding(h, "not-hex", None)
                self.assertTrue(P.pair_code("472-amber-falcon") and not P.pair_code("turtle-proj2-abc"))
        finally:
            os.environ.pop("MESH_HOME", None)

    def test_replayed_card_after_admission_is_ignored(self):
        self.setup_project()
        with P.Home(self.w / "a" / "projects") as h:
            st = json.loads((self.w / "a" / "projects" / self.pid / "state.json").read_text())
            iid = next(iter(st["invites"]))
            bh = P.Home(self.w / "b" / "projects")
            with bh:
                card = P.join_card(bh, "ef" * 32, "")
            P.take_join_card(h, self.pid, iid, card)                    # Bob is a member: no new pending peer
            self.assertEqual(P.Project(h, self.pid).s.get("pending_peers"), {})
            self.assertNotIn("ef" * 32, json.dumps(P.net_config(h)))

    def test_mesh2_protocol_files_unchanged(self):
        """The carrier is new; the protocol is not: envelopes on the internet carrier are byte-for-byte the format
        the folder readers check (same parse_env/verify_env path)."""
        self.setup_project()
        tag = json.loads((self.w / "a" / "projects" / self.pid / "state.json").read_text())["tag"]
        mf = self.w / "b" / "net" / "turtle-project" / tag / "manifest"
        raw = (mf / "v0001.msg").read_bytes()
        self.assertIn(len(raw), P.BUCKETS)
        env = P.parse_env(raw, self.pid)
        self.assertEqual(env["h"]["p"], "turtle-mesh-2")


    # ------------------------------------------------------------------ N3: one consent, code-first connect, pings

    def mesh_(self, who, *args, ok=True, **extra):
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), *args, "--json"],
                           capture_output=True, text=True, env=self.env(who, **extra), cwd=str(self.w), timeout=180)
        if ok is None:
            return r
        if ok and r.returncode != 0:
            self.fail(f"{who} mesh {args}: {r.stderr}")
        if not ok:
            self.assertNotEqual(r.returncode, 0, f"{who} mesh {args} should be refused: {r.stdout}")
            return r.stderr
        return json.loads(r.stdout)

    def agree_all(self, who, name):
        c = self.mesh_(who, "consent")
        self.assertEqual(len(c["lines"]), 4)
        st = self.mesh_(who, "on", "--agree-all", c["version"], "--name", name)
        self.assertTrue(st["consent"]["current"], st)
        return st

    def link_by_code(self):
        self.agree_all("a", "Ann")
        self.agree_all("b", "Bob")
        inv = self.mesh_("a", "connect", "invite")
        self.assertRegex(inv["code"], r"^[0-9]{1,4}-[a-z]+-[a-z]+$")
        self.assertEqual([p["code"] for p in self.mesh_("a", "status")["pairing"]], [inv["code"]])
        got = self.mesh_("b", "connect", "join", "--code", inv["code"])
        self.assertEqual((got["kind"], got["name"], got["verified"]), ("turtle", "Ann", True))
        for who in ("a", "b", "a"):
            self.mesh_(who, "sync")
        la = self.mesh_("a", "status")["links"]
        lb = self.mesh_("b", "status")["links"]
        la = [l for l in la if not l.get("is_jimmy")]
        lb = [l for l in lb if not l.get("is_jimmy")]
        return la, lb

    def test_one_consent_covers_pings_projects_and_internet(self):
        c = self.mesh_("a", "consent")
        text = " ".join(c["lines"])
        # the disclosures the protocol review asked for, up front, everything else behind Learn more
        self.assertIn("they can see your internet address", text)
        self.assertIn("accepts connections only from them", text)
        self.assertLess(len(text.split()), 45)
        self.assertEqual([d["title"] for d in c["details"]], ["Pings", "Projects", "Internet connections"])
        self.assertEqual([d["version"] for d in c["details"]][1:], [P.EXPLAIN_VERSION, P.NET_EXPLAIN_VERSION])
        self.mesh_("a", "on", "--agree-all", "000000000000", "--name", "Ann", ok=False)
        st = self.agree_all("a", "Ann")
        self.assertTrue(st["on"])
        pc = json.loads((self.w / "a" / "projects" / "consent.json").read_text())
        self.assertEqual((pc["agreed"], pc["net_agreed"], pc["on"]), (P.EXPLAIN_VERSION, P.NET_EXPLAIN_VERSION, True))
        # the switch: off pauses everything, on resumes without a new yes
        st = self.mesh_("a", "off")
        self.assertTrue(st["paused"])
        self.assertFalse(json.loads((self.w / "a" / "projects" / "consent.json").read_text())["on"])
        st = self.mesh_("a", "on")
        self.assertFalse(st["paused"])
        self.assertTrue(st["consent"]["current"])

    def test_code_links_two_turtles_verified_and_pings_over_turtle_net(self):
        la, lb = self.link_by_code()
        self.assertEqual([(l["name"], l["state"], l["verified"], l["carrier"], l["dot"]) for l in la],
                         [("Bob", "live", True, "internet", "green")])
        self.assertEqual([(l["name"], l["state"], l["verified"]) for l in lb], [("Ann", "live", True)])
        self.assertEqual(self.mesh_("a", "status")["pairing"], [])
        # the mailboxes live in the private net folder, never a shared one
        self.assertTrue(list((self.w / "a" / "net" / "turtle-project").glob("*/a/0000000001.msg")))
        self.mesh_("a", "ping", la[0]["id"])
        self.mesh_("b", "sync")               # pulls the ping, writes the pong
        self.mesh_("a", "sync")               # pulls the pong
        l = [x for x in self.mesh_("a", "status")["links"] if x["id"] == la[0]["id"]][0]
        self.assertTrue(l.get("last_pong"), l)
        self.assertFalse(l["waiting_reply"])
        rows = self.mesh_("b", "ledger")["rows"]
        self.assertIn(("in", "ping", "accepted"), [(r["dir"], r["kind"], r["result"]) for r in rows])
        # C1: everything stayed on loopback
        pids = [self.net_pid("a"), self.net_pid("b")] + ([self.relay.pid] if self.relay else [])
        if Path("/proc/net/udp").exists():
            loop = {"0100007F", "00000000000000000000000001000000"}
            for proto, ip, port, state in udp_tcp_binds(pids):
                if proto.startswith("udp") or state == "0A":
                    self.assertIn(ip, loop)

    def test_block_drops_the_peer_and_off_stops_turtle_net(self):
        la, lb = self.link_by_code()
        self.assertEqual(self.ctl("a", {"op": "status"}).get("allowed"), 1)
        self.mesh_("a", "block", la[0]["id"])
        self.assertIsNone(self.net_pid("a"))      # nothing needs it any more: stopped, no socket
        self.mesh_("a", "resume", la[0]["id"])
        self.mesh_("a", "sync")
        self.assertEqual(self.ctl("a", {"op": "status"}).get("allowed"), 1)
        self.mesh_("a", "off")
        self.assertIsNone(self.net_pid("a"))
        self.assertFalse((self.w / "a" / "net" / CTL).exists())
        self.mesh_("a", "ping", la[0]["id"], ok=False)

    def test_one_join_box_takes_project_codes_too(self):
        self.agree_all("a", "Ann")
        self.agree_all("b", "Bob")
        pid = self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "A small shop app.")["id"]
        self.run_("a", "domain", pid, "--add", "web", "--paths", "web/", "--charter", "The web front end.")
        code = self.run_("a", "invite", pid, "--domain", "web")["code"]
        got = self.mesh_("b", "connect", "join", "--code", code)
        self.assertEqual(got["kind"], "project")
        self.assertEqual(got["invitation"]["convener_text"]["name"], "Shop")
        self.run_("b", "join", "--code", code, "--agree", got["invitation"]["agree"])
        self.run_("a", "sync")
        req = self.run_("a", "show", pid)["join_requests"]
        self.assertEqual([(r["name"], r["verified"]) for r in req], [("Bob", True)])
        self.run_("a", "admit", pid, req[0]["fingerprint"], "--yes")
        self.assertEqual(self.run_("b", "sync")["synced"]["Shop"]["status"], "active")
        # a turtle code was not opened by this: no ping link appeared
        self.assertEqual([l for l in self.mesh_("b", "status")["links"] if not l.get("is_jimmy")], [])

    def test_messages_and_invite_to_project_over_a_link(self):
        """0.1.7 M3: a short message, then Invite to Project from the contact menu: the project code travels inside
        the link, the other turtle reads the invitation and joins; 'what we share' lists the project."""
        la, lb = self.link_by_code()
        a2b, b2a = la[0]["id"], lb[0]["id"]
        self.assertTrue(la[0]["reads_messages"])
        self.mesh_("a", "message", a2b, "--text", "Hi Bob")
        self.mesh_("b", "sync")
        self.assertEqual([l for l in self.mesh_("b", "status")["links"] if l["id"] == b2a][0]["unread"], 1)
        self.assertEqual(self.mesh_("b", "messages", b2a)["messages"][-1]["text"], "Hi Bob")
        pid = self.run_("a", "new", "--internet", "--name", "Shop", "--binder", "A small shop app.")["id"]
        self.run_("a", "domain", pid, "--add", "web", "--paths", "web/", "--charter", "The web front end.")
        sent = self.mesh_("a", "invite-to", a2b, "--project", pid, "--part", "web")
        self.assertEqual((sent["project"], sent["part"]), ("Shop", "web"))
        self.mesh_("b", "sync")
        inv = self.mesh_("b", "messages", b2a)["messages"][-1]
        self.assertEqual((inv["kind"], inv["project"], inv["part"], inv["code"], inv["expired"]),
                         ("invite", "Shop", "web", sent["code"], False))
        got = self.mesh_("b", "connect", "join", "--code", inv["code"])
        self.assertEqual(got["kind"], "project")
        self.run_("b", "join", "--code", inv["code"], "--agree", got["invitation"]["agree"])
        self.run_("a", "sync")
        req = self.run_("a", "show", pid)["join_requests"]
        self.run_("a", "admit", pid, req[0]["fingerprint"], "--yes")
        sh = self.mesh_("a", "shared", a2b)
        self.assertEqual([(p["name"], p["their_part"], p["you_convene"]) for p in sh["projects"]],
                         [("Shop", "web", True)])
        # a folder project is invited from the project itself
        fold = self.w / "share"
        fold.mkdir(exist_ok=True)
        fpid = self.run_("a", "new", "--folder", str(fold), "--name", "F", "--binder", "x.")["id"]
        self.run_("a", "domain", fpid, "--add", "web", "--paths", "web/")
        self.assertIn("shared folder", self.mesh_("a", "invite-to", a2b, "--project", fpid, "--part", "web", ok=False))

    def test_old_ping_consent_keeps_folder_links_internet_needs_one_more_yes(self):
        import mesh as M
        self.agree_all("a", "Ann")
        cons = self.w / "a" / "consent.json"
        c = json.loads(cons.read_text())
        c["agreed"] = M.EXPLAIN_PRIOR[0]            # a 0.1.5 turtle after the update
        c.pop("all_agreed", None)
        cons.write_text(json.dumps(c))
        st = self.mesh_("a", "status")
        self.assertFalse(st["needs_new_agreement"])         # folder links keep working (Q8)
        self.assertFalse(st["consent"]["current"])
        self.assertIn("internet address", st["consent"]["new_line"])
        self.assertIn("agree", self.mesh_("a", "connect", "invite", ok=False))
        self.agree_all("a", "Ann")
        self.assertRegex(self.mesh_("a", "connect", "invite")["code"], r"-")

    def test_one_turtle_holds_at_most_three_waiting_codes(self):
        # the rendezvous keeps at most 3 open codes per endpoint, so one address cannot fill every waiting slot
        self.agree_all("a", "Ann")
        codes = [self.mesh_("a", "connect", "invite")["code"] for _ in range(3)]
        self.assertEqual(len(set(codes)), 3)
        self.assertIn("already waiting", self.mesh_("a", "connect", "invite", ok=False))
        # a disconnect frees the opener's codes (reconnecting cannot pile them up)
        self.run_("a", "net", "stop")
        deadline = time.time() + 90
        while True:
            r = self.mesh_("a", "connect", "invite", ok=None)
            if r.returncode == 0 or time.time() > deadline:
                break
            time.sleep(5)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_settings_relay_spec_and_relay_only(self):
        self.agree_all("a", "Ann")
        st = self.mesh_("a", "settings")
        self.assertEqual(st["relay"], self.relay_url)       # from the environment here
        self.mesh_("a", "settings", "--relay", "ftp://x", ok=False)
        self.mesh_("a", "settings", "--relay", "https://relay.example/#" + "ab" * 31, ok=False)
        st = self.mesh_("a", "settings", "--relay", "https://relay.example/#" + "ab" * 32, "--relay-only", "on")
        self.assertTrue(st["relay_only"])
        own = json.loads((self.w / "a" / "net" / "settings.json").read_text())
        self.assertEqual((own["relay"], own["rendezvous"], own["relay_only"]),
                         ("https://relay.example/", "ab" * 32, True))
        st = self.mesh_("a", "settings", "--relay", "", "--relay-only", "off")
        self.assertEqual(json.loads((self.w / "a" / "net" / "settings.json").read_text())["relay"], "")


if __name__ == "__main__":
    unittest.main()
