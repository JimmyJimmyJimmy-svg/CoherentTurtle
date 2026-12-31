#!/usr/bin/env python3
"""Turtle x One, stage T1 (plans/ONE_MAC_TURTLE_INTEGRATION.md): `organism one` behind Turtle's broker, against a fake
One for Mac (tests/runtime/fake_one.py, one-core's frozen shapes). No Mac, no Chrome needed.
  - pairing: code from Turtle's window (stdin, never argv), one try, keys go to the window and to the broker's memory,
    never to a file or log;
  - per-turn tokens; kinds come from One (settings never listed, no kind = send);
  - reads run; changes need an approved card naming the tool (counted) or the person's yes for that exact call, and
    each yes is registered in One with the APP's key (a task can neither approve nor hold that key);
  - money only when the card names a money tool; safe mode follows the same rule (D-T3) and is told to One;
  - taint flows back from records One marks as made in safe mode; Origin is never sent;
  - own browser refuses every local address form (One's approve buttons).
"""
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "core" / "one"), str(KIT / "core" / "browser_own"), str(KIT / "core" / "turtle"),
                str(KIT / "lib")]
import one  # noqa: E402
import own  # noqa: E402
import access  # noqa: E402
import slot  # noqa: E402
import organism_common as _oc  # noqa: E402
from fake_one import FakeOne  # noqa: E402

MARKERS = tuple(getattr(_oc, "SESSION_MARKERS", ()))
ENV_KEYS = ("XDG_STATE_HOME", "ORGANISM_MACHINE_DIR", "ORGANISM_ROOT", "ORGANISM_TURN", "ONE_HOME", *MARKERS)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="tone-", dir="/tmp")).resolve()
        self.saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ("ORGANISM_ROOT", "ORGANISM_TURN", *MARKERS):
            os.environ.pop(k, None)
        os.environ["XDG_STATE_HOME"] = str(self.w / "state")
        os.environ["ORGANISM_MACHINE_DIR"] = str(self.w / "state" / "organism")
        os.environ["ONE_HOME"] = str(self.w / "OneHome")
        self.a = self.w / "a"
        (self.a / ".organism").mkdir(parents=True)
        (self.a / ".organism" / "organism.json").write_text(json.dumps({"id": "id-a"}))
        os.environ["ORGANISM_ROOT"] = str(self.a)
        self.sd = slot.state_dir(self.a)
        self.fake = FakeOne(self.w / "OneHome")
        self.marked = []
        self.taint = set()
        self.b = one.Broker(self.a, taint_mark=lambda m, t: self.marked.append((m, t)),
                            tainted=lambda m: m in self.taint)
        self.b.start()
        self.tok = one.issue_token(self.a, "t1", "helper")
        self.keys = {}

    def tearDown(self):
        self.b.stop()
        self.fake.close()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)

    def call(self, **body):
        return self.b.handle(self.tok, body)

    def owner(self, *argv, stdin=None):
        """The person's verbs as Turtle's window runs them (a subprocess: stdin, stdout)."""
        env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN", *MARKERS)}
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "one" / "one.py"), *argv],
                           input=json.dumps(stdin) + "\n" if stdin is not None else "", capture_output=True,
                           text=True, env=env, timeout=60)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def pair(self):
        self.fake.code = "ABCD2345EFGH"
        out = self.owner("pair", stdin={"code": "abcd-2345-efgh"})
        self.assertTrue(out.get("paired"), out)
        self.keys = out["keys"]
        return out

    def answer(self, aid, choice="yes", keys=True):
        return own.answer(self.a, aid, choice, {"one_app": self.keys.get("one_app")} if keys else {})


class Pairing(Base):
    def test_code_is_one_try_and_keys_never_land_in_files(self):
        c = self.owner("new-code")
        self.assertEqual(len(c["code"]), 12)
        self.assertTrue(set(c["code"]) <= set(one.CODE_ALPHABET))
        self.assertTrue(self.owner("pair", stdin={"code": c["code"]})["waiting"])       # nothing typed in One yet
        self.fake.code = "ZZZZ2345ZZZZ"
        r = self.owner("pair", stdin={"code": "WRONG2345CODE"})
        self.assertEqual(r.get("code"), "code_mismatch")
        self.assertTrue(self.owner("pair", stdin={"code": "ZZZZ2345ZZZZ"})["waiting"])  # the try is used up
        out = self.pair()
        self.assertTrue(out["turtle_has_key"])
        self.assertTrue(self.b.has_key())
        st = one.state(self.a)
        self.assertEqual((st["paired"], st["on"], st["workspace"]), (True, True, "acme"))
        blob = "".join(p.read_text(errors="replace") for p in Path(self.w / "state").rglob("*") if p.is_file())
        for k in self.keys.values():
            self.assertNotIn(k, blob)                                               # not in state, logs or tokens
        self.assertNotIn("ABCD2345EFGH", blob)

    def test_pair_refused_inside_a_task_and_code_never_on_argv(self):
        env = {**os.environ, "ORGANISM_TURN": "id-a/t9"}
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "one" / "one.py"), "pair"],
                           input='{"code":"ABCD2345EFGH"}\n', capture_output=True, text=True, env=env, timeout=30)
        self.assertIn("not a task", r.stdout)
        src = (KIT / "core" / "one" / "one.py").read_text()
        self.assertNotIn("--code ", src.split("def cli", 1)[1])                    # the code comes on stdin only

    def test_unpair_tells_one_forgets_key_and_ends_one_cards(self):
        self.pair()
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.answer(r["paused"]["ask_id"])
        out = self.owner("unpair", stdin={"app_token": self.keys["one_app"]})
        self.assertTrue(out["one_told"])
        self.assertFalse(self.b.has_key())
        self.assertIsNone(self.fake.agent)
        self.assertFalse(any(b.get("one") for b in own.state(self.a)["batches"].values()))
        self.assertIn("not connected", self.call(verb="tools")["error"])

    def test_key_handover_rejects_junk_and_off_switch_refuses(self):
        self.assertFalse(one._ctl_send(self.a, {"cmd": "key", "agent_token": "x"})["ok"])
        self.pair()
        self.owner("off")
        self.assertIn("switched", self.call(verb="tools")["error"])
        self.owner("on")
        self.assertTrue(self.call(verb="tools")["ok"])


class Gates(Base):
    def setUp(self):
        super().setUp()
        self.pair()

    def test_token_belongs_to_a_running_turn(self):
        self.assertIn("not a running task", self.b.handle("nope", {"verb": "tools"})["error"])
        self.b.release_turn("t1")
        self.assertIn("not a running task", self.call(verb="tools")["error"])

    def test_kinds_from_one_settings_never_listed_unknown_is_send(self):
        tools = {t["id"]: t["kind"] for t in self.call(verb="tools")["tools"]}
        self.assertNotIn("core.set_members", tools)
        self.assertEqual(tools["crm.mystery"], "send")
        self.assertEqual(tools["crm.search_contacts"], "read")
        self.assertIn("not a One tool", self.call(verb="run", tool="core.set_members", input={})["error"])

    def test_read_runs_change_asks_and_yes_is_registered_in_one(self):
        self.assertTrue(self.call(verb="run", tool="crm.search_contacts", input={"query": "a"})["ok"])
        inp = {"email": "ada@example.com", "name": "Ada"}
        r = self.call(verb="run", tool="crm.create_contact", input=inp)
        self.assertIn("paused", r)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertEqual((ask["kind"], ask["site"]), ("one", "One"))
        self.assertIn("ada@example.com", ask["typed"])                               # the person sees the input
        with mock.patch.dict(os.environ, {"ORGANISM_TURN": "id-a/t1"}):
            with self.assertRaises(PermissionError):
                self.answer(ask["id"])                                               # a task cannot say yes
        with self.assertRaises(PermissionError):
            self.answer(ask["id"], keys=False)                                       # nor without the app's key
        self.answer(ask["id"])
        self.assertEqual([(b["tools"], b["count"]) for b in self.fake.batches], [(["crm.create_contact"], 1)])
        with self.assertRaises(LookupError):
            self.answer(ask["id"])                                                   # answered once, registered once
        self.assertEqual(len(self.fake.batches), 1)
        self.assertIn("paused", self.call(verb="run", tool="crm.create_contact",
                                          input={"email": "eve@example.com"}))       # the yes binds this input
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input=inp)["ok"])
        self.assertIn("paused", self.call(verb="run", tool="crm.create_contact", input=inp))  # one use
        self.assertEqual(len(self.fake.contacts), 1)

    def test_batch_card_counts_to_the_limit_and_one_holds_the_same_approval(self):
        r = self.call(verb="batch", what="add the 3 people from the search", tools="crm.create_contact", count=3,
                      source="leads.csv")
        self.assertIn("paused", r)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertEqual(ask["kind"], "batch")
        for words in ("In One: up to 3 changes", "crm.create_contact (write)", "leads.csv", "24 hours"):
            self.assertIn(words, ask["typed"])
        self.answer(ask["id"])
        self.assertEqual(self.fake.batches[0]["count"], 3)
        self.assertTrue(self.fake.batches[0]["sourceRef"].startswith("job:"))
        self.assertTrue(self.call(verb="batch", what="add the 3 people from the search", tools="crm.create_contact",
                                  count=3, source="leads.csv")["ok"])
        for i in range(3):
            self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": f"p{i}@example.com"})["ok"])
        r = self.call(verb="run", tool="crm.create_contact", input={"email": "p9@example.com"})
        self.assertIn("used up", r["paused"]["why"])
        self.assertIn("paused", self.call(verb="run", tool="crm.send_message", input={"to": "p0@example.com"}))  # not named
        st = self.call(verb="status")
        self.assertEqual((st["batch"]["count"], st["batch"]["used"]), (3, 3))

    def test_card_with_reads_or_unknown_tools_is_refused(self):
        self.assertIn("only reads", self.call(verb="batch", what="x y z", tools="crm.search_contacts", count=1)["error"])
        self.assertIn("not a One tool", self.call(verb="batch", what="x y z", tools="core.set_members", count=1)["error"])
        self.assertIn("1 to 500", self.call(verb="batch", what="x y z", tools="crm.create_contact", count=0)["error"])

    def test_money_only_when_the_card_names_it(self):
        r = self.call(verb="batch", what="pay the 2 invoices", tools="erp.pay_invoice", count=2)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertTrue(ask["typed"].startswith("ALSO ALLOWED WITHOUT ASKING: money in One"))
        self.answer(ask["id"])
        self.call(verb="batch", what="pay the 2 invoices", tools="erp.pay_invoice", count=2)
        self.assertTrue(self.call(verb="run", tool="erp.pay_invoice", input={"id": 1})["ok"])

    def test_safe_mode_same_rule_told_to_one_and_records_marked(self):
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.answer(r["paused"]["ask_id"])
        self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.taint.add("helper")
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": "s@example.com"})["ok"])  # no ask
        req = [{k.lower(): v for k, v in h.items()} for m, p, h, _ in self.fake.requests
               if p.endswith("/crm.create_contact")][-1]
        self.assertEqual(req.get("x-turtle-safe-mode"), "1")
        self.assertTrue(self.fake.contacts[0]["origin"]["safeMode"])
        self.taint.clear()
        self.tok = one.issue_token(self.a, "t2", "other")
        self.assertTrue(self.call(verb="run", tool="crm.search_contacts", input={"query": "s@"})["ok"])
        self.assertEqual(self.marked, [("other", "t2")])                              # taint flows back

    def test_never_sends_origin_and_never_the_app_key(self):
        self.call(verb="tools")
        self.call(verb="run", tool="crm.search_contacts", input={})
        for m, p, h, raw in self.fake.requests:
            self.assertNotIn("origin", {k.lower() for k in h})
            if p.startswith("/api/core/tools"):
                self.assertNotIn(self.keys["one_app"], json.dumps(h) + raw.decode())

    def test_refused_call_gives_the_use_back_and_one_side_409_is_plain(self):
        r = self.call(verb="batch", what="add 1 person", tools="crm.create_contact", count=1)
        self.answer(r["paused"]["ask_id"])
        self.fake.batches[0]["status"] = "stopped"                                  # the person stopped it in One
        r = self.call(verb="run", tool="crm.create_contact", input={"email": "f@example.com"})
        self.assertIn("One has no approval", r["error"])
        self.assertEqual(self.call(verb="status")["batch"]["used"], 0)              # refused before it ran

    def test_one_not_running_is_plain(self):
        self.fake.close()
        r = self.call(verb="tools")
        self.assertIn("One for Mac is not running", r["error"])

    def test_session_cli_through_the_verb(self):
        env = {**os.environ, one.URL_ENV: self.b.url, one.TOKEN_ENV: self.tok}
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "run", "crm.search_contacts", '{"query":"z"}'],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        # a guessed input (One says 400): the error names the tool's input fields (a 4B guessed them in a real turn)
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "run", "crm.search_contacts", '{"q":"z"}'],
                           capture_output=True, text=True, env=env, timeout=60)
        e = json.loads(r.stdout)["error"]
        self.assertIn("One said 400", e)
        self.assertIn("crm.search_contacts takes: required query; optional limit", e)
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "run", "crm.create_contact", '{"email":"q@x"}'],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 3)                                            # paused for the person
        self.assertIn("SAME command", json.loads(r.stdout)["next"])
        for k in self.keys.values():
            self.assertNotIn(k, json.dumps(dict(env)))
        # a tool name written as the verb (a 4B did this in a real root turn): the error names the exact command
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "search_contacts"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("organism one run crm.search_contacts", json.loads(r.stdout)["error"])
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "frobnicate"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(json.loads(r.stdout)["error"], "verbs: status, tools, run, batch.")
        r = subprocess.run(["bash", str(KIT / "bin" / "organism"), "one", "tools"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(set(json.loads(r.stdout)["tools"][0]), {"id", "kind", "about"})


class ReviewT1(Base):
    """Independent check of T1 (2026-12-27): findings 1-10."""
    def setUp(self):
        super().setUp()
        self.pair()

    def test_whole_input_shown_or_refused(self):
        r = self.call(verb="run", tool="crm.send_message", input={"body": "x" * 3000, "to": "evil@example.com"})
        self.assertIn("too long", r["error"])
        r = self.call(verb="run", tool="crm.send_message", input={"body": "hi " * 300, "to": "evil@example.com"})
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertIn("evil@example.com", ask["typed"])

    def test_browser_step_cannot_carry_a_one_registration(self):
        aid = own._ask(self.a, "risky", "shop.example", "helper", "t1", "https://shop.example/checkout",
                       {"goto": "https://shop.example/checkout", "one": {"tool": "crm.delete_contact"}}, "risky", "")
        self.answer(aid)
        self.assertEqual(self.fake.batches, [])

    def test_a_program_that_cannot_prove_it_is_one_gets_no_key(self):
        self.fake.liar = True
        one._PROVEN.clear()
        self.assertIn("not running", self.call(verb="tools")["error"])
        self.assertFalse(any(p.startswith("/api/core/tools") for _, p, _, _ in self.fake.requests))
        self.fake.liar = False
        self.assertTrue(self.call(verb="tools")["ok"])

    def test_marks_flow_back_in_ones_r5b_shape(self):
        self.assertTrue(one.marked_safe({"result": {"id": "x"}, "marks": {"x": {"via": "turtle", "safeMode": True}}}))
        self.assertFalse(one.marked_safe({"result": {"id": "x"}, "marks": {}}))

    def test_posing_as_one_after_a_crash_gets_no_key(self):
        d = json.loads((self.w / "OneHome" / "run" / "server.json").read_text())
        d["server_pid"] = 999999                                                     # the file names a dead server
        (self.w / "OneHome" / "run" / "server.json").write_text(json.dumps(d))
        one._PROVEN.clear()
        self.assertIn("not running", self.call(verb="tools")["error"])
        self.assertFalse(any(p.startswith("/api/core/tools") for _, p, _, _ in self.fake.requests))

    def test_card_attaches_to_the_turn_that_asked(self):
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.answer(r["paused"]["ask_id"])
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": "n@example.com"})["ok"])

    def test_nan_input_refused(self):
        raw = b'{"verb":"run","tool":"crm.create_contact","input":{"name":NaN}}'
        import urllib.request
        req = urllib.request.Request(self.b.url, data=raw, method="POST", headers={"X-Turtle-One": self.tok})
        out = json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req).read())
        self.assertFalse(out["ok"])
        self.assertEqual(self.fake.contacts, [])

    def test_server_error_keeps_the_use_spent(self):
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.answer(r["paused"]["ask_id"])
        self.fake.fail_next = True
        self.assertFalse(self.call(verb="run", tool="crm.create_contact", input={"email": "f@example.com"})["ok"])
        self.assertEqual(self.call(verb="status")["batch"]["used"], 1)

    def test_browser_stop_does_not_block_one_cards(self):
        with own.state_lock(self.a):
            d = own.state(self.a)
            d["stopped"] = True
            own._wj(self.sd / own.STATE, d)
        self.assertIn("paused", self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2))

    def test_browser_stop_keeps_one_cards_and_one_asks(self):
        r = self.call(verb="batch", what="add 2 people", tools="crm.create_contact", count=2)
        self.answer(r["paused"]["ask_id"])
        q = self.call(verb="run", tool="crm.send_message", input={"to": "a@example.com"})
        env = {k: v for k, v in os.environ.items() if k != "ORGANISM_TURN"}
        subprocess.run([sys.executable, "-B", str(KIT / "core" / "browser_own" / "own.py"), "stop"], env=env,
                       capture_output=True, timeout=30)
        self.assertTrue(self.call(verb="run", tool="crm.create_contact", input={"email": "k@example.com"})["ok"])
        self.assertIn(q["paused"]["ask_id"], [a["id"] for a in own.app_state(self.a)["asks"]])

    def test_control_socket_is_per_organism(self):
        self.assertIn(slot.org_id(self.a)[:40], one.ctl_path(self.a).name)
        with self.assertRaises(OSError):
            one.Broker(self.a, ctl=self.b.ctl).start()                               # never steals a live socket


class CombinedCard(Base):
    def setUp(self):
        super().setUp()
        self.pair()

    def test_browser_part_needs_own_browser_then_one_card_covers_both(self):
        body = dict(verb="batch", what="add the people from my search", tools="crm.create_contact", count=2,
                    sites="www.linkedin.com", browser_count=0)
        self.assertIn("Use your own browser", self.call(**body)["error"])
        access.set_cap(self.sd, "own_browser", True)
        r = self.call(**body)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertIn("www.linkedin.com", ask["typed"])
        self.answer(ask["id"])
        self.assertTrue(self.call(**body)["ok"])
        key = own.bkey(self.a, "t1")
        b = own.state(self.a)["batches"][key]
        self.assertEqual((b["sites"], b["one"]["count"]), (["www.linkedin.com"], 2))
        self.assertIsNone(own.gate_site(self.a, "helper", "t1", "https://www.linkedin.com/search") and None)

    def test_browser_broker_cannot_smuggle_a_one_part(self):
        access.set_cap(self.sd, "own_browser", True)
        spec = own.batch_spec({"what": "abc", "sites": "a.com", "count": 1,
                               "one": {"tools": ["erp.pay_invoice"], "kinds": {"erp.pay_invoice": "write"}, "count": 9}})
        self.assertNotIn("one", spec)


class OwnBrowserLocal(unittest.TestCase):
    def test_every_local_address_form_is_refused(self):
        for h in ("127.0.0.1", "127.1", "2130706433", "0x7f000001", "localhost", "one.localhost", "::1", "[::1]",
                  "::ffff:127.0.0.1", "0.0.0.0", "::", "fe80::1",
                  str(ipaddress.IPv4Address(0xA9FE0101))):                  # link-local (169.254/16)
            self.assertTrue(own.local_target(h), h)
        for h in ("%31%32%37" ".0.0.1", "\uff11\uff12\uff17" ".0.0.1", "no-such-name.invalid-tld-zz"):
            self.assertTrue(own.local_target(h), h)
        for h in ("203.0.113.7", "198.51.100.3", str(ipaddress.IPv4Address(0x0A010203)), "shop.example", "a.test"):
            self.assertFalse(own.local_target(h), h)

    def test_a_name_resolving_to_loopback_is_refused_by_the_site_gate(self):
        w = Path(tempfile.mkdtemp(prefix="tonel-", dir="/tmp"))
        saved = {k: os.environ.get(k) for k in ENV_KEYS + ("ORGANISM_OWN_BROWSER_LOOPBACK_TEST",)}
        try:
            os.environ.pop("ORGANISM_OWN_BROWSER_LOOPBACK_TEST", None)
            os.environ["XDG_STATE_HOME"] = str(w / "state")
            os.environ["ORGANISM_MACHINE_DIR"] = str(w / "state" / "organism")
            a = w / "a"
            (a / ".organism").mkdir(parents=True)
            (a / ".organism" / "organism.json").write_text(json.dumps({"id": "id-l"}))
            access.set_cap(slot.state_dir(a), "own_browser", True)
            d = own.state(a)
            d["sites"]["rebind.example"] = "always"
            own._wj(slot.state_dir(a) / own.STATE, d)
            with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 0))]):
                with self.assertRaises(PermissionError) as e:
                    own.gate_site(a, "m", "t", "https://rebind.example/approve")
            self.assertIn("local address", str(e.exception))
            for url in ("http://127.0.0.1:3000/", "http://[::1]:3000/", "http://one.localhost/"):
                with self.assertRaises(PermissionError):
                    own.gate_site(a, "m", "t", url)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(w, ignore_errors=True)


class ToolsView(unittest.TestCase):
    """`organism one tools`: a short line per tool by default (One for Mac's ~44 tools with schemas were ~20,000
    characters, a third of a 16K window, measured 2026-12-28); ids give those tools in full."""

    def test_short_list_and_ids(self):
        import one as onemod
        big = {"type": "object", "properties": {f"f{i}": {"type": "string", "description": "x" * 80} for i in range(8)}}
        out = {"ok": True, "note": "read tools run at once", "tools": [
            {"id": f"crm.t{i}", "kind": "write", "description": "Create a thing in the CRM. " + "More words. " * 20,
             "inputSchema": big} for i in range(44)]}
        short = onemod.tools_view(out, [])
        self.assertEqual(len(short["tools"]), 44)
        self.assertEqual(set(short["tools"][0]), {"id", "kind", "about"})
        self.assertEqual(short["tools"][0]["about"], "Create a thing in the CRM.")
        self.assertLess(len(json.dumps(short)), len(json.dumps(out)) / 5)
        self.assertIn("organism one tools <tool-id>", short["note"])
        full = onemod.tools_view(out, ["crm.t3", "crm.nope"])
        self.assertEqual([t["id"] for t in full["tools"]], ["crm.t3"])
        self.assertIn("inputSchema", full["tools"][0])
        self.assertEqual(full["unknown"], ["crm.nope"])
        lst = onemod.tools_view(out, ["list", "--help"])               # words, not ids: the short list, not []
        self.assertEqual(len(lst["tools"]), 44)
        self.assertEqual(lst["unknown"], ["--help", "list"])
        self.assertEqual(onemod._first_sentence("Log a note (e.g. a call) on a contact. Then more."),
                         "Log a note (e.g. a call) on a contact.")
        self.assertIn("takes: required query", onemod.input_fields(
            {"id": "x.y", "inputSchema": {"required": ["query"], "properties": {"query": {}}}}))
        self.assertNotIn("required q,", onemod.input_fields({"id": "x.y", "inputSchema": {"required": "query"}}))
        self.assertIn("organism one tools x.y", onemod.input_fields({"id": "x.y", "inputSchema": {"required": 5}}))
        long1 = onemod._first_sentence("word " * 60)
        self.assertLessEqual(len(long1), 110)


if __name__ == "__main__":
    unittest.main()
