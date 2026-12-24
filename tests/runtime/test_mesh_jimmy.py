#!/usr/bin/env python3
"""Connect to Jimmy (Turtle 0.1.8, PRELIMINARY): turtles whose owners turned the mesh on AND said yes to Jimmy appear in
Jimmy's mesh; nobody else does, and nobody but the holder of Jimmy's key can answer as Jimmy.

End to end on this machine, loopback only (C1): a relay + rendezvous (`turtle-net relay`, HTTP on 127.0.0.1), one
turtle-net per turtle bound to 127.0.0.1, separate mesh homes. One turtle holds a TEST Jimmy identity: its card is
exported with `organism mesh jimmy export` and handed to every turtle with TURTLE_TEST_JIMMY_CARD (tests only; never
honoured inside the app, and shown as "Test Jimmy"). Needs a turtle-net built with the `relay` feature
(TURTLE_NET_BIN=<path>); skipped when absent.
"""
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

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "mesh"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mesh as M  # noqa: E402
from test_mesh3 import BIN, HAVE, udp_tcp_binds  # noqa: E402

PEOPLE = ("j", "a", "b", "f")


@unittest.skipUnless(HAVE, "turtle-net with the relay feature is not built")
@unittest.skipIf(os.environ.get("TURTLE_NET_TEST_RELAY"), "needs a relay process on this machine")
@unittest.skipIf(M._in_app(), "the test Jimmy card is never honoured inside the app")
class JimmyDoor(unittest.TestCase):
    def setUp(self):
        # short base on macOS: <w>/state/organism/<id>/mesh/net/ctl.sock under TMPDIR is ~103 bytes, at the 104-byte
        # unix-socket limit (test_keys_018 JimmyAfterMove; mac-app run 51270978697)
        self.w = Path(tempfile.mkdtemp(prefix="tj-", dir="/tmp" if sys.platform == "darwin" else None))
        self.relay = subprocess.Popen([str(BIN), "relay", "--http", "127.0.0.1:0", "--bind", "127.0.0.1:0",
                                       "--key", str(self.w / "relay")],
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        up = json.loads(self.relay.stdout.readline())
        self.relay_url, self.rv = up["relay"], up["rendezvous"]
        self.card = self.w / "jimmy.json"
        # the test Jimmy: its own mesh home, its card exported the way the owner exports the real one
        self.agree_all("j", "Jimmy", card=False)
        out = self.mesh("j", "jimmy", "export", card=False)
        self.assertEqual(out["public_key"], json.loads((self.w / "j" / "identity.json").read_text())["pub"])
        self.card.write_text(json.dumps(out))
        self.mesh("j", "sync")                       # Jimmy's turtle-net now runs with its door open

    def tearDown(self):
        for who in PEOPLE:
            if (self.w / who).exists():
                self.mesh(who, "project", "net", "stop", ok=None, json_=False)
        self.relay.send_signal(signal.SIGTERM)
        self.relay.wait(timeout=10)
        self.relay.stdout.close()
        shutil.rmtree(self.w, ignore_errors=True)

    # ------------------------------------------------------------------ helpers

    def env(self, who, card=True, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_ROOT", "TURTLE_TEST_JIMMY_CARD")}
        env.update(MESH_HOME=str(self.w / who), TURTLE_NET_BIN=str(BIN), TURTLE_NET_RELAY=self.relay_url,
                   TURTLE_NET_RENDEZVOUS=self.rv, TURTLE_NET_BIND="127.0.0.1:0", TURTLE_APP_VERSION="0.1.8")
        if card:
            env["TURTLE_TEST_JIMMY_CARD"] = str(self.card)
        env.update(extra)
        return env

    def mesh(self, who, *args, ok=True, card=True, json_=True, **extra):
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), *args,
                            *(["--json"] if json_ else [])], capture_output=True, text=True,
                           env=self.env(who, card=card, **extra), cwd=str(self.w), timeout=180,
                           stdin=subprocess.DEVNULL)
        if ok is None:
            return r
        if ok and r.returncode != 0:
            self.fail(f"{who} mesh {args}: {r.stderr}")
        if not ok:
            self.assertNotEqual(r.returncode, 0, f"{who} mesh {args} should be refused: {r.stdout}")
            return r.stderr
        return json.loads(r.stdout)

    def agree_all(self, who, name, card=True):
        c = self.mesh(who, "consent", card=card)
        st = self.mesh(who, "on", "--agree-all", c["version"], "--name", name, card=card)
        self.assertTrue(st["consent"]["current"], st)
        return st

    def ctl(self, who, req):
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(60)
        s.connect(str(self.w / who / "net" / "ctl.sock"))
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            buf += s.recv(65536)
        s.close()
        return json.loads(buf)

    def joined(self):
        """What Jimmy's mesh view shows: turtles that joined through its door."""
        return [l for l in self.mesh("j", "status")["links"] if l.get("joined_via_jimmy")]

    def connect(self, who):
        v = self.mesh(who, "jimmy", "show")["version"]
        return self.mesh(who, "jimmy", "connect", "--agree", v)

    def settle(self, who):
        """Jimmy takes the knock (and says hello), the user reads the hello and sends its card, Jimmy reads them."""
        self.mesh("j", "sync")
        self.mesh(who, "sync")
        self.mesh("j", "sync")

    def share_card(self, who):
        (self.w / who / "ability.json").write_text(json.dumps({"model": "medium", "ctx": 32768, "tools": ["browser"],
                                                               "busy": False}))
        self.mesh(who, "ability", "on", "--agree", M.ABILITY_VERSION)

    # ------------------------------------------------------------------ tests

    def test_opt_in_appears_with_name_online_and_card_and_every_way_out_removes_it(self):
        self.agree_all("a", "Ann")
        js = self.mesh("a", "status")["jimmy"]
        self.assertEqual((js["available"], js["agreed"], js["state"], js["label"], js["test_card"]),
                         (True, False, "off", "Not connected", True))
        self.assertIn("Never your files", " ".join(js["lines"]))
        self.assertEqual([l["subtitle"] for l in self.mesh("a", "status")["links"] if l["id"] == "jimmy"],
                         ["Test Jimmy (not the Originator turtle)"])
        self.assertTrue(self.mesh("j", "status")["jimmy"]["is_me"])
        self.share_card("a")
        self.assertIn("agree", self.mesh("a", "jimmy", "connect", "--agree", "000000000000", ok=False))
        self.assertEqual(self.joined(), [])
        got = self.connect("a")
        self.assertEqual((got["state"], got["label"]), ("waiting", "Waiting for Jimmy"))
        self.settle("a")
        rows = self.joined()
        self.assertEqual([(l["name"], l["subtitle"], l["online"], l["dot"], l["state"]) for l in rows],
                         [("Ann", "Joined via Jimmy", True, "green", "live")])
        self.assertEqual(rows[0]["card"], {"model": "medium", "ctx": 32768, "tools": ["browser"], "avail": ""})
        self.assertEqual(self.mesh("a", "status")["jimmy"]["label"], "Connected to Jimmy")
        # the connection carries names, online state and the card only: no messages either way
        self.assertIn("Jimmy carries", self.mesh("a", "message", "jimmy", "--text", "hi", ok=False))
        self.assertIn("Jimmy carries", self.mesh("j", "message", rows[0]["id"], "--text", "hi", ok=False))
        # C1: Jimmy's door and every turtle-net stayed on loopback
        pids = [self.ctl(w, {"op": "status"})["pid"] for w in ("j", "a")] + [self.relay.pid]
        if Path("/proc/net/udp").exists():
            for proto, ip, port, state in udp_tcp_binds(pids):
                if proto.startswith("udp") or state == "0A":
                    self.assertIn(ip, {"0100007F", "00000000000000000000000001000000"})
        self.assertTrue(self.ctl("j", {"op": "status"})["door"])
        self.assertFalse(self.ctl("a", {"op": "status"})["door"])

        # revoke: a goodbye reaches Jimmy, the link is cut here, Ann disappears from Jimmy's view
        st = self.mesh("a", "jimmy", "disconnect")
        self.assertEqual((st["state"], st["agreed"]), ("off", False))
        self.assertEqual([r["result"] for r in self.mesh("a", "ledger")["rows"] if r["kind"] == "goodbye"], ["sent"])
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.assertIn(("in", "knock", "left"), [(r["dir"], r["kind"], r["result"])
                                                 for r in self.mesh("j", "ledger")["rows"]])

        # mesh off disconnects too; mesh on reconnects (the yes stands)
        self.connect("a")
        self.settle("a")
        self.assertEqual([l["name"] for l in self.joined()], ["Ann"])
        self.mesh("a", "off")
        self.assertEqual(self.mesh("a", "status")["jimmy"]["state"], "off")
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.mesh("a", "on")
        self.settle("a")
        self.assertEqual([l["name"] for l in self.joined()], ["Ann"])
        self.assertEqual(self.mesh("a", "status")["jimmy"]["label"], "Connected to Jimmy")

        # Remove Jimmy disconnects and forgets the contact
        self.mesh("a", "remove", "jimmy")
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.assertNotIn("jimmy", [l["id"] for l in self.mesh("a", "status")["links"]])

    def test_pause_and_pausing_jimmy_say_goodbye_and_resume_rejoins(self):
        self.agree_all("a", "Ann")
        self.connect("a")
        self.settle("a")
        self.assertEqual([l["name"] for l in self.joined()], ["Ann"])
        self.mesh("a", "pause")
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.mesh("a", "unpause")
        self.settle("a")
        self.assertEqual([l["name"] for l in self.joined()], ["Ann"])
        # pausing the Jimmy contact (block) says goodbye too; the link stays paused here, Resume joins again
        self.mesh("a", "block", "jimmy")
        self.assertEqual(self.mesh("a", "status")["jimmy"]["state"], "off")
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.mesh("a", "resume", "jimmy")
        self.settle("a")
        self.assertEqual([(l["name"], l["online"]) for l in self.joined()], [("Ann", True)])
        self.assertEqual(self.mesh("a", "status")["jimmy"]["label"], "Connected to Jimmy")

    def test_a_refused_join_is_explained_on_the_users_side(self):
        cons = self.w / "j" / "consent.json"
        c = json.loads(cons.read_text())
        c["jimmy_door"] = {"day": time.strftime("%Y-%m-%d", time.gmtime()), "joins": M.JOINS_DAY}
        cons.write_text(json.dumps(c))
        self.mesh("j", "sync")                       # turtle-net now answers new turtles "not taking new turtles"
        self.agree_all("a", "Ann")
        st = self.connect("a")
        self.assertEqual(st["state"], "waiting")
        self.assertIn("not taking new turtles", st["knock_problem"])
        self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])

    def test_a_hello_from_a_different_key_pauses_the_jimmy_link(self):
        self.agree_all("a", "Ann")
        self.connect("a")
        self.settle("a")
        self.assertEqual(self.mesh("a", "status")["jimmy"]["label"], "Connected to Jimmy")
        # Jimmy's turtle-net (and its binding) stay, but its mesh key is replaced: its next hello is signed by another key
        seed = os.urandom(32)
        (self.w / "j" / "identity.json").write_text(json.dumps({"seed": seed.hex(), "pub": M.ed25519.public_key(seed).hex(),
                                                                "created_at": "2026-12-23T00:00:00Z"}))
        self.mesh("j", "sync", TURTLE_APP_VERSION="0.1.8.1")     # a new version: it says hello again
        self.mesh("a", "sync")
        js = self.mesh("a", "status")["jimmy"]
        self.assertEqual(js["state"], "off")
        self.assertIn("different turtle answered", js["why"])
        self.assertEqual([l["state"] for l in self.mesh("a", "status")["links"] if l["id"] == "jimmy"], ["paused"])

    def test_mesh_on_without_the_jimmy_yes_never_appears(self):
        self.agree_all("b", "Bob")
        for _ in range(2):
            self.mesh("b", "sync")
            self.mesh("j", "sync")
        self.assertEqual(self.joined(), [])
        self.assertEqual(self.mesh("b", "status")["jimmy"]["state"], "off")
        self.assertFalse((self.w / "b" / "net" / "ctl.sock").exists())     # nothing needed turtle-net on Bob's Mac

    def test_cut_here_even_when_jimmy_is_unreachable_and_offline_jimmy_shows_waiting(self):
        self.agree_all("a", "Ann")
        self.mesh("j", "off")                                              # Jimmy's Mac is "offline"
        t = time.time()
        st = self.connect("a")
        self.assertLess(time.time() - t, 90)
        self.assertEqual(st["state"], "waiting")
        self.assertIn("could not be reached", st["knock_problem"])
        t = time.time()
        st = self.mesh("a", "jimmy", "disconnect")
        self.assertLess(time.time() - t, 90)
        self.assertEqual(st["state"], "off")
        self.assertEqual([r["result"] for r in self.mesh("a", "ledger")["rows"] if r["kind"] == "goodbye"],
                         ["not delivered"])
        self.assertFalse(list((self.w / "a" / "net" / "turtle-project").glob("*/a/*.msg")))
        # Leave says goodbye too (best effort) and never hangs on an unreachable Jimmy
        self.connect("a")
        t = time.time()
        self.assertTrue(self.mesh("a", "leave", "--delete")["deleted"])
        self.assertLess(time.time() - t, 90)

    def test_a_fake_jimmy_is_refused(self):
        self.agree_all("f", "Jimmy", card=False)
        fake = self.mesh("f", "jimmy", "export", card=False)
        real = json.loads(self.card.read_text())
        self.agree_all("a", "Ann")
        # (1) Jimmy's key with someone else's address, signed by them: the binding does not check out
        bad = dict(real, net=fake["net"])
        # (2) Jimmy's signature moved onto someone else's address
        moved = dict(real, net=dict(real["net"], endpoint=fake["net"]["endpoint"]))
        for c in (bad, moved):
            p = self.w / "card_bad.json"
            p.write_text(json.dumps(c))
            st = self.mesh("a", "jimmy", "show", TURTLE_TEST_JIMMY_CARD=str(p))
            self.assertFalse(st["available"])
            v = st["version"]
            self.assertIn("internet address", self.mesh("a", "jimmy", "connect", "--agree", v, ok=False,
                                                         TURTLE_TEST_JIMMY_CARD=str(p)))
        # (3) the fake knocks on the real Jimmy's door with a card naming another turtle's address: refused
        self.connect("a")
        self.settle("a")
        a_ep = self.ctl("a", {"op": "status"})["endpoint"]
        import mesh as Mf
        os.environ["MESH_HOME"] = str(self.w / "f")
        try:
            with Mf.Store(self.w / "f") as st:
                knock = {"kind": "turtle-jimmy-knock", "v": 1, "seq": 0, "card": Mf.ping_card(
                    st, a_ep, self.relay_url, secret_hex="22" * 32)}
        finally:
            os.environ.pop("MESH_HOME", None)
        self.mesh("f", "sync", card=False)     # its turtle-net is running
        self.ctl("f", {"op": "status"})
        r = self.ctl("f", {"op": "knock", "endpoint": self.ctl("j", {"op": "status"})["endpoint"],
                            "relay": self.relay_url, "card": knock})
        self.assertTrue(r.get("ok"), r)        # the door queues it; Jimmy's toolkit checks it
        self.mesh("j", "sync")
        self.assertEqual([l["name"] for l in self.joined()], ["Ann"])
        self.assertEqual(self.mesh("j", "status")["jimmy"]["refused_today"], 1)
        # (4) a turtle that is not Jimmy takes no knocks at all
        r = self.ctl("f", {"op": "knock", "endpoint": a_ep, "relay": self.relay_url, "card": knock})
        self.assertIn("error", r)



class JimmyChecks(unittest.TestCase):
    """Jimmy's side without the network: what a knock can and cannot make Jimmy store."""

    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-jimmy-unit-"))
        self.env = {k: os.environ.get(k) for k in ("MESH_HOME", "TURTLE_TEST_JIMMY_CARD")}
        os.environ["MESH_HOME"] = str(self.w / "j")
        with M.Store(self.w / "j", create=True) as st:
            M.cmd_on(st, M.EXPLAIN_VERSION, "Jimmy")
            pub = st.identity()["pub"]
        (self.w / "card.json").write_text(json.dumps({"public_key": pub}))
        os.environ["TURTLE_TEST_JIMMY_CARD"] = str(self.w / "card.json")
        self.n = 0

    def tearDown(self):
        for k, v in self.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.w, ignore_errors=True)

    def joiner(self, name="Ann"):
        """A user's turtle (its own home) and its knock: a signed ping card with a fresh link secret."""
        self.n += 1
        root = self.w / f"u{self.n}"
        os.environ["MESH_HOME"] = str(root)
        try:
            with M.Store(root, create=True) as st:
                M.cmd_on(st, M.EXPLAIN_VERSION, name)
                ep = ("%02x" % self.n) * 32
                card = M.ping_card(st, ep, "", secret_hex=os.urandom(32).hex())
                bye = {"kind": "turtle-jimmy-bye", "v": 1, "pub": st.identity()["pub"],
                       "tag": M.tag_of(bytes.fromhex(card["secret"])), "at": int(time.time())}
                bye["sig"] = M.ed25519.sign(bytes.fromhex(st.identity()["seed"]),
                                            M.JIMMY_BYE_CTX + M._canon(bye)).hex()
        finally:
            os.environ["MESH_HOME"] = str(self.w / "j")
        return ep, {"kind": "turtle-jimmy-knock", "v": 1, "seq": 3, "card": card}, bye

    def jimmy(self):
        st = M.Store(self.w / "j")
        st.__enter__()
        self.addCleanup(st.__exit__)
        return st

    def via(self, st):
        return [l for l in st.links.values() if l.get("via_jimmy")]

    def test_knock_makes_one_live_link_numbered_after_what_the_user_read(self):
        st = self.jimmy()
        self.assertTrue(M.is_me_jimmy(st))
        ep, k, _ = self.joiner()
        M.jimmy_take(st, ep, k)
        (l,) = self.via(st)
        self.assertEqual((l["name"], l["state"], l["role"], l["out_seq"]), ("Ann", "live", "b", 4))  # hello = seq 4
        M.jimmy_take(st, ep, k)                                       # the daily knock again: refreshed, not doubled
        self.assertEqual(len(self.via(st)), 1)

    def test_refused_knocks_store_nothing_and_are_counted(self):
        st = self.jimmy()
        ep, k, bye = self.joiner()
        bad = [("ff" * 32, k),                                        # sent from another address than its card
               (ep, dict(k, seq=-1)), (ep, dict(k, extra=1)), (ep, {"kind": "turtle-jimmy-knock"}),
               (ep, dict(k, card=dict(k["card"], name="Eve"))),        # card changed after signing
               (ep, "x" * 100), (ep, None), (ep, dict(bye, sig="00" * 64))]
        for frm, x in bad:
            M.jimmy_take(st, frm, x)
        self.assertEqual(self.via(st), [])
        self.assertEqual(st.consent["jimmy_door"]["refused"], len(bad))

    def test_goodbye_needs_the_joiners_signature(self):
        st = self.jimmy()
        ep, k, bye = self.joiner()
        ep2, k2, bye2 = self.joiner("Bob")
        M.jimmy_take(st, ep, k)
        M.jimmy_take(st, ep2, k2)
        M.jimmy_take(st, ep, dict(bye2, tag=bye["tag"]))              # Bob's signature on Ann's link: refused
        self.assertEqual(len(self.via(st)), 2)
        M.jimmy_take(st, ep, bye)
        self.assertEqual([l["name"] for l in self.via(st)], ["Bob"])

    def test_daily_and_total_caps(self):
        st = self.jimmy()
        old = M.JOINS_DAY, M.JOINED_MAX
        try:
            M.JOINS_DAY, M.JOINED_MAX = 2, 3
            for _ in range(3):
                M.jimmy_take(st, *self.joiner()[:2])
            self.assertEqual(len(self.via(st)), 2)
            st.consent["jimmy_door"]["day"] = "1999-01-01"            # next day: one more, then full
            for _ in range(2):
                M.jimmy_take(st, *self.joiner()[:2])
            self.assertEqual(len(self.via(st)), 3)
        finally:
            M.JOINS_DAY, M.JOINED_MAX = old

    def test_full_jimmy_makes_room_from_never_online_joiners_first(self):
        st = self.jimmy()
        old = M.JOINED_MAX
        try:
            M.JOINED_MAX = 2
            ep1, k1, _ = self.joiner("Fake")
            ep2, k2, _ = self.joiner("Real")
            M.jimmy_take(st, ep1, k1)
            M.jimmy_take(st, ep2, k2)
            M.jimmy_seen(st, {ep2: int(time.time())})                 # Real reached Jimmy; Fake never did
            M.jimmy_take(st, *self.joiner("New")[:2])
            self.assertEqual(sorted(l["name"] for l in self.via(st)), ["New", "Real"])
            st.save()
            self.assertFalse(M.jimmy_door_full(st.root))              # New never reached Jimmy: it can make room
            M.jimmy_seen(st, {l["net_peer"]["endpoint"]: int(time.time()) for l in self.via(st)})
            st.save()
            self.assertTrue(M.jimmy_door_full(st.root))               # both online: full, the door says so
            M.jimmy_take(st, *self.joiner("Late")[:2])
            self.assertEqual(sorted(l["name"] for l in self.via(st)), ["New", "Real"])
        finally:
            M.JOINED_MAX = old

    def test_paused_joiner_is_never_replaced_and_joiners_get_a_small_budget(self):
        st = self.jimmy()
        ep, k, _ = self.joiner()
        M.jimmy_take(st, ep, k)
        (l,) = self.via(st)
        st.save()
        pv = next(iter(M.net_links(st.root)[0].values()))
        self.assertEqual({k_: v for k_, v in pv["peers"][ep].items() if k_ in M.JOINED_BUDGET}, M.JOINED_BUDGET)
        self.assertEqual(pv["peers"][ep]["pull_every"], 0)
        l["created_at"] = M.iso(time.time() - 2 * M.QUIET_S)          # quiet for two hours: pulled less often
        st.save()
        self.assertEqual(next(iter(M.net_links(st.root)[0].values()))["peers"][ep]["pull_every"], M.QUIET_PULL)
        M.cmd_block(st, l["id"])
        M.jimmy_take(st, ep, k)                                        # the same turtle knocks again: refused
        self.assertEqual([x["state"] for x in self.via(st)], ["blocked"])
        (l,) = self.via(st)                                            # re-check: silence never forgets a paused
        for f in ("net_seen", "knock_at"):                             # turtle, so it cannot rejoin live later
            l.pop(f, None)
        l["created_at"] = M.iso(time.time() - M.JOINED_FORGET - 60)
        M.jimmy_seen(st, {})
        M.jimmy_take(st, ep, k)
        self.assertEqual([x["state"] for x in self.via(st)], ["blocked"])

    def test_online_offline_and_forgotten_after_30_days_of_silence(self):
        st = self.jimmy()
        ep, k, _ = self.joiner()
        M.jimmy_take(st, ep, k)
        (l,) = self.via(st)
        M.jimmy_seen(st, {ep: int(time.time()) - 10})
        self.assertEqual((M.public_link(l)["online"], M.public_link(l)["dot"]), (True, "green"))
        M.jimmy_seen(st, {ep: int(time.time()) - M.ONLINE_S - 60})     # older news never moves it back
        self.assertTrue(M.public_link(l)["online"])
        l["net_seen"] = int(time.time()) - M.ONLINE_S - 60
        self.assertEqual((M.public_link(l)["online"], M.public_link(l)["dot"]), (False, "gray"))
        for f in ("net_seen", "knock_at"):
            l[f] = int(time.time()) - M.JOINED_FORGET - 60
        l["created_at"] = M.iso(time.time() - M.JOINED_FORGET - 60)
        M.jimmy_seen(st, {})
        self.assertEqual(self.via(st), [])

    def test_joiner_messages_are_not_kept_and_stray_files_are_removed(self):
        st = self.jimmy()
        ep, k, _ = self.joiner()
        M.jimmy_take(st, ep, k)
        (l,) = self.via(st)
        M.handle(st, l["id"], 1, {"kind": "msg", "at": 1, "text": "buy now"}, b"x")
        self.assertFalse(l.get("messages"))
        box = M.plain_dir(l, "a", make=True)
        (box / "junk.bin").write_bytes(b"x" * 1000)
        M.receive(st, l["id"])
        self.assertFalse((box / "junk.bin").exists())

    def test_test_card_is_never_honoured_inside_the_app(self):
        real = M._in_app
        try:
            M._in_app = lambda: True
            self.assertEqual(M.jimmy_path(), (M.JIMMY, False))
        finally:
            M._in_app = real
        self.assertEqual(M.jimmy_path(), (self.w / "card.json", True))
        self.assertTrue(M.jimmy_card()["subtitle"].startswith("Test Jimmy"))


if __name__ == "__main__":
    unittest.main()
