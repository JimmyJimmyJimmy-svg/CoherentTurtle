#!/usr/bin/env python3
"""Turtle 0.1.4 mesh (core/mesh): opt-in pings between turtles over a shared folder.

Hermetic: temp mesh homes and a temp shared folder, no network. Covers consent, the ledger (append-only, chained),
the caps (size, per-day in/out, bad notes -> pause), the inbound path (data only, typed fields, replays, forged and
foreign notes, symlinks, identity change lowers standing only), block/remove/leave, Jimmy, and two turtles run as
separate processes end to end through `organism mesh`.
  python3 tests/runtime/test_mesh.py
"""
import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "mesh"))
import ed25519  # noqa: E402
import mesh  # noqa: E402

V = mesh.EXPLAIN_VERSION


class Pair(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-mesh-"))
        (self.w / "share").mkdir()
        self.share = str(self.w / "share")

    def tearDown(self):
        shutil.rmtree(self.w, ignore_errors=True)

    def st(self, who):
        return mesh.Store(self.w / who)

    def on(self, who, name):
        with mesh.Store(self.w / who, create=True) as s:
            mesh.cmd_on(s, V, name)

    def linked(self):
        self.on("a", "Alice")
        self.on("b", "Bob")
        with self.st("a") as s:
            inv = mesh.cmd_invite(s, self.share, "")
        with self.st("b") as s:
            lb = mesh.cmd_join(s, inv["code"], self.share, "")["id"]
        with self.st("a") as s:
            mesh.cmd_sync(s)
        return inv["id"], lb

    def link(self, who, lid):
        with self.st(who) as s:
            return dict(s.links[lid])

    def ledger(self, who):
        return mesh.ledger_rows(self.w / who)


class Crypto(unittest.TestCase):
    def test_rfc8032_vector_1(self):
        sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        pk = ed25519.public_key(sk)
        self.assertEqual(pk.hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig = ed25519.sign(sk, b"")
        self.assertTrue(sig.hex().startswith("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb882"))
        self.assertTrue(ed25519.verify(pk, b"", sig))
        self.assertFalse(ed25519.verify(pk, b"x", sig))
        bad = bytearray(sig); bad[40] ^= 1
        self.assertFalse(ed25519.verify(pk, b"", bytes(bad)))

    def test_against_cryptography_if_present(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
        except ImportError:
            self.skipTest("cryptography not installed")
        for i in range(3):
            seed = os.urandom(32)
            k = Ed25519PrivateKey.from_private_bytes(seed)
            from cryptography.hazmat.primitives import serialization as ser
            pub = k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
            self.assertEqual(ed25519.public_key(seed), pub)
            msg = os.urandom(50)
            self.assertEqual(ed25519.sign(seed, msg), k.sign(msg))
            Ed25519PublicKey.from_public_bytes(pub).verify(ed25519.sign(seed, msg), msg)

    def test_seal_roundtrip_and_tamper(self):
        s = os.urandom(32)
        blob = mesh.seal(s, "a", 3, {"kind": "ping", "at": 1, "nonce": "0" * 32})
        self.assertEqual(mesh.unseal(s, "a", 3, blob)["kind"], "ping")
        for role, seq, key in (("b", 3, s), ("a", 4, s), ("a", 3, os.urandom(32))):
            with self.assertRaises(mesh.Refused):
                mesh.unseal(key, role, seq, blob)
        for i in (7, 20, len(blob) - 1):
            t = bytearray(blob); t[i] ^= 1
            with self.assertRaises(mesh.Refused):
                mesh.unseal(s, "a", 3, bytes(t))
        self.assertNotIn(b"ping", blob)

    def test_typed_fields_only(self):
        ok = {"kind": "ping", "at": 1, "nonce": "a" * 32}
        mesh.typed(dict(ok))
        for bad in ({**ok, "extra": 1}, {**ok, "nonce": "A" * 32}, {**ok, "at": "1"}, {**ok, "at": True},
                    {"kind": "run", "at": 1}, {"kind": "hello", "at": 1, "name": "x" * 41, "version": "1",
                                               "pub": "a" * 64, "sig": "a" * 128},
                    {"kind": "hello", "at": 1, "name": "x", "version": "1; rm", "pub": "a" * 64, "sig": "a" * 128},
                    [1], "ping"):
            with self.assertRaises(mesh.Refused):
                mesh.typed(bad)
        h = mesh.typed({"kind": "hello", "at": 1, "name": "Ev‮il\nname", "version": "1", "pub": "a" * 64,
                        "sig": "a" * 128})
        self.assertEqual(h["name"], "Evilname")


class Consent(Pair):
    def test_off_by_default_and_needs_current_explanation(self):
        with self.st("a") as s:
            self.assertFalse(mesh.cmd_status(s)["on"])
            for f in (lambda: mesh.cmd_invite(s, self.share, ""), lambda: mesh.cmd_ping(s, "x"),
                      lambda: mesh.cmd_card(s)):
                self.assertRaises(mesh.Refused, f)
            self.assertRaises(mesh.Refused, mesh.cmd_on, s, "old", "A")
            self.assertRaises(mesh.Refused, mesh.cmd_on, s, V, "  ")
            self.assertEqual(mesh.cmd_sync(s), {"accepted": 0})
        self.assertFalse((self.w / "a" / "identity.json").exists())

    def test_explanation_covers_what_owner_asked(self):
        text = " ".join(t for _, t in mesh.EXPLAIN).lower()
        for must in ("ping", "never your files", "prompts", "models, keys", "own record", "block", "pause", "leave",
                     "delete", "jimmy", "originator turtle", "relay", "internet", "cannot run anything"):
            self.assertIn(must, text)
        self.assertIn("in settings", text)
        for jargon in ("coherence", "hodge", "b_leak", "binder", "scaffold", "selection"):
            self.assertNotIn(jargon, text)

    def test_jimmy_prelisted_removable_never_returns(self):
        self.on("a", "Alice")
        st = json.loads(subprocess.run([sys.executable, "-B", str(KIT / "core/mesh/mesh.py"), "status", "--json"],
                                       env={**os.environ, "MESH_HOME": str(self.w / "a")}, capture_output=True,
                                       text=True).stdout)
        j = [l for l in st["links"] if l["id"] == "jimmy"][0]
        self.assertEqual((j["name"], j["subtitle"], j["state"]), ("Jimmy", "Originator turtle", "contact"))
        self.assertFalse(list((self.w / "share").iterdir()))   # nothing sent anywhere
        with self.st("a") as s:
            self.assertRaises(mesh.Refused, mesh.cmd_ping, s, "jimmy")
            mesh.cmd_remove(s, "jimmy")
            mesh.cmd_on(s, V, "Alice")
            self.assertNotIn("jimmy", s.links)

    def test_jimmy_card_is_real_and_matches_fingerprint(self):
        card = json.loads(mesh.JIMMY.read_text())
        j = mesh.jimmy_card()
        self.assertTrue(j["pub"])
        self.assertEqual(j["fingerprint"], card["fingerprint"])
        self.assertEqual(j["fingerprint"], mesh.fingerprint(card["public_key"]))
        self.on("a", "Alice")
        with self.st("a") as s:
            link = mesh.public_link(s.links["jimmy"])
        self.assertEqual(link["fingerprint"], card["fingerprint"])
        self.assertIsNone(link.get("note"))
        self.assertTrue(link["is_jimmy"])
        self.assertNotIn("later update", (KIT / "core/mesh/mesh.py").read_text())

    def test_0_1_4_placeholder_jimmy_gets_key_on_update_removed_never_returns(self):
        card = json.loads(mesh.JIMMY.read_text())
        for who in ("a", "b", "c"):
            self.on(who, who.upper())
            with self.st(who) as s:     # as written by 0.1.4: placeholder contact, no key
                s.links["jimmy"].update(peer_pub=None, fingerprint=None,
                                        note="Jimmy's contact card arrives with a later update.")
                s.save()
        with self.st("b") as s:
            mesh.cmd_remove(s, "jimmy")
        with self.st("c") as s:          # a key already present is never replaced
            s.links["jimmy"]["peer_pub"] = "ab" * 32
            s.save()
        with self.st("a") as s:
            j = s.links["jimmy"]
            self.assertEqual((j["peer_pub"], j["fingerprint"], j.get("note")),
                             (card["public_key"], card["fingerprint"], None))
        rows, ok = mesh.ledger_rows(self.w / "a")
        self.assertTrue(ok)
        self.assertEqual(sum(r["result"] == "card filled" for r in rows), 1)
        with self.st("a") as s:          # idempotent: no second fill row
            pass
        self.assertEqual(sum(r["result"] == "card filled" for r in mesh.ledger_rows(self.w / "a")[0]), 1)
        with self.st("b") as s:
            self.assertNotIn("jimmy", s.links)
        with self.st("c") as s:
            self.assertEqual(s.links["jimmy"]["peer_pub"], "ab" * 32)


    def test_real_jimmy_card_carries_a_binding_signed_by_jimmys_key(self):
        # 0.1.8-test.8: the owner's export from Jimmy's Mac; jimmy_card() verifies it with check_binding (live)
        card = json.loads(mesh.JIMMY.read_text())
        j = mesh.jimmy_card()
        self.assertIsNotNone(j["net"], "Jimmy's binding is missing, bad or expired")
        self.assertEqual(j["net"], card["net"])
        self.assertTrue(card["net"]["relay"].startswith("https://"))
        self.assertGreater(card["net"]["not_after"], time.time() + 14 * 86400,
                           "Jimmy's binding expires within two weeks: ask the owner for a fresh export")
        bad = dict(card["net"], endpoint="00" * 32)
        self.assertRaises(mesh._project().Refused, mesh._project().check_binding, bad, card["public_key"])

    def test_0_1_8_existing_jimmy_contact_picks_up_the_binding_never_a_key(self):
        card = json.loads(mesh.JIMMY.read_text())
        for who in ("a", "b", "c", "d", "e"):
            self.on(who, who.upper())
        st = json.loads(subprocess.run([sys.executable, "-B", str(KIT / "core/mesh/mesh.py"), "jimmy", "show", "--json"],
                                       env={**os.environ, "MESH_HOME": str(self.w / "a")}, capture_output=True,
                                       text=True, stdin=subprocess.DEVNULL).stdout)
        self.assertTrue(st["available"], st)              # a test.7 contact (key, no binding) can connect now
        self.assertIsNone(st["why"], st)
        with self.st("a") as s:
            self.assertEqual(s.links["jimmy"]["state"], "contact")
            self.assertNotIn("net_peer", s.links["jimmy"])   # contacts read the binding from the card on yes
        older = dict(card["net"], not_after=card["net"]["not_after"] - 86400, endpoint="11" * 32)
        newer = dict(card["net"], not_after=card["net"]["not_after"] + 86400, endpoint="22" * 32)
        setups = {"b": (card["public_key"], older), "c": ("ab" * 32, older), "d": (card["public_key"], newer)}
        for who, (pub, net) in setups.items():
            with self.st(who) as s:     # a link that joined Jimmy before this card arrived
                s.links["jimmy"].update(jimmy_joined=True, state="live", carrier="internet", peer_pub=pub,
                                        net_peer=dict(net))
                s.save()
        with self.st("e") as s:
            mesh.cmd_remove(s, "jimmy")
        with self.st("b") as s:         # same key, older binding: takes Jimmy's newer one, once
            self.assertEqual(s.links["jimmy"]["net_peer"], card["net"])
            self.assertEqual(s.links["jimmy"]["peer_pub"], card["public_key"])
        with self.st("b") as s:
            pass
        rows = mesh.ledger_rows(self.w / "b")[0]
        self.assertEqual(sum(r["result"] == "address updated" for r in rows), 1)
        with self.st("c") as s:         # another key: nothing changes, the key is never replaced
            self.assertEqual((s.links["jimmy"]["peer_pub"], s.links["jimmy"]["net_peer"]), ("ab" * 32, older))
        with self.st("d") as s:         # a newer binding than the card's is never rolled back
            self.assertEqual(s.links["jimmy"]["net_peer"], newer)
        with self.st("e") as s:         # removed Jimmy never comes back
            self.assertNotIn("jimmy", s.links)


class Flow(Pair):
    def test_ping_pong_and_ledgers_on_both_sides(self):
        la, lb = self.linked()
        self.assertEqual(self.link("a", la)["state"], "live")
        self.assertEqual(self.link("a", la)["name"], "Bob")
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)
        with self.st("b") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)
        self.assertIn("last_pong", self.link("b", lb))
        for who, want in (("a", ["hello:out", "hello:in", "ping:in", "pong:out"]),
                          ("b", ["hello:out", "hello:in", "ping:out", "pong:in"])):
            rows, ok = self.ledger(who)
            self.assertTrue(ok)
            got = [f'{r["kind"]}:{r["dir"]}' for r in rows if r["dir"] != "local"]
            self.assertEqual(got, want, who)
            self.assertFalse(any("nonce" in r or "secret" in r for r in rows))

    def test_ledger_tamper_detected(self):
        self.linked()
        p = self.w / "a" / "ledger.jsonl"
        lines = p.read_text().splitlines()
        r = json.loads(lines[1]); r["result"] = "edited"; lines[1] = json.dumps(r, sort_keys=True)
        p.write_text("\n".join(lines) + "\n")
        self.assertFalse(self.ledger("a")[1])

    def test_replay_and_unasked_pong_refused(self):
        la, lb = self.linked()
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        box = Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "b"
        saved = (box / "0000000002.msg").read_bytes()
        with self.st("a") as s:
            mesh.cmd_sync(s)
        (box / "0000000002.msg").write_bytes(saved)      # same note again: already read
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 0)
        # a pong nobody asked for, properly sealed by the peer
        secret = bytes.fromhex(self.link("a", la)["secret"])
        (box / "0000000009.msg").write_bytes(mesh.seal(secret, "b", 9, {"kind": "pong", "at": 1, "reply_to": "c" * 32}))
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 0)
        self.assertIn("refused", [r["result"] for r in self.ledger("a")[0]])

    def test_inbound_is_data_only(self):
        """Hostile notes from a linked peer: nothing outside the mesh folder changes and nothing runs."""
        la, lb = self.linked()
        secret = bytes.fromhex(self.link("a", la)["secret"])
        box = Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "b"
        target = self.w / "victim.txt"
        target.write_text("keep")
        (box / "0000000010.msg").symlink_to(target)
        (box / "0000000011.msg").write_bytes(b"x" * (mesh.MAX_MSG + 10))
        (box / "../../../../evil.msg").resolve()
        (box / "notes.txt").write_text("hi")
        if hasattr(os, "mkfifo"):    # Windows: a FIFO cannot exist in a folder (named pipes live only under \\.\pipe\): this attack cannot happen there
            os.mkfifo(box / "0000000012.msg")
        (box / "0000000013.msg").write_bytes(mesh.seal(secret, "b", 13, {"kind": "run", "at": 1, "cmd": "touch /tmp/x"}))
        (box / "0000000014.msg").write_bytes(mesh.seal(secret, "a", 14, {"kind": "ping", "at": 1, "nonce": "d" * 32}))
        before = {p: p.stat().st_mtime_ns for p in self.w.rglob("*") if "share" not in p.parts and p.is_file()
                  and p.parent.name not in ("a",)}
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 0)
        self.assertEqual(target.read_text(), "keep")
        after = {p: p.stat().st_mtime_ns for p in before}
        self.assertEqual(before, after)
        refused = [r for r in self.ledger("a")[0] if r["result"] == "refused"]
        # notes.txt is not a note: ignored, not counted; the FIFO case exists only where FIFOs do (not Windows)
        self.assertEqual(len(refused), 5 if hasattr(os, "mkfifo") else 4)
        src = (KIT / "core/mesh/mesh.py").read_text()
        names = {n.names[0].name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
        names |= {n.module for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)}
        for banned in ("subprocess", "socket", "urllib", "http", "pty", "multiprocessing", "ctypes"):
            self.assertNotIn(banned, names)
        for call in ("os.system", "os.exec", "os.spawn", "os.popen", "eval(", "exec(", "pickle", "__import__"):
            self.assertNotIn(call, src)

    def test_bad_notes_pause_link(self):
        la, _ = self.linked()
        box = Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "b"
        for i in range(mesh.SLIP_DAY + 5):
            (box / f"{100 + i:010d}.msg").write_bytes(os.urandom(100))
        with self.st("a") as s:
            mesh.cmd_sync(s)
        self.assertEqual(self.link("a", la)["state"], "paused")
        with self.st("a") as s:
            mesh.cmd_sync(s)       # refused files are not counted twice; paused link is not read
            self.assertEqual(s.links[la]["counts"]["slip"], mesh.SLIP_DAY)
            mesh.cmd_resume(s, la)
        self.assertEqual(self.link("a", la)["state"], "live")

    def test_daily_caps(self):
        la, lb = self.linked()
        with self.st("b") as s:
            s.links[lb]["counts"] = {"day": mesh.today(), "out": mesh.OUT_DAY}
            s.save()
            self.assertRaises(mesh.Refused, mesh.cmd_ping, s, lb)
        secret = bytes.fromhex(self.link("a", la)["secret"])
        box = Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "b"
        with self.st("a") as s:
            s.links[la]["counts"] = {"day": mesh.today(), "in": mesh.IN_DAY - 1}
            s.save()
        for q in (20, 21):
            (box / f"{q:010d}.msg").write_bytes(mesh.seal(secret, "b", q, {"kind": "ping", "at": 1, "nonce": "e" * 32}))
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)

    def test_identity_change_only_lowers_standing(self):
        la, lb = self.linked()
        fp = self.link("a", la)["fingerprint"]
        secret = bytes.fromhex(self.link("a", la)["secret"])
        other = os.urandom(32)
        pub = ed25519.public_key(other).hex()
        sig = ed25519.sign(other, mesh.hello_bytes(self.link("a", la)["tag"], "b", pub)).hex()
        box = Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "b"
        (box / "0000000030.msg").write_bytes(mesh.seal(secret, "b", 30, {"kind": "hello", "at": 1, "name": "Bob",
                                                                         "version": "1", "pub": pub, "sig": sig}))
        with self.st("a") as s:
            mesh.cmd_sync(s)
            self.assertEqual(s.links[la]["state"], "paused")
            self.assertEqual(s.links[la]["fingerprint"], fp)
            self.assertRaises(mesh.Refused, mesh.cmd_resume, s, la)
        # a hello signed for the other role (reflection) is refused
        with self.st("b") as s:
            ident = s.identity()
        sig = ed25519.sign(bytes.fromhex(ident["seed"]), mesh.hello_bytes(self.link("a", la)["tag"], "a", ident["pub"]))
        self.assertFalse(ed25519.verify(bytes.fromhex(ident["pub"]),
                                        mesh.hello_bytes(self.link("a", la)["tag"], "b", ident["pub"]), sig))

    def test_block_remove_leave(self):
        la, lb = self.linked()
        box_b = Path(self.share) / "turtle-mesh" / self.link("b", lb)["tag"] / "b"
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("a") as s:
            mesh.cmd_block(s, la)
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 0)
        self.assertFalse(list((Path(self.share) / "turtle-mesh" / self.link("a", la)["tag"] / "a").glob("*.msg")))
        with self.st("b") as s:
            mesh.cmd_leave(s)
        self.assertFalse(list(box_b.glob("*.msg")))
        for n in ("identity.json", "ledger.jsonl", "links.json"):
            self.assertFalse((self.w / "b" / n).exists())
        with self.st("b") as s:
            self.assertFalse(mesh.cmd_status(s)["on"])

    def test_code_single_use_and_bad_codes(self):
        self.on("a", "Alice"); self.on("b", "Bob")
        with self.st("a") as s:
            code = mesh.cmd_invite(s, self.share, "")["code"]
        with self.st("b") as s:
            mesh.cmd_join(s, code, self.share, "")
            self.assertRaises(mesh.Refused, mesh.cmd_join, s, code, self.share, "")
            self.assertRaises(mesh.Refused, mesh.cmd_join, s, "turtle-mesh1-abc", self.share, "")
            self.assertRaises(mesh.Refused, mesh.cmd_join, s, "hello", self.share, "")
            self.assertRaises(mesh.Refused, mesh.cmd_invite, s, str(self.w / "nope"), "")
            self.assertRaises(mesh.Refused, mesh.cmd_invite, s, str(self.w / "b"), "")

    def test_two_processes_end_to_end(self):
        org = organism_cmd.organism(KIT)

        def run(who, *a):
            r = subprocess.run([*org, "mesh", *a, "--json"], capture_output=True, text=True, timeout=60,
                               env={**os.environ, "MESH_HOME": str(self.w / who), "TURTLE_APP_VERSION": "0.1.4"})
            return json.loads(r.stdout)
        run("a", "on", "--agree", V, "--name", "Alice")
        run("b", "on", "--agree", V, "--name", "Bob")
        code = run("a", "invite", "--folder", self.share)["code"]
        lb = run("b", "join", "--code", code, "--folder", self.share)["id"]
        run("a", "sync")
        run("b", "ping", lb)
        self.assertEqual(run("a", "sync")["accepted"], 1)
        self.assertEqual(run("b", "sync")["accepted"], 1)
        b = run("b", "status")
        live = [l for l in b["links"] if l["id"] == lb][0]
        self.assertEqual((live["state"], live["name"], live["version"]), ("live", "Alice", "0.1.4"))
        self.assertTrue(run("a", "ledger")["intact"])
        self.assertEqual(run("a", "card")["fingerprint"], b["links"][1]["fingerprint"] if b["links"][1]["id"] == lb
                         else live["fingerprint"])


class Messages(Pair):
    """0.1.7 M3: short typed messages and project invitations between linked turtles."""

    def test_message_roundtrip_plain_text_unread_and_ledger(self):
        la, lb = self.linked()
        with self.st("b") as s:
            mesh.cmd_message(s, lb, "hi \u202eevil\x07 there\nsecond line")
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)
            self.assertEqual(mesh.public_link(s.links[la])["unread"], 1)
            got = mesh.cmd_messages(s, la, mark_read=False)
            self.assertEqual(got["messages"][-1]["text"], "hi evil there\nsecond line")
            self.assertEqual(got["messages"][-1]["dir"], "in")
            self.assertTrue(got["can_send"])
            mesh.cmd_messages(s, la)
            self.assertEqual(s.links[la]["unread"], 0)
        with self.st("b") as s:
            self.assertEqual(mesh.cmd_messages(s, lb)["messages"][-1]["dir"], "out")
        rows, ok = self.ledger("a")
        self.assertTrue(ok)
        self.assertIn("msg", [r["kind"] for r in rows])
        self.assertFalse(any("evil" in json.dumps(r) for r in rows))      # the words stay out of the record

    def test_size_empty_old_peer_and_state_refused(self):
        la, lb = self.linked()
        with self.st("b") as s:
            self.assertRaises(mesh.Refused, mesh.cmd_message, s, lb, "x" * 501)
            self.assertRaises(mesh.Refused, mesh.cmd_message, s, lb, " \n ")
            s.links[lb]["version"] = "0.1.6.1"
            with self.assertRaisesRegex(mesh.Refused, "older Turtle"):
                mesh.cmd_message(s, lb, "hi")
            got = mesh.cmd_messages(s, lb)
            self.assertFalse(got["can_send"])
            self.assertIn("older Turtle", got["why_not"])
            s.links[lb]["version"] = "0.1.7-test.3"
            mesh.cmd_block(s, lb)
            self.assertRaises(mesh.Refused, mesh.cmd_message, s, lb, "hi")
        with self.assertRaises(mesh.Refused):
            mesh.typed({"kind": "msg", "at": 1, "text": "x" * 501})
        with self.assertRaises(mesh.Refused):
            mesh.typed({"kind": "invite", "at": 1, "project": "P", "part": "web", "code": "rm -rf", "expires": 1})
        ok = mesh.typed({"kind": "invite", "at": 1, "project": "P", "part": "web", "code": "4721-amber-falcon",
                         "expires": 1})
        self.assertEqual(ok["code"], "4721-amber-falcon")

    def test_pings_keep_working_on_016_agreement_messages_need_new_one(self):
        la, lb = self.linked()
        with self.st("a") as s:
            s.consent["agreed"] = mesh.EXPLAIN_PINGS_ONLY[0]
            s.save()
            self.assertTrue(mesh.agreed_ok(s, internet=True))
            self.assertRaisesRegex(mesh.Refused, "agree", mesh.cmd_message, s, la, "hi")
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
            mesh.cmd_message(s, lb, "hello")
        with self.st("a") as s:
            mesh.cmd_sync(s)
            self.assertEqual(s.links[la]["state"], "live")                  # not counted as bad notes
            self.assertEqual(mesh.cmd_messages(s, la)["messages"], [])          # held until the yes
            s.consent["agreed"] = mesh.EXPLAIN_VERSION
            s.save()
            self.assertEqual([x["text"] for x in mesh.cmd_messages(s, la)["messages"]], ["hello"])
        rows, _ = self.ledger("a")
        self.assertIn("msg", [r["kind"] for r in rows])

    def test_update_reannounces_version(self):
        la, lb = self.linked()
        with self.st("a") as s:
            s.links[la]["version"] = "0.1.6.1"          # what a learned before b updated
            s.save()
        with self.st("b") as s:
            s.links[lb]["hello_v"] = "0.1.6.1"
            s.save()
            mesh.cmd_sync(s)
            self.assertEqual(s.links[lb]["hello_v"], mesh.app_version())
        with self.st("a") as s:
            mesh.cmd_sync(s)
            self.assertEqual(s.links[la]["version"], mesh.app_version())
            self.assertTrue(mesh.public_link(s.links[la])["reads_messages"])

    def test_app_version_inside_app_reads_info_plist(self):
        # the in-app suites (and Terminal use) run the bundled toolkit without TURTLE_APP_VERSION and without
        # mac/brand.env: the version must come from the app's Info.plist, never "0" (mac-app run 50897387465)
        import plistlib
        with tempfile.TemporaryDirectory() as td:
            contents = Path(td) / "Coherent Turtle.app" / "Contents"
            kit = contents / "Resources" / "toolkit" / "core" / "mesh"
            kit.mkdir(parents=True)
            for f in ("mesh.py", "ed25519.py"):
                shutil.copy(KIT / "core" / "mesh" / f, kit / f)
            (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "0.1.7"}))
            env = {k: v for k, v in os.environ.items() if k != "TURTLE_APP_VERSION"}
            code = "import sys; sys.path.insert(0, sys.argv[1]); import mesh; print(mesh.app_version())"
            out = subprocess.run([sys.executable, "-I", "-c", code, str(kit)], env=env, capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(out.stdout.strip(), "0.1.7", out.stderr)
            (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "bad version!"}))
            out = subprocess.run([sys.executable, "-I", "-c", code, str(kit)], env=env, capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(out.stdout.strip(), "0", out.stderr)

    def test_shared_lists_what_travels(self):
        la, _ = self.linked()
        with self.st("a") as s:
            sh = mesh.cmd_shared(s, la)
        self.assertEqual(sh["name"], "Bob")
        self.assertEqual(sh["projects"], [])
        self.assertIn("files", sh["never"])
        self.assertTrue(any("messages" in x for x in sh["what_travels"]))

    def test_explanation_mentions_messages(self):
        text = json.dumps(mesh.EXPLAIN)
        self.assertIn("message", text)
        self.assertIn("500 bytes", text)
        self.assertTrue(any("messages" in x for x in mesh.CONSENT_LINES))
        self.assertNotIn(mesh.EXPLAIN_VERSION, mesh.EXPLAIN_PINGS_ONLY)


class CheckerFindings(Pair):
    """Independent checker, 2026-12-17: each case reproduced against the first build, fixed, kept here."""

    def box(self, who, lid, role):
        return Path(self.share) / "turtle-mesh" / self.link(who, lid)["tag"] / role

    def test_send_never_follows_planted_links(self):
        la, lb = self.linked()
        victim = self.w / "victim.txt"
        victim.write_text("keep")
        out = self.box("a", la, "a")
        for i in range(2, 40):
            (out / f".{i:010d}.tmp").symlink_to(victim)
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)     # pong written beside the planted links
        self.assertEqual(victim.read_text(), "keep")
        elsewhere = self.w / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "0000000001.msg").write_text("theirs")
        shutil.rmtree(out)
        out.symlink_to(elsewhere)
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("a") as s:
            mesh.cmd_sync(s)
        self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), ["0000000001.msg"])

    def test_unicode_digit_names_are_not_notes(self):
        la, lb = self.linked()
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        inbox = self.box("a", la, "b")
        real = (inbox / "0000000002.msg").read_bytes()
        for digits in ("\u0660", "\uff10", "\u06f0", "\u0966"):
            name = "".join(chr(ord(digits) + int(c)) for c in "0000000002") + ".msg"
            (inbox / name).write_bytes(real)
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)
            self.assertEqual(s.links[la]["counts"]["out"], 2)          # one hello, one pong

    def test_one_bad_link_never_stops_the_others(self):
        self.on("a", "Alice"); self.on("b", "Bob"); self.on("c", "Cy")
        codes = []
        with self.st("a") as s:
            codes = [mesh.cmd_invite(s, self.share, "")["code"] for _ in range(2)]
        with self.st("b") as s:
            lb = mesh.cmd_join(s, codes[0], self.share, "")["id"]
        with self.st("c") as s:
            lc = mesh.cmd_join(s, codes[1], self.share, "")["id"]
        with self.st("a") as s:
            mesh.cmd_sync(s)
            first = sorted(s.links, key=lambda k: list(s.links).index(k))
            la_b = [k for k in s.links if s.links[k].get("name") == "Bob"][0]
        out = Path(self.share) / "turtle-mesh" / self.link("a", la_b)["tag"] / "a"
        shutil.rmtree(out)
        out.write_text("not a folder")       # our outbox for Bob can't be written
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("c") as s:
            mesh.cmd_ping(s, lc)
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 2)
        r = subprocess.run([sys.executable, "-B", str(KIT / "core/mesh/mesh.py"), "ping", la_b],
                           env={**os.environ, "MESH_HOME": str(self.w / "a")}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_torn_ledger_line_keeps_working(self):
        la, lb = self.linked()
        with open(self.w / "a" / "ledger.jsonl", "a") as f:
            f.write('{"at": "2026-')
        with self.st("b") as s:
            mesh.cmd_ping(s, lb)
        with self.st("a") as s:
            self.assertEqual(mesh.cmd_sync(s)["accepted"], 1)
        rows, ok = self.ledger("a")
        self.assertFalse(ok)
        self.assertTrue(rows[-1].get("after_damaged_entry") or rows[-2].get("after_damaged_entry"))

    def test_sync_tool_files_do_not_pause(self):
        la, _ = self.linked()
        inbox = self.box("a", la, "b")
        for i in range(40):
            (inbox / f".{50 + i:010d}.msg.icloud").write_text("x")
            (inbox / f"{50 + i:010d} 2.msg").write_text("x")
        with self.st("a") as s:
            mesh.cmd_sync(s)
        self.assertEqual(self.link("a", la)["state"], "live")

    def test_changed_explanation_stops_reading_and_sending(self):
        la, lb = self.linked()
        with self.st("b") as s:
            s.consent["agreed"] = "old"
            s.save()
            self.assertRaises(mesh.Refused, mesh.cmd_ping, s, lb)
            self.assertEqual(mesh.cmd_sync(s), {"accepted": 0})
            mesh.cmd_block(s, lb)            # cutting always works

    def test_nothing_written_before_on(self):
        for cmd in (["sync"], ["status"], ["ledger"], ["card"], ["ping", "x"], ["block", "x"], ["leave", "--delete"]):
            subprocess.run([sys.executable, "-B", str(KIT / "core/mesh/mesh.py"), *cmd, "--json"],
                           env={**os.environ, "MESH_HOME": str(self.w / "z")}, capture_output=True)
        self.assertFalse((self.w / "z").exists())

    def test_paused_mesh_cannot_invite_and_leave_cleans_folders(self):
        la, lb = self.linked()
        with self.st("a") as s:
            s.consent["paused"] = True
            s.save()
            self.assertRaises(mesh.Refused, mesh.cmd_invite, s, self.share, "")
        for who in ("a", "b"):
            with self.st(who) as s:
                mesh.cmd_leave(s)
        self.assertEqual(list(Path(self.share).iterdir()), [])
        self.assertEqual(list((self.w / "a").iterdir()), [])

    def test_identity_pause_survives_block_and_jimmy_name_is_reserved(self):
        la, lb = self.linked()
        with self.st("a") as s:
            mesh.pause(s, la, "x", identity=True)
            mesh.cmd_block(s, la)
            self.assertRaises(mesh.Refused, mesh.cmd_resume, s, la)
            s.links[la]["name"] = "Jimmy"
            self.assertEqual(mesh.public_link(s.links[la])["subtitle"], "Not the Originator turtle")
            self.assertFalse(mesh.public_link(s.links[la])["is_jimmy"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
