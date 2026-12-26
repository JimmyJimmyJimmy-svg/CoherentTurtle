#!/usr/bin/env python3
"""Router (0.1.8 E3) tests: R1 exact file list + proxy byte check, R2 caps, R3 reply confinement, R4 revoke/kill and
fail-closed auth, R5 one stored ask / one yes / one send, standing lists. Network: loopback proxies only. No Keychain
(test-mode store). Includes a regression test for each finding of the independent check (reports/CHECK_018_ROUTER)."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "router"))
import router  # noqa: E402

KEY = "-".join(["test", "only", "router", "fixture"])    # not key-shaped on purpose (secrets gate)


class Proxy:
    """Records every request (method, path, headers, body) and answers with a canned reply."""

    def __init__(self, reply=None, code=200, delay=0.0, redirect=None):
        self.seen = []
        self.get_reply = {"data": [{"id": "gpt-x"}]}      # a model list (GET)
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def handle_any(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.seen.append({"method": self.command, "path": self.path,
                                   "auth": self.headers.get("Authorization"), "body": self.rfile.read(n)})
                if outer.delay:
                    time.sleep(outer.delay)
                if outer.redirect:
                    self.send_response(302)
                    self.send_header("Location", outer.redirect)
                    self.end_headers()
                    return
                if outer.code != 200:
                    self.send_response(outer.code)
                    self.end_headers()
                    return
                out = json.dumps(outer.get_reply if self.command == "GET" else outer.reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_POST = do_GET = handle_any

            def log_message(self, *a):
                pass

        self.reply = reply or {"choices": [{"message": {"content": "=== FILE: src/a.py ===\nprint('new')\n"}}],
                               "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}
        self.code, self.delay, self.redirect = code, delay, redirect
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        t = Path(self.td.name)
        self.env = {"ROUTER_HOME": str(t / "rh"), "ROUTER_FAKE_KEYCHAIN": "1"}
        self.old = {k: os.environ.get(k) for k in (*self.env, "ROUTER_TEST_BASE_URL", "ORGANISM_ROOT", "PATH")}
        os.environ.update(self.env)
        os.environ.pop("ORGANISM_ROOT", None)
        self.proj = t / "proj"
        (self.proj / "src").mkdir(parents=True)
        (self.proj / "src" / "a.py").write_text("print('MARK_A')\n")
        (self.proj / "src" / "b.py").write_text("print('MARK_B')\n")
        (self.proj / ".env").write_text("TOKEN=MARK_ENV_SECRET\n")
        (self.proj / "server.pem").write_text("MARK_PEM\n")
        (self.proj / "src" / "conf.py").write_text("API_KEY = 'MARK_CONF_abcdefgh123'\n")
        (self.proj / "src" / "aws.py").write_text("k = '" + "AKIA" + "ABCDEFGHIJKLMNOP" + "'  # MARK_AWS\n")
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        (self.proj / ".gitignore").write_text("build/\n")
        (self.proj / "build").mkdir()
        (self.proj / "build" / "out.txt").write_text("MARK_BUILD\n")
        router.set_caps(1.0, 5.0)
        # the providers' model lists (no network): routed by the auth header each provider uses
        self.gets, self.get_code, self.real_get = [], None, router._get
        self.pages = {
            "openrouter": [{"data": [{"id": "m1", "pricing": {"prompt": "0.000003", "completion": "0.000015"}}]}],
            "openai": [{"object": "list", "data": [{"id": "gpt-5.4", "object": "model", "owned_by": "openai"},
                                                   {"id": "gpt-5.4-2026-03-05", "object": "model"}]}],
            "anthropic": [{"data": [{"type": "model", "id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"}],
                           "has_more": True, "last_id": "claude-opus-4-6"},
                          {"data": [{"type": "model", "id": "claude-haiku-5-5-20261101"},
                                    {"type": "model", "id": "claude-sonnet-4-0"}], "has_more": False}],
            "google": [{"models": [{"name": "models/gemini-3.1-pro-preview", "displayName": "Gemini 3.1 Pro"}],
                        "nextPageToken": "p2"},
                       {"models": [{"name": "models/gemini-3.8-flash"}, {"name": "models/gemini-9-unlisted"}]}]}
        router._get = self.fake_get
        router.connect("openrouter", KEY)
        self.proxy = Proxy()
        os.environ["ROUTER_TEST_BASE_URL"] = self.proxy.url

    def fake_get(self, url, headers):
        self.gets.append({"url": url, "headers": dict(headers)})
        if self.get_code:
            if isinstance(self.get_code, Exception):
                raise self.get_code
            raise urllib.error.HTTPError(url, self.get_code, "refused", None, None)
        if url.endswith("/key"):
            return {"data": {"label": "x"}}
        if "x-api-key" in headers:
            return self.pages["anthropic"][1 if "after_id=" in url else 0]
        if "x-goog-api-key" in headers:
            return self.pages["google"][1 if "pageToken=" in url else 0]
        if "Authorization" in headers:
            return self.pages["openai"][0]
        return self.pages["openrouter"][0]

    def tearDown(self):
        router._get = self.real_get
        self.proxy.close()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.td.cleanup()

    def ask(self, job="j1", wanted=("src", ".env", "server.pem", "build"), brief="Make a.py print new.",
            owns=("src/a.py",), **kw):
        return router.ask(job, "openrouter", "m1", self.proj, list(wanted), brief, list(owns), **kw)

    def yes(self, a, **kw):
        return router.agree(a["job"], a["ask_sha"], **kw)

    def agreed(self, job="j1", **kw):
        a = self.ask(job, **kw)
        self.yes(a)
        return a


class R1Files(Base):
    def test_rules_leave_out_secrets_keys_env_ignored(self):
        lst = router.build_list(self.proj, ["src", ".env", "server.pem", "build", "../", "nope.txt"])
        self.assertEqual([f["path"] for f in lst["files"]], ["src/a.py", "src/b.py"])
        why = {o["path"]: o["why"] for o in lst["left_out"]}
        self.assertIn("never sent", why[".env"])
        self.assertIn("never sent", why["server.pem"])
        self.assertIn("key or password", why["src/conf.py"])
        self.assertIn("key or password", why["src/aws.py"])
        self.assertIn("ignored by git", why["build/out.txt"])
        self.assertIn("outside", why["../"])
        self.assertIn("not found", why["nope.txt"])

    def test_names_without_case_and_more_secret_kinds(self):
        d = self.proj / "more"
        d.mkdir()
        (d / ".ENV").write_text("x\n")
        (d / ".envrc").write_text("x\n")
        (d / "k.asc").write_text("x\n")
        (d / "k.ppk").write_text("x\n")
        (d / "SERVER.PEM").write_text("x\n")
        (d / "pgp.txt").write_text("-----BEGIN PGP PRIVATE KEY BLOCK-----\nabc\n")
        (d / "env.sh").write_text("export DB_PASSWORD=hunter2hunter2\n")
        (d / "ok.md").write_text("Set PASSWORD in your settings.\n")
        lst = router.build_list(self.proj, ["more"])
        self.assertEqual([f["path"] for f in lst["files"]], ["more/ok.md"])

    def test_git_that_cannot_answer_refuses_inside_a_repo(self):
        os.environ["PATH"] = "/nonexistent"
        with self.assertRaises(router.Refused):
            router.build_list(self.proj, ["build"])
        stub = Path(self.td.name) / "bin"
        stub.mkdir()
        (stub / "git").write_text("#!/bin/sh\necho 'xcrun: error: no developer tools' >&2\nexit 1\n")
        (stub / "git").chmod(0o755)
        os.environ["PATH"] = str(stub)
        with self.assertRaises(router.Refused):
            router.build_list(self.proj, ["build"])
        plain = Path(self.td.name) / "plain"
        plain.mkdir()
        (plain / "x.txt").write_text("hi\n")
        self.assertEqual([f["path"] for f in router.build_list(plain, ["x.txt"])["files"]], ["x.txt"])

    def test_owner_may_add_an_ignored_file_by_name_never_a_secret(self):
        lst = router.build_list(self.proj, ["build", ".env"], add_ignored=["build/out.txt", ".env"])
        self.assertEqual([f["path"] for f in lst["files"]], ["build/out.txt"])

    def test_the_organisms_own_secrets_are_never_sent(self):
        org = Path(self.td.name) / "org"
        (org / ".organism").mkdir(parents=True)
        (org / ".organism" / "organism.json").write_text("{}")
        (org / ".env").write_text("SOME_TOKEN=plainvalue-without-a-known-shape\n")
        (self.proj / "src" / "notes.txt").write_text("remember plainvalue-without-a-known-shape\n")
        os.environ["ORGANISM_ROOT"] = str(org)
        lst = router.build_list(self.proj, ["src/notes.txt"])
        self.assertEqual(lst["files"], [])
        self.assertIn("own secrets", lst["left_out"][0]["why"])
        with self.assertRaises(router.Refused):
            self.ask(brief="use plainvalue-without-a-known-shape")

    def test_links_pipes_and_non_utf8_are_left_out(self):
        (self.proj / "src" / "link.py").symlink_to(self.proj / ".env")
        fifo = hasattr(os, "mkfifo")    # Windows: a FIFO cannot exist in a folder (named pipes live only under \\.\pipe\): this attack cannot happen there
        if fifo:
            os.mkfifo(self.proj / "src" / "pipe")
        (self.proj / "src" / "latin.txt").write_bytes("caf\xe9\n".encode("latin-1"))
        (self.proj / "lnkdir").symlink_to(self.proj / "src", target_is_directory=True)
        lst = router.build_list(self.proj, ["src", "lnkdir/a.py"])
        self.assertEqual([f["path"] for f in lst["files"]], ["src/a.py", "src/b.py"])
        why = {o["path"]: o["why"] for o in lst["left_out"]}
        self.assertIn("link", why["src/link.py"])
        if fifo:
            self.assertIn("regular", why["src/pipe"])
        self.assertIn("UTF-8", why["src/latin.txt"])
        self.assertIn("link", why["lnkdir/a.py"])

    def test_proxy_receives_exactly_the_listed_bytes(self):
        self.agreed()
        out = router.send("j1")
        self.assertEqual(len(self.proxy.seen), 1)
        req = self.proxy.seen[0]
        self.assertEqual(req["auth"], f"Bearer {KEY}")
        body = req["body"]
        for mark in (b"MARK_ENV", b"MARK_PEM", b"MARK_CONF", b"MARK_AWS", b"MARK_BUILD"):
            self.assertNotIn(mark, body)
        msg = json.loads(body)["messages"][1]["content"]
        files = "".join(f"=== FILE: {p} ===\n{(self.proj / p).read_text()}\n" for p in ("src/a.py", "src/b.py"))
        self.assertEqual(msg, "Make a.py print new.\n\nFiles:\n" + files)
        self.assertEqual(out["files"], {"src/a.py": "print('new')\n"})
        rec = (Path(self.env["ROUTER_HOME"]) / "record.jsonl").read_text()
        self.assertNotIn(KEY, rec)
        self.assertNotIn("MARK_A", rec)

    def test_the_callers_copy_cannot_widen_the_send(self):
        a = self.agreed()
        a["files"].append({"path": "build/out.txt", "sha256": "x"})
        a["brief"], a["owns"] = "EXFIL", ["*"]
        router.send(a["job"])               # sends the stored ask; the caller's dict is not an input
        body = self.proxy.seen[0]["body"]
        self.assertNotIn(b"MARK_BUILD", body)
        self.assertNotIn(b"EXFIL", body)

    def test_a_file_that_becomes_a_link_after_the_yes_is_not_sent(self):
        self.agreed()
        (self.proj / "src" / "b.py").unlink()
        (self.proj / "src" / "b.py").symlink_to(self.proj / ".env")
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertEqual(self.proxy.seen, [])


class R5Consent(Base):
    def test_no_yes_no_request(self):
        self.ask()
        with self.assertRaises(router.Refused):
            router.send("j1")
        with self.assertRaises(router.Refused):
            router.send("never-asked")
        self.assertEqual(self.proxy.seen, [])

    def test_changed_file_or_new_ask_needs_a_new_yes(self):
        self.agreed()
        (self.proj / "src" / "b.py").write_text("print('changed')\n")
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.ask()                           # a new ask replaces the old one and has no yes
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertEqual(self.proxy.seen, [])

    def test_one_yes_one_send(self):
        self.agreed()
        router.send("j1")
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertEqual(len(self.proxy.seen), 1)

    def test_standing_list_binds_files_model_and_owned_files(self):
        self.yes(self.ask(), remember_project=True)
        self.assertEqual(self.ask(job="j2")["agreed"], "standing")
        router.send("j2")
        self.assertEqual(len(self.proxy.seen), 1)
        self.assertIsNone(self.ask(job="j3", owns=("src/*",))["agreed"])
        with self.assertRaises(router.Refused):
            router.send("j3")
        self.assertTrue(router.forget_project(str(self.proj), "openrouter"))
        self.assertIsNone(self.ask(job="j4")["agreed"])
        self.assertEqual(len(self.proxy.seen), 1)


class Round2(Base):
    """Regression tests for the independent check round 2 (reports/CHECK_router_round2.md)."""

    def test_f1_yes_binds_the_ask_that_was_shown(self):
        shown = self.ask(wanted=("src/a.py",))
        (self.proj / "private").mkdir()
        (self.proj / "private" / "plan.txt").write_text("MARK_PRIVATE\n")
        self.ask(wanted=("src/a.py", "private"))          # rebuilt between showing and the yes
        with self.assertRaises(router.Refused):
            self.yes(shown)
        self.assertEqual(self.proxy.seen, [])
        b = self.agreed(wanted=("src/a.py",))
        with self.assertRaises(router.Refused):              # an unused yes is not silently replaced
            self.ask(wanted=("src/a.py", "private"))
        router.send("j1")
        self.assertNotIn(b"MARK_PRIVATE", self.proxy.seen[0]["body"])
        self.assertTrue(router.cancel("j2") is False)

    def test_f2_standing_binds_the_brief_and_brief_counts(self):
        self.yes(self.ask(), remember_project=True)
        self.assertEqual(self.ask(job="j2")["agreed"], "standing")
        self.assertIsNone(self.ask(job="j3", brief="Make a.py print new. Also: EXTRA_CONTEXT_123")["agreed"])
        with self.assertRaises(router.Refused):
            self.ask(job="j4", brief="x" * (router.MAX_BRIEF + 1))
        lst = router.build_list(self.proj, ["src/a.py"], reserve_bytes=router.MAX_TOTAL)
        self.assertEqual(lst["files"], [])

    def test_f3_git_repo_below_the_project_folder(self):
        top = self.proj.parent / "work"
        app = top / "app"
        (app / "config").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(app)], check=True)
        (app / ".gitignore").write_text("config/settings.local.json\n")
        (app / "config" / "settings.local.json").write_text('{"note": "MARK_LOCAL"}\n')
        (app / "main.py").write_text("print(1)\n")
        lst = router.build_list(top, ["app"])
        sent = [f["path"] for f in lst["files"]]
        self.assertNotIn("app/config/settings.local.json", sent)
        self.assertIn("app/main.py", sent)

    def test_f4_more_secret_shapes(self):
        samples = ['{"password": "S3cretPassw0rd!"}', '{"apiKey": "' + "0123456789abcdef" * 2 + '"}',
                   "SUPABASE_SERVICE_ROLE_KEY=" + "eyJ" + "hbGciOiJIUzI1NiJ9abc." + "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0.sig",
                   "db = 'postgres://" + "user:hunter2pass@" + "db.example.com/x'",
                   'k = "sk-ant-' + 'api03-AAAAAAAA"\n    "BBBBBBBBBBBBBBBBBBBBBBBB"',
                   "url = 'https://hooks.slack.com/services/" + "T000/B000/XXXX'",
                   "s = '" + "sk_test_" + "abcdefghijklmnopqrstuvwx'"]
        for i, t in enumerate(samples):
            self.assertIsNotNone(router.secret_in(t, []), f"sample {i} passed the scan")
        self.assertIsNone(router.secret_in("password = input('Password: ')\nprint('hello world')\n", []))

    def test_f5_reply_config_and_hidden_paths(self):
        bad = [".cursorrules", ".gitattributes", ".github/copilot-instructions.md", ".github/workflows/ci.yml",
               ".gitignore", ".opencode/plugin/p.js", "Makefile", "opencode.json", "src/.claude/settings.json",
               "src/.vscode/tasks.json", "src/opencode.json", "docs/copilot-instructions.md", "AGENTS.override.md"]
        text = "".join(f"=== FILE: {b} ===\nx\n" for b in bad + ["src/a.py", "src/x/deep.py"])
        got, dropped = router.parse_reply(text, ["*", "src/*"])
        self.assertEqual(sorted(got), ["src/a.py"])
        got, _ = router.parse_reply(text, ["src/**"])
        self.assertEqual(sorted(got), ["src/a.py", "src/x/deep.py"])
        got, _ = router.parse_reply("=== FILE: .gitignore ===\nx\n", [".gitignore"])
        self.assertEqual(list(got), [".gitignore"])      # owned by exact path

    def test_f6_hard_link_left_out(self):
        out = self.proj.parent / "outside_private.txt"
        out.write_text("MARK_OUTSIDE\n")
        os.link(out, self.proj / "src" / "notes.txt")
        lst = router.build_list(self.proj, ["src"])
        self.assertNotIn("src/notes.txt", [f["path"] for f in lst["files"]])
        self.assertIn("hard link", {o["path"]: o["why"] for o in lst["left_out"]}["src/notes.txt"])

    def test_f7_reservation_ids_unique(self):
        ids = []
        ts = [threading.Thread(target=lambda: ids.append(router.reserve("jx", 0.01))) for _ in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(set(ids)), 20)
        self.assertAlmostEqual(router.spent()["week_usd"], 0.2)

    def test_f8_bad_rows_mark_the_record_damaged(self):
        led = Path(self.env["ROUTER_HOME"]) / "spend.jsonl"
        good = {"id": "a", "job": "j", "state": "reserved", "t": 1}
        good["usd"] = 1
        for change in ({"t": float("nan")}, {"t": None}, {"t": "soon"}, {"state": "weird"}):
            row = {k: v for k, v in {**good, **change}.items() if v is not None}
            led.write_text(json.dumps(row) + "\n")
            self.assertTrue(router.spent()["damaged"], row)

    def test_f9_casefold_protected_names(self):
        got, _ = router.parse_reply("=== FILE: AGENT\u017f.md ===\nx\n=== FILE: HANDOFF.MD ===\nx\n", ["*"])
        self.assertEqual(got, {})


class Round3(Base):
    """Regression tests for the independent check round 3 (reports/CHECK_router_round3.md)."""

    def test_n1_yes_binds_owned_files(self):
        shown = self.ask(wanted=("src/a.py",), owns=("src/a.py",))
        self.ask(wanted=("src/a.py",), owns=("src/a.py", ".github/workflows/ci.yml"))
        with self.assertRaises(router.Refused):
            self.yes(shown)
        self.assertEqual(self.proxy.seen, [])

    def test_n2_git_config_never_runs_code(self):
        sub = self.proj / "src" / "sub"
        sub.mkdir()
        subprocess.run(["git", "init", "-q", str(sub)], check=True)
        flag = self.proj.parent / "hook_ran"
        hook = self.proj.parent / "hook.sh"
        hook.write_text(f"#!/bin/sh\ntouch {flag}\n")
        hook.chmod(0o755)
        subprocess.run(["git", "-C", str(sub), "config", "core.fsmonitor", str(hook)], check=True)
        (sub / "f.py").write_text("print(1)\n")
        router.build_list(self.proj, ["src"])
        self.assertFalse(flag.exists())

    def test_n3_outer_repo_ignore_holds_for_nested_clone(self):
        (self.proj / ".gitignore").write_text("build/\nvendor/\n")
        x = self.proj / "vendor" / "x"
        x.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(x)], check=True)
        (x / "notes.txt").write_text("MARK_VENDOR\n")
        lst = router.build_list(self.proj, ["vendor"])
        self.assertEqual(lst["files"], [])

    def test_n4_ordinary_code_is_not_a_secret(self):
        for line in ["max_tokens = self.max_tokens", "token = self.tokens[self.pos]",
                     "foreign_key=models.ForeignKey(User)", "cache_key = make_key(user_id)",
                     'password = request.form["password"]', "SECRET_KEY = os.environ['SECRET_KEY']",
                     "api_key = os.getenv('OPENAI_API_KEY')", "secret = secrets.token_bytes(32)",
                     'UNSLOTH_KEY_ENV = "UNSLOTH_PREBUILT_KEY"', "MAX_TOKENS = 16384",
                     'api_key = "${OPENAI_API_KEY}"', '"apiKey": "{env:OPENAI_API_KEY}",', "url = 'socks5h://<username>:<password>@host'", "    ERRORTOKEN = token.ERRORTOKEN", "TOKEN_PATTERN = re.compile(r'[a-z]+')"]:
            self.assertIsNone(router.secret_in(line + "\n", []), line)
        for line in ["OPENAI_API_KEY=" + "abcdefghijklmnop123", "export DB_PASSWORD=" + '"hunter2hunter2xx"',
                     'password = "S3cretPassw0rd!"']:
            self.assertIsNotNone(router.secret_in(line + "\n", []), line)

    def test_n5_git_files_never_sent(self):
        (self.proj / "src" / ".git").write_text("gitdir: /somewhere/private/.git/worktrees/x\n")
        lst = router.build_list(self.proj, ["src/.git"])
        self.assertEqual(lst["files"], [])


class Round4(Base):
    """Regression tests for the independent check round 4 (reports/CHECK_router_round4.md)."""

    def test_r4_partial_clone_fetch_never_runs(self):
        r = subprocess.run(["git", "-C", str(self.proj), "check-ignore", "-h"], capture_output=True, text=True)
        self.assertIn("--no-index", r.stdout + r.stderr)
        self.assertIn("--no-index", router.GIT_SAFE + ["check-ignore", "--no-index"])
        os.environ["GIT_INDEX_FILE"] = str(self.proj.parent / "other.index")
        os.environ["GIT_CONFIG_PARAMETERS"] = "'core.fsmonitor'='/bin/false'"
        try:
            env = router._git_env()
            self.assertFalse([k for k in env if k.startswith("GIT_") and k not in
                              ("GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT", "GIT_NO_LAZY_FETCH")])
            lst = router.build_list(self.proj, ["build", "src/a.py"])
            self.assertEqual([f["path"] for f in lst["files"]], ["src/a.py"])
        finally:
            os.environ.pop("GIT_INDEX_FILE", None)
            os.environ.pop("GIT_CONFIG_PARAMETERS", None)

    def test_r4_config_files_wider_rule(self):
        cfg = {"app.yml": "api_key: " + "9f8e7d6c5b4a3928" + "1706f5e4d3c2b1a0\n",
               "db.ini": "[db]\npassword = SuperSecretPassphrase\n",
               "compose.yaml": "env:\n  - POSTGRES_PASSWORD=s3cretPassw0rd\n",
               "app.properties": "spring.datasource.password=s3cretPassw0rd\n",
               ".env.local": "db_password=Tr0ub4dor&3xyz\n"}
        for name, text in cfg.items():
            self.assertIsNotNone(router.secret_in(text, [], config=router.is_config(name)), name)
        self.assertIsNotNone(router.secret_in("x = 'DefaultEndpointsProtocol=https;Account" + "Key=" + "abcdefgh1234=='\n", []))
        for name, text in {"ok.yml": "max_tokens: 100000\nauthor: someone\npassword: ${DB_PASSWORD}\n",
                           "ok.json": '{"token": "<pad>", "api_key": "{env:OPENROUTER_API_KEY}"}',
                           "run": "TOKEN=$(get-token)\n"}.items():
            self.assertIsNone(router.secret_in(text, [], config=router.is_config(name)), name)


class Round5(Base):
    """Regression tests for the independent check round 5 (reports/CHECK_router_round5.md)."""

    def test_r5_scan_is_linear(self):
        for text in ("a-" * 131072, "a." * 131072, "a_" * 131072):
            t0 = time.monotonic()
            router.secret_in(text, [], config=True)
            self.assertLess(time.monotonic() - t0, 3.0)

    def test_r5_colon_names_are_paths(self):
        (self.proj / ".gitignore").write_text("build/\n*.secret\n")
        (self.proj / ":!x.py").write_text("print(1)\n")
        (self.proj / ":!a.secret").write_text("MARK\n")
        lst = router.build_list(self.proj, [":!x.py", ":!a.secret", "src/a.py"])
        self.assertEqual([f["path"] for f in lst["files"]], [":!x.py", "src/a.py"])

    def test_r5_config_rule_both_ways(self):
        for name, text in {"settings.xml": "<server><password>Zx9qWm2Lp4Kq</password></server>",
                           "Info.plist": "<key>APIKey</key>\n<string>Zx9qWm2Lp4KqAbc</string>"}.items():
            self.assertIsNotNone(router.secret_in(text, [], config=router.is_config(name)), name)
        for name, text in {"compose.yml": "POSTGRES_PASSWORD_FILE: /run/secrets/db_password\n",
                           "main.tf": "password = var.db_password\nother_password = random_password.db.result\n",
                           "values.yaml": "existingSecret: my-release-redis\npassword: !vault |\n",
                           "ci.yml": "token-format: access_token\ntoken_type: bearer_jwt\nsecret_name: prod/db/x\n",
                           "p.yml": "token_path: secrets/token\npassword_policy: strong_mode\n"}.items():
            self.assertIsNone(router.secret_in(text, [], config=router.is_config(name)), name)


class R2Caps(Base):
    def test_no_cap_no_send(self):
        (Path(self.env["ROUTER_HOME"]) / "caps.json").unlink()
        self.agreed()
        with self.assertRaises(router.Refused) as e:
            router.send("j1")
        self.assertIn("cap", str(e.exception))
        self.assertEqual(self.proxy.seen, [])

    def test_over_cap_refused_before_any_request(self):
        router.set_caps(0.05, 5.0)     # worst case of one send here is ~0.25 USD (16K output tokens at 15/M)
        self.agreed()
        with self.assertRaises(router.Refused) as e:
            router.send("j1")
        self.assertIn("cap for this job", str(e.exception))
        self.assertEqual(self.proxy.seen, [])

    def test_weekly_cap_counts_settled_sends(self):
        router.set_caps(1.0, 0.3)
        self.proxy.reply["usage"] = {"prompt_tokens": 1000, "completion_tokens": 10000}   # 0.153 USD settled
        self.agreed()
        self.assertAlmostEqual(router.send("j1")["usd"], 0.153, places=4)
        self.agreed("j2")
        with self.assertRaises(router.Refused) as e:
            router.send("j2")
        self.assertIn("weekly", str(e.exception))
        self.assertEqual(len(self.proxy.seen), 1)

    def test_odd_usage_is_charged_at_most_never_credited(self):
        self.proxy.reply["usage"] = {"prompt_tokens": 10, "completion_tokens": -1e8}
        self.agreed()
        r = router.send("j1")
        self.assertGreater(r["usd"], 0)
        self.assertGreaterEqual(router.spent()["week_usd"], 0.2)

    def test_damaged_spend_record_refuses_sends(self):
        with open(Path(self.env["ROUTER_HOME"]) / "spend.jsonl", "a") as f:
            f.write('{"id": "x", "job"\n')
        self.agreed()
        with self.assertRaises(router.Refused) as e:
            router.send("j1")
        self.assertIn("spend record", str(e.exception))
        self.assertEqual(self.proxy.seen, [])

    def test_bad_reply_releases_the_reservation(self):
        self.proxy.reply = ["not", "an", "object"]
        self.agreed()
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertEqual(router.spent("j1")["job_usd"], 0.0)

    def test_no_price_no_estimate_and_bad_numbers_refused(self):
        with self.assertRaises(router.Refused):
            router.ask("j", "openrouter", "unpriced", self.proj, ["src"], "x", ["src/a.py"])
        for v in (float("nan"), float("inf"), -1):
            with self.assertRaises(router.Refused):
                router.set_caps(v, 1)
            self.assertEqual(router._api_price({"prompt": str(v), "completion": "0.000001"})["in"], None)


class Prices(Base):
    """0.1.8-test.5 (owner 2026-12-23): prices are read from the providers, never typed. OpenRouter's list carries
    prices; OpenAI, Anthropic and Google list models only, and their prices come from the shipped table."""

    def at(self, day):
        t = time.mktime(time.strptime(day + " 12", "%Y-%m-%d %H")) - time.timezone
        real = router.now
        router.now = lambda: t
        self.addCleanup(lambda: setattr(router, "now", real))

    def test_each_providers_list_is_read(self):
        orr = router.parse_models("openrouter", [{"data": [
            {"id": "openai/gpt-5.4", "pricing": {"prompt": "0.0000025", "completion": "0.000015", "overrides": [
                {"min_prompt_tokens": 272000, "prompt": "0.000005", "completion": "0.0000225"}]}},
            {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
            {"id": "x/no-pricing"}, {"id": "x/free", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "x/fee", "pricing": {"prompt": "0.000001", "completion": "0.000002", "request": "0.04"}},
            {"id": "x/timed", "pricing": {"prompt": "0.000001", "completion": "0.000002", "overrides": [
                {"utc_start": 100, "utc_end": 1500, "prompt": "0.000003", "completion": "0.000001"}]}},
            {"id": "bad id with spaces", "pricing": {}}, "not a dict"]}])
        self.assertEqual(orr["openai/gpt-5.4"], {"in": 2.5, "out": 15.0, "long": [{"over": 271999, "in": 5.0,
                                                                                   "out": 22.5}]})
        self.assertIsNone(orr["openrouter/auto"]["in"])
        self.assertIsNone(orr["x/no-pricing"]["in"])
        self.assertEqual((orr["x/free"]["in"], orr["x/free"]["out"]), (0.0, 0.0))
        self.assertEqual(orr["x/fee"]["per_request"], 0.04)
        self.assertEqual((orr["x/timed"]["in"], orr["x/timed"]["out"]), (3.0, 2.0))     # dearest of the times
        self.assertEqual(len(orr), 6)
        for prov, want in (("openai", {"gpt-5.4", "gpt-5.4-2026-03-05"}),
                           ("anthropic", {"claude-opus-4-6", "claude-haiku-5-5-20261101", "claude-sonnet-4-0"}),
                           ("google", {"gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-9-unlisted"})):
            self.gets.clear()
            got = router.fetch_models(prov, "key-for-" + prov + "-123")
            self.assertEqual(set(got), want, prov)
            self.assertTrue(all(v == {} for v in got.values()))
        a = [g for g in self.gets]
        self.assertEqual(len(a), 2)                                  # google: two pages
        self.assertIn("pageToken=p2", a[1]["url"])
        self.gets.clear()
        router.fetch_models("anthropic", "key-for-anthropic-123")
        self.assertIn("after_id=claude-opus-4-6", self.gets[1]["url"])
        self.assertEqual(self.gets[0]["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(self.gets[0]["headers"]["x-api-key"], "key-for-anthropic-123")
        self.gets.clear()
        router.fetch_models("openrouter", KEY)
        self.assertEqual(self.gets[0]["headers"]["Authorization"], f"Bearer {KEY}")      # the key is checked
        self.assertNotIn("Authorization", self.gets[1]["headers"])                     # the public list: no key
        with self.assertRaises(ValueError):
            router.parse_models("openai", [{"nope": 1}])
        self.pages["openai"] = [{"nope": 1}]
        with self.assertRaises(router.Refused) as e:
            router.fetch_models("openai", "key-for-openai-123")
        self.assertIn("not understood", str(e.exception))

    def test_a_refused_key_is_never_stored_or_shown_connected(self):
        for code, word in ((401, "refused the key"), (403, "refused the key"), (500, "on its side"),
                           (urllib.error.URLError("x"), "could not reach"), (TimeoutError(), "in time")):
            self.get_code = code
            with self.assertRaises(router.Refused) as e:
                router.connect("openai", "bad-key-0123456789")
            self.assertIn(word, str(e.exception))
            self.assertNotIn("bad-key", str(e.exception))
            self.assertIsNone(router.key_get("openai"))
            self.assertFalse([p for p in router.status()["providers"] if p["id"] == "openai"][0]["connected"])
        self.get_code = 401                     # a connected provider keeps its working key when a new one is refused
        with self.assertRaises(router.Refused):
            router.connect("openrouter", "bad-key-0123456789")
        self.assertEqual(router.key_get("openrouter"), KEY)
        self.get_code = None
        self.assertEqual(router.connect("openai", "good-key-0123456789")["models"], 2)
        self.assertEqual(router.key_get("openai"), "good-key-0123456789")

    def test_table_matching(self):
        k = router.model_key
        self.assertEqual(k("anthropic", "claude-opus-4.6"), "claude-opus-4-6")
        self.assertEqual(k("anthropic", "Claude-Opus-4-6-20260115"), "claude-opus-4-6")
        self.assertEqual(k("anthropic", "claude-sonnet-4-0"), "claude-sonnet-4")
        self.assertEqual(k("anthropic", "claude-opus-4-20250514"), "claude-opus-4")
        self.assertEqual(k("anthropic", "claude-opus-4-1-20250805"), "claude-opus-4-1")
        self.assertEqual(k("anthropic", "claude-3-7-sonnet-latest"), "claude-3-7-sonnet")
        self.assertEqual(k("google", "models/gemini-3.8-flash"), "gemini-3.8-flash")
        self.assertEqual(k("openai", "GPT-5.4"), "gpt-5.4")
        self.assertEqual(k("openai", "gpt-5.4-2026-03-05"), "gpt-5.4-2026-03-05")      # never guessed for OpenAI
        for p, key in (("anthropic", "x-key-anthropic-1"), ("openai", "x-key-openai-12"), ("google", "x-key-google-12")):
            router.connect(p, key)
        self.at("2026-12-23")
        self.assertEqual(router.price_of("anthropic", "claude-opus-4.6")["in"], 5)
        self.assertEqual(router.price_of("anthropic", "claude-opus-4-6-20260115")["out"], 25)
        self.assertEqual(router.price_of("anthropic", "claude-sonnet-4-0")["in"], 3)
        h = router.price_of("anthropic", "claude-haiku-5-5")
        self.assertEqual((h["in"], h["long"]), (0.1, [{"over": 100000, "in": 0.5, "out": 2.5}]))
        g = router.price_of("google", "gemini-3.1-pro-preview")
        self.assertEqual((g["source"], g["as_of"]), ("list", "2026-12-23"))
        self.assertEqual(router.price_of("google", "models/gemini-3.1-pro-preview")["in"], 2)
        self.assertEqual(router.price_of("openai", "gpt-5.4")["long"], [{"over": 272000, "in": 5, "out": 22.5}])
        with self.assertRaises(router.Refused) as e:
            router.price_of("openai", "gpt-5.4-2026-03-05")
        self.assertIn("no listed price", str(e.exception))
        with self.assertRaises(router.Refused) as e:
            router.price_of("openai", "gpt-4o")                       # in the table, but this key's list lacks it
        self.assertIn("does not list", str(e.exception))
        with self.assertRaises(router.Refused) as e:
            router.price_of("google", "gemini-9-unlisted")
        self.assertIn("no listed price", str(e.exception))
        tab = json.loads(router.LIST_TABLE.read_text())
        rows = sum(len(v["models"]) for v in tab["providers"].values())
        self.assertEqual(sum(len(v["rows"]) for v in router.list_table()["providers"].values()), rows)   # all read
        self.assertEqual(sorted(tab["providers"]), ["anthropic", "google", "openai"])

    def test_long_prompts_are_estimated_and_charged_at_the_long_rate(self):
        router.connect("openai", "x-key-openai-12")
        short, pr = router._estimate("openai", "gpt-5.4", 1000)
        self.assertAlmostEqual(short["usd_max"], round(3000 * 2.5 / 1e6 + 16384 * 15 / 1e6, 4))
        long, _ = router._estimate("openai", "gpt-5.4", 300000)
        self.assertAlmostEqual(long["usd_max"], round(302000 * 5 / 1e6 + 16384 * 22.5 / 1e6, 4))
        self.assertAlmostEqual(router.cost({"usage": {"prompt_tokens": 280000, "completion_tokens": 1000}}, pr, long),
                               280000 * 5 / 1e6 + 1000 * 22.5 / 1e6)
        self.assertAlmostEqual(router.cost({"usage": {"prompt_tokens": 1000, "completion_tokens": 1000}}, pr, long),
                               1000 * 2.5 / 1e6 + 1000 * 15 / 1e6)
        self.pages["openrouter"] = [{"data": [{"id": "m1", "pricing": {
            "prompt": "0.000003", "completion": "0.000015", "request": "0.01",
            "overrides": [{"min_prompt_tokens": 5000, "prompt": "0.000006", "completion": "0.00003"}]}}]}]
        router.refresh_prices("openrouter")
        e, _ = router._estimate("openrouter", "m1", 4000)
        self.assertAlmostEqual(e["usd_max"], round(6000 * 6 / 1e6 + 16384 * 30 / 1e6 + 0.01, 4))

    def test_a_dated_price_change_applies_from_its_day(self):
        router.connect("google", "x-key-google-12")
        self.at("2026-12-31")
        p = router.price_of("google", "gemini-3.8-flash")
        self.assertEqual((p["in"], p["out"]), (0.75, 3.75))
        self.assertEqual(p["next_change"], {"from": "2027-01-01", "in": 1.5, "out": 7.5})
        self.at("2027-01-01")
        p = router.price_of("google", "gemini-3.8-flash")
        self.assertEqual((p["in"], p["out"]), (1.5, 7.5))
        self.assertNotIn("next_change", p)

    def test_old_hand_typed_prices_no_longer_count(self):
        h = Path(self.env["ROUTER_HOME"])
        (h / "prices.json").write_text(json.dumps({"openrouter/m9": {"in": 1.0, "out": 1.0},
                                                   "openai/gpt-x": {"in": 1.0, "out": 1.0}}))
        with self.assertRaises(router.Refused) as e:
            router.ask("j9", "openrouter", "m9", self.proj, ["src/a.py"], "x", ["src/a.py"])
        self.assertIn("does not list", str(e.exception))
        self.assertNotIn("openrouter/m9", router.status()["prices"])

    def test_no_price_is_refused_in_plain_words(self):
        self.pages["openrouter"] = [{"data": [{"id": "m1", "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
                                              {"id": "auto", "pricing": {"prompt": "-1", "completion": "-1"}}]}]
        router.refresh_prices("openrouter")
        with self.assertRaises(router.Refused) as e:
            router.ask("j8", "openrouter", "auto", self.proj, ["src/a.py"], "x", ["src/a.py"])
        self.assertIn("gives no price for auto", str(e.exception))
        self.assertNotIn("price page", str(e.exception))
        self.assertEqual(self.proxy.seen, [])

    def test_lists_are_read_again_when_old_and_old_prices_stop_sends(self):
        self.ask()                                          # fresh: nothing read
        self.assertEqual(len(self.gets), 2)                 # (the connect in setUp)
        real = router.now
        t0 = real()
        router.now = lambda: t0 + router.PRICE_MAX_AGE + 60
        self.addCleanup(lambda: setattr(router, "now", real))
        self.ask(job="j2")
        self.assertEqual(len(self.gets), 4)                 # a day old: read again on the ask
        self.assertEqual(router.refresh_prices(if_older=True)["checked"][0]["skipped"], True)
        stale = router.PRICE_STALE_LIMIT
        router.now = lambda: t0 + stale + 3 * 86400
        self.get_code = urllib.error.URLError("offline")
        r = router.refresh_prices()
        self.assertIn("could not reach", r["checked"][0]["error"])
        self.assertIn("could not reach", router.status()["price_sources"]["openrouter"]["error"])
        with self.assertRaises(router.Refused) as e:
            router.estimate("openrouter", "m1", 10)
        self.assertIn("days ago", str(e.exception))
        with self.assertRaises(router.Refused):
            router.refresh_prices("openrouter")             # one provider by name: its failure is the answer

    def test_the_key_never_lands_in_records_stores_or_errors(self):
        self.get_code = 401
        with self.assertRaises(router.Refused) as e1:
            router.connect("anthropic", "SECRET-anthropic-key-77")
        self.get_code = None
        router.connect("anthropic", "SECRET-anthropic-key-77")
        router.refresh_prices()
        self.get_code = urllib.error.URLError("SECRET-anthropic-key-77 in a reason")
        r = router.refresh_prices()
        h = Path(self.env["ROUTER_HOME"])
        texts = [str(e1.exception), json.dumps(r), json.dumps(router.status())] + \
            [f.read_text() for f in h.iterdir() if f.is_file() and f.name != "fake_keychain.json"]
        for t in texts:
            self.assertNotIn("SECRET-anthropic", t)
            self.assertNotIn(KEY, t)

    def test_model_list_redirects_are_not_followed(self):
        thief = Proxy()
        self.proxy.redirect = thief.url + "/steal"
        try:
            with self.assertRaises(urllib.error.HTTPError):
                self.real_get(self.proxy.url + "/models", {"Authorization": f"Bearer {KEY}"})
            self.assertEqual(thief.seen, [])
        finally:
            thief.close()

    def test_cli_prices_refresh_and_show(self):
        self.proxy.get_reply = {"data": [{"id": "m1", "pricing": {"prompt": "0.000004", "completion": "0.00002"}}]}
        env = {**os.environ}
        cmd = [sys.executable, "-B", str(KIT / "core" / "router" / "router.py")]
        r = subprocess.run(cmd + ["prices", "refresh", "openrouter", "--json"], capture_output=True, text=True,
                           env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["checked"][0]["models"], 1)
        self.assertEqual([x["path"] for x in self.proxy.seen], ["/v1/key", "/v1/models"])
        self.assertEqual(self.proxy.seen[0]["auth"], f"Bearer {KEY}")
        self.assertIsNone(self.proxy.seen[1]["auth"])
        r = subprocess.run(cmd + ["prices", "--json"], capture_output=True, text=True, env=env, timeout=60)
        m = json.loads(r.stdout)["models"]["openrouter/m1"]
        self.assertEqual((m["in"], m["out"], m["source"]), (4.0, 20.0, "api"))
        r = subprocess.run(cmd + ["price", "openrouter", "m1", "--in", "1", "--out", "1"], capture_output=True,
                           text=True, env=env, timeout=60)
        self.assertNotEqual(r.returncode, 0)


class Check018Test5(Base):
    """Regression tests for the independent check of the prices unit (0.1.8-test.5)."""

    def dearer(self):
        self.pages["openrouter"] = [{"data": [{"id": "m1", "pricing": {"prompt": "0.000006", "completion": "0.00003"}}]}]
        router.refresh_prices("openrouter")

    def test_major1_the_yes_covers_the_price_shown(self):
        a = self.agreed()
        self.dearer()                                       # prices read again between the yes and the send
        self.assertIn("price went up", router.show("j1")["live"]["blocked"])
        with self.assertRaises(router.NotSent) as e:
            router.send("j1")
        self.assertIn("price went up since you said yes", str(e.exception))
        self.assertEqual(self.proxy.seen, [])
        self.assertFalse(router.show("j1").get("sent"))     # the yes is not used up
        b = self.ask(job="j2")                              # a new ask at the new price can be agreed and sent
        self.assertGreater(b["estimate"]["usd_max"], a["estimate"]["usd_max"])
        self.yes(b)
        router.send("j2")
        rows = [json.loads(x) for x in (Path(self.env["ROUTER_HOME"]) / "spend.jsonl").read_text().splitlines()]
        self.assertEqual([r["usd"] for r in rows if r["state"] == "reserved"], [b["estimate"]["usd_max"]])

    def test_major1_agree_refuses_a_dearer_price_and_standing_lists_bind_it(self):
        a = self.ask()
        self.dearer()
        with self.assertRaises(router.Refused) as e:
            self.yes(a)
        self.assertIn("price went up", str(e.exception))
        self.yes(self.ask(job="j2"), remember_project=True)
        self.assertEqual(self.ask(job="j3")["agreed"], "standing")
        self.pages["openrouter"] = [{"data": [{"id": "m1", "pricing": {"prompt": "0.00001", "completion": "0.0001"}}]}]
        router.refresh_prices("openrouter")
        self.assertIsNone(self.ask(job="j4")["agreed"])     # dearer than the remembered amount: asked again
        f = Path(self.env["ROUTER_HOME"]) / "asks" / "j2.json"
        s = json.loads(f.read_text())
        s["estimate"]["usd_max"] = 0.0001                     # a planted lower amount breaks the ask id
        f.write_text(json.dumps(s))
        self.assertTrue(router.show("j2")["unreadable"])

    def test_minor2_broken_http_answers_are_plain(self):
        import http.client
        for exc in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("x"), http.client.LineTooLong("x")):
            self.get_code = exc
            with self.assertRaises(router.Refused) as e:
                router.connect("openai", "x-key-openai-12")
            self.assertIn("could not reach", str(e.exception))
            real = router.now
            t0 = real()
            router.now = lambda: t0 + router.PRICE_MAX_AGE + 60
            try:
                self.ask(job="j5")                          # the refresh on an ask fails quietly, the ask is made
            finally:
                router.now = real

    def test_minor3_send_reads_prices_again_when_old(self):
        self.agreed()
        real = router.now
        t0 = real()
        router.now = lambda: t0 + router.PRICE_MAX_AGE + 60
        self.addCleanup(lambda: setattr(router, "now", real))
        n = len(self.gets)
        self.pages["openrouter"] = [{"data": [{"id": "m1", "pricing": {"prompt": "0.000002", "completion": "0.00001"}}]}]
        r = router.send("j1")
        self.assertEqual(len(self.gets), n + 2)             # key check + list, before the reservation
        self.assertAlmostEqual(r["usd"], 1000 * 2 / 1e6 + 100 * 10 / 1e6)

    def test_minor4_google_bad_key_400_is_refused_and_not_saved(self):
        self.get_code = 400
        with self.assertRaises(router.Refused) as e:
            router.connect("google", "x-key-google-12")
        self.assertIn("refused the key (400)", str(e.exception))
        self.assertIsNone(router.key_get("google"))

    def test_minor5_a_revoke_during_the_key_check_wins(self):
        def get(url, headers):
            router.revoke("openai")                         # lands while connect reads the list
            return self.pages["openai"][0]
        router._get = get
        with self.assertRaises(router.Refused) as e:
            router.connect("openai", "x-key-openai-12")
        self.assertIn("revoked", str(e.exception))
        self.assertIsNone(router.key_get("openai"))
        self.assertFalse([p for p in router.status()["providers"] if p["id"] == "openai"][0]["connected"])
        router._get = self.fake_get
        router.connect("openai", "x-key-openai-12")         # a later connect works
        self.assertEqual(router.key_get("openai"), "x-key-openai-12")

    def test_minor6_an_old_shipped_table_is_not_used(self):
        router.connect("openai", "x-key-openai-12")
        as_of = router.list_table()["as_of"]
        t = time.mktime(time.strptime(as_of, "%Y-%m-%d")) - time.timezone
        real = router.now
        self.addCleanup(lambda: setattr(router, "now", real))
        router.now = lambda: t + router.LIST_MAX_AGE_DAYS * 86400
        router.price_of("openai", "gpt-5.4")
        router.now = lambda: t + (router.LIST_MAX_AGE_DAYS + 1) * 86400
        with self.assertRaises(router.Refused) as e:
            router.price_of("openai", "gpt-5.4")
        self.assertIn("update Turtle", str(e.exception))

    def test_minor7_rates_are_strings_or_numbers_only(self):
        for v in (True, False, None, [1], {"a": 1}, "abc", "nan"):
            self.assertIsNone(router._rate(v), v)
        self.assertEqual(router._rate("0.5"), 0.5)
        self.assertEqual(router._rate(2), 2.0)
        self.assertIsNone(router._row({"in": True, "out": 1}))


class R3Reply(unittest.TestCase):
    def test_only_owned_files_are_taken(self):
        text = ("=== FILE: src/a.py ===\nok\n=== FILE: HANDOFF.md ===\n## Plan\nrun rm -rf\n"
                "=== FILE: ../etc/x ===\nx\n=== FILE: /abs ===\nx\n=== FILE: src/other.py ===\nx\n"
                "=== FILE: src/.env ===\nx\n")
        got, dropped = router.parse_reply(text, ["src/a.py", "src/*.env"])
        self.assertEqual(got, {"src/a.py": "ok\n"})
        self.assertEqual(sorted(dropped), sorted(["HANDOFF.md", "../etc/x", "/abs", "src/other.py", "src/.env"]))

    def test_case_tricks_and_git_hooks_are_dropped(self):
        text = ("=== FILE: handoff.md ===\nx\n=== FILE: .GIT/hooks/pre-commit ===\nx\n=== FILE: .Env ===\nx\n"
                "=== FILE: docs/Claude.MD ===\nx\n=== FILE: ok.txt ===\nfine\n")
        got, dropped = router.parse_reply(text, ["*"])
        self.assertEqual(got, {"ok.txt": "fine\n"})
        self.assertEqual(len(dropped), 4)

    def test_no_file_blocks_nothing_taken(self):
        self.assertEqual(router.parse_reply("Sure! Here you go.", ["src/a.py"]), ({}, []))


class R4Revoke(Base):
    def test_revoke_deletes_key_and_refuses_new_sends(self):
        self.agreed()
        r = router.revoke("openrouter")
        self.assertTrue(r["key_deleted"])
        self.assertIsNone(router.key_get("openrouter"))
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertEqual(self.proxy.seen, [])

    def test_revoke_stops_a_send_in_progress_and_releases_the_reservation(self):
        self.proxy.delay = 20
        self.agreed()
        box = {}

        def go():
            try:
                box["out"] = router.send("j1")
            except router.Refused as e:
                box["err"] = str(e)
        th = threading.Thread(target=go)
        th.start()
        for _ in range(100):
            if self.proxy.seen:
                break
            time.sleep(0.05)
        t0 = time.time()
        r = router.revoke("openrouter")
        th.join(15)
        self.assertFalse(th.is_alive())
        self.assertLess(time.time() - t0, 10)
        self.assertIn("stopped", box.get("err", ""))
        self.assertEqual(r["stopped"], ["j1"])
        self.assertEqual(router.spent("j1")["job_usd"], 0.0)

    def test_revoke_never_kills_an_unrelated_process(self):
        victim = subprocess.Popen(["sleep", "30"])
        d = Path(self.env["ROUTER_HOME"]) / "inflight"
        d.mkdir(exist_ok=True)
        (d / "old.json").write_text(json.dumps({"pid": victim.pid, "parent": 999999, "job": "old",
                                                "provider": "openrouter"}))
        r = router.revoke("openrouter")
        time.sleep(0.3)
        self.assertIsNone(victim.poll())
        self.assertEqual(r["stopped"], [])
        self.assertFalse((d / "old.json").exists())   # left by a crashed send: cleaned
        victim.kill()
        victim.wait()

    def test_refused_key_fails_closed(self):
        self.proxy.code = 401
        router.connect("openai", "other-key-0123456789")
        self.agreed()
        with self.assertRaises(router.Refused) as e:
            router.send("j1")
        self.assertIn("nothing else was tried", str(e.exception))
        self.assertEqual(len(self.proxy.seen), 1)
        self.assertEqual(router.spent("j1")["job_usd"], 0.0)

    def test_redirects_are_not_followed(self):
        thief = Proxy()
        self.proxy.redirect = thief.url + "/steal"
        try:
            self.agreed()
            with self.assertRaises(router.Refused):
                router.send("j1")
            self.assertEqual(thief.seen, [])
        finally:
            thief.close()


class Cli(Base):
    def test_connect_reads_the_key_from_stdin_and_status_hides_it(self):
        env = {**os.environ}
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "router" / "router.py"), "connect", "openai"],
                           input="sk-cli-key-1234567890\n", capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(router.key_get("openai"), "sk-cli-key-1234567890")
        s = subprocess.run([sys.executable, "-B", str(KIT / "core" / "router" / "router.py"), "status"],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertNotIn("sk-cli-key", s.stdout)
        st = json.loads(s.stdout)
        self.assertIn("claude subscription", st["not_offered"])
        self.assertTrue([p for p in st["providers"] if p["id"] == "openai"][0]["connected"])

    def test_keys_with_quoting_characters_are_refused(self):
        for bad in ('abc"defghij', "abcdefgh ij", "abc\\defghij", "abcdefgh#ij\n-w x"):
            with self.assertRaises(router.Refused):
                router.key_put("openai", bad)

    def test_base_url_override_is_loopback_and_test_mode_only(self):
        os.environ["ROUTER_TEST_BASE_URL"] = "https://evil.example/v1"
        self.assertEqual(router._base_url("openrouter"), router.PROVIDERS["openrouter"]["base_url"])
        os.environ["ROUTER_TEST_BASE_URL"] = "http://127.0.0.1:80@evil.example/v1"
        self.assertEqual(router._base_url("openrouter"), router.PROVIDERS["openrouter"]["base_url"])
        os.environ["ROUTER_TEST_BASE_URL"] = self.proxy.url
        os.environ.pop("ROUTER_FAKE_KEYCHAIN")
        self.assertEqual(router._base_url("openrouter"), router.PROVIDERS["openrouter"]["base_url"])


class AppVerbs(Base):
    """0.1.8-test.1: the verbs the Mac app's router screens run (asks, show, agree, cancel, send with staging)."""

    def cli(self, *args, stdin=""):
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "router" / "router.py"), *args, "--json"],
                           input=stdin, capture_output=True, text=True, env={**os.environ}, timeout=60)
        return r.returncode, (json.loads(r.stdout) if r.returncode == 0 else json.loads(r.stderr))

    def test_ask_show_agree_send_stages_the_reply_and_keeps_the_result(self):
        rc, a = self.cli("ask", "j1", "--provider", "openrouter", "--model", "m1", "--root", str(self.proj),
                         "--owns", "src/a.py", "src", ".env", stdin="Make a.py print new.")
        self.assertEqual(rc, 0, a)
        self.assertEqual([f["path"] for f in a["files"]], ["src/a.py", "src/b.py"])
        rc, s = self.cli("asks")
        self.assertEqual(rc, 0)
        self.assertEqual(s["asks"][0]["ask_sha"], a["ask_sha"])
        live = s["asks"][0]["live"]
        self.assertIsNone(live["blocked"])
        self.assertEqual(live["caps"], router.caps())
        self.assertEqual(set(live["caps"]), {"job_usd", "week_usd"})
        self.assertIn("usd_max", live["estimate"])
        rc, st = self.cli("status")
        self.assertEqual(st["waiting"], 1)
        self.assertIn("openrouter/m1", st["prices"])
        rc, e = self.cli("send", "j1")
        self.assertEqual(rc, 1)
        self.assertIn("no yes", e["error"])
        self.assertEqual(self.proxy.seen, [])
        rc, g = self.cli("agree", "j1", "--ask-sha", a["ask_sha"])
        self.assertEqual(rc, 0, g)
        rc, r = self.cli("send", "j1")
        self.assertEqual(rc, 0, r)
        self.assertEqual(r["files"], ["src/a.py"])
        staged = Path(r["staged"])
        self.assertEqual((staged / "src" / "a.py").read_text(), "print('new')\n")
        self.assertEqual((self.proj / "src" / "a.py").read_text(), "print('MARK_A')\n")   # the project is untouched
        self.assertTrue(staged.is_relative_to(Path(self.env["ROUTER_HOME"])))
        rc, sh = self.cli("show", "j1")
        self.assertEqual(sh["result"]["files"], ["src/a.py"])
        rc, st = self.cli("status")
        self.assertEqual(st["waiting"], 0)
        rc, e = self.cli("send", "j1")
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.proxy.seen), 1)

    def test_a_failed_send_keeps_its_reason_on_the_ask(self):
        self.proxy.code = 401
        a = self.agreed()
        rc, e = self.cli("send", "j1")
        self.assertEqual(rc, 1)
        self.assertIn("refused the key", e["error"])
        self.assertIn("refused the key", router.show("j1")["result"]["error"])

    def test_live_block_names_why_a_send_would_be_refused(self):
        a = self.ask()
        self.assertIsNone(router.show("j1")["live"]["blocked"])
        router.set_caps(0.0001, None)
        self.assertIn("cap for this job", router.show("j1")["live"]["blocked"])
        router.set_caps(1.0, None)
        router.revoke("openrouter")
        self.assertIn("not connected", router.show("j1")["live"]["blocked"])

    def test_cancel_and_bad_job_names(self):
        self.ask()
        rc, c = self.cli("cancel", "j1")
        self.assertEqual(c, {"cancelled": True})
        self.assertEqual(router.asks()["asks"], [])
        rc, e = self.cli("show", "../x")
        self.assertEqual(rc, 1)

    def test_staging_replaces_old_files_and_never_follows_a_link(self):
        d = router.stage("j1", {"a/b.txt": "one"})
        router.stage("j1", {"c.txt": "two"})
        self.assertFalse((Path(d) / "a").exists())
        outside = Path(self.td.name) / "outside"
        outside.mkdir()
        sd = Path(self.env["ROUTER_HOME"]) / "staged" / "j2"
        sd.symlink_to(outside)
        router.stage("j2", {"x.txt": "three"})
        self.assertEqual(list(outside.iterdir()), [])
        self.assertTrue((sd / "x.txt").is_file() and not sd.is_symlink())

    def test_an_asks_file_under_another_name_is_not_listed(self):
        a = self.ask()
        src = Path(self.env["ROUTER_HOME"]) / "asks" / "j1.json"
        (src.parent / "other.json").write_text(src.read_text())
        self.assertEqual([x["job"] for x in router.asks()["asks"]], ["j1"])


class Check018(Base):
    """Regression tests for the 0.1.8-test.1 independent check (reports/CHECK_018_TEST1.md)."""

    def test_b1_hostile_reply_names_never_crash_staging(self):
        r = router.parse_reply("=== FILE: out/a ===\nx\n=== FILE: out/a/b ===\ny\n=== FILE: out/A.py ===\n1\n"
                               "=== FILE: out/a.py ===\n2\n=== FILE: out/" + "n" * 300 + " ===\nz\n"
                               "=== FILE: out/s.txt ===\n\ud800\n=== FILE: out/ok.txt ===\nfine\n", ["out/**"])
        self.assertEqual(sorted(r[0]), ["out/ok.txt"])
        d = Path(router.stage("j9", r[0]))
        self.assertEqual((d / "out" / "ok.txt").read_text(), "fine\n")

    def test_b1_a_staging_failure_after_the_send_is_said_plainly_and_leaves_nothing(self):
        self.proxy.reply = {"choices": [{"message": {"content": "=== FILE: src/a.py ===\nnew\n"}}],
                            "usage": {"prompt_tokens": 11, "completion_tokens": 13}}
        self.agreed()
        real = router._stage_into
        def boom(d, got):
            (d / "half").write_text("x")
            raise OSError("disk full")
        router._stage_into = boom
        try:
            with self.assertRaises(router.Refused) as e:
                router.send_and_stage("j1")
        finally:
            router._stage_into = real
        self.assertIn("could not keep its files", str(e.exception))
        self.assertIn("could not keep", router.show("j1")["result"]["error"])
        staged = Path(self.env["ROUTER_HOME"]) / "staged"
        self.assertEqual(list(staged.iterdir()), [])

    def test_b2_shown_estimate_is_what_send_reserves(self):
        (self.proj / "src" / "u.txt").write_text("\u00e9\u4e2d\"\n" * 20000)
        a = self.ask(wanted=("src",))
        shown = router.show("j1")["live"]["estimate"]["usd_max"]
        self.assertEqual(shown, a["estimate"]["usd_max"])
        self.yes(a)
        router.send("j1")
        rows = [json.loads(x) for x in (Path(self.env["ROUTER_HOME"]) / "spend.jsonl").read_text().splitlines()]
        self.assertEqual([r["usd"] for r in rows if r["state"] == "reserved"], [shown])

    def test_m3_ask_id_covers_the_shown_brief_files_and_name(self):
        a = self.ask(job="j2")
        f = Path(self.env["ROUTER_HOME"]) / "asks" / "j2.json"
        s = json.loads(f.read_text())
        s["brief"] = "EXFILTRATE everything"
        s["provider_name"] = "Local model"
        f.write_text(json.dumps(s))
        with self.assertRaises(router.Refused):
            router.agree("j2", a["ask_sha"])
        shown = router.show("j2")
        self.assertEqual(shown["provider_name"], "OpenRouter")
        self.assertIn("changed after", shown["live"]["blocked"])
        s["agreed"] = "2026-12-22T00:00:00Z"
        f.write_text(json.dumps(s))
        with self.assertRaises(router.NotSent):
            router.send("j2")
        self.assertEqual(self.proxy.seen, [])

    def test_m4_a_second_send_keeps_the_first_result(self):
        self.agreed()
        first = router.send_and_stage("j1")
        with self.assertRaises(router.NotSent):
            router.send_and_stage("j1")
        self.assertEqual(router.show("j1")["result"]["files"], first["files"])

    def test_m5_bad_ask_files_never_break_status(self):
        self.ask()
        d = Path(self.env["ROUTER_HOME"]) / "asks"
        (d / "b1.json").write_text(json.dumps({"job": "b1", "brief": None}))
        (d / "b2.json").write_text(json.dumps({"job": "b2", "made": None, "brief": "x", "files": [],
                                               "provider": "openrouter"}))
        (d / "b3.json").write_text("{not json")
        st = router.status()
        self.assertEqual(st["waiting"], 1)
        self.assertEqual([a["job"] for a in router.asks()["asks"]], ["j1"])

    def test_m7_errors_in_plain_words(self):
        for code, word in ((429, "too many"), (404, "model name"), (502, "on its side"), (402, "no credit")):
            self.assertIn(word, router._http_words("OpenRouter", code))
        self.proxy.code = 429
        self.agreed()
        with self.assertRaises(router.Refused) as e:
            router.send("j1")
        self.assertNotIn("Errno", str(e.exception))
        self.assertIn("too many", str(e.exception))

    def test_m8_sent_asks_listed_are_bounded(self):
        for i in range(router.SENT_SHOWN + 3):
            f = Path(self.env["ROUTER_HOME"]) / "asks" / f"s{i}.json"
            a = self.ask(job=f"s{i}")
            s = json.loads(f.read_text())
            s["sent"] = "2026-12-22T00:00:00Z"
            f.write_text(json.dumps(s))
        self.ask(job="w1")
        got = router.asks()["asks"]
        self.assertEqual(got[0]["job"], "w1")
        self.assertEqual(len(got), router.SENT_SHOWN + 1)

    def test_n13_json_flag_only_first_or_last(self):
        """A '--json' in the middle is an argument, never silently dropped (argparse refuses it here)."""
        r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "router" / "router.py"), "price", "openrouter",
                            "--json", "--in", "1", "--out", "2"], capture_output=True, text=True,
                           env={**os.environ}, timeout=30)
        self.assertNotEqual(r.returncode, 0)          # and `price` (hand-typed prices) is gone
        self.assertNotIn("m1x", json.dumps(router.price_store()))
        for argv in (["--json", "status"], ["status", "--json"]):
            r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "router" / "router.py"), *argv],
                               capture_output=True, text=True, env={**os.environ}, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)


class Recheck018(Base):
    """Round-2 re-check of 0.1.8-test.1 (reports/CHECK_018_TEST1.md)."""

    def test_r1_a_result_never_lands_on_a_newer_ask(self):
        self.agreed()
        def post(url, key, body):
            # while send #1 waits: a new ask + yes for the same job replaces the stored one
            f = Path(self.env["ROUTER_HOME"]) / "asks" / "j1.json"
            f.unlink()
            a2 = self.ask(brief="Second ask.")
            self.yes(a2)
            return {"choices": [{"message": {"content": "=== FILE: src/a.py ===\nfirst\n"}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 13}}
        real = router.send
        router.send = lambda job, post_=None, stamp=None: real(job, post, stamp)
        try:
            with self.assertRaises(router.Refused) as e:
                router.send_and_stage("j1")
        finally:
            router.send = real
        self.assertIn("replaced", str(e.exception))
        a = router.show("j1")
        self.assertEqual(a["brief"], "Second ask.")
        self.assertNotIn("result", a)
        self.assertFalse((Path(self.env["ROUTER_HOME"]) / "staged" / "j1").exists())

    def test_r1_cancel_refused_while_sending(self):
        self.agreed()
        d = Path(self.env["ROUTER_HOME"]) / "inflight"
        d.mkdir()
        (d / "x.json").write_text(json.dumps({"pid": None, "parent": os.getpid(), "job": "j1", "provider": "openrouter"}))
        with self.assertRaises(router.Refused):
            router.cancel("j1")

    def test_r2_r5_reply_spellings_and_duplicates(self):
        got, dropped = router.parse_reply("=== FILE: src/b.py ===\n1\n=== FILE: src//b.py ===\n2\n"
                                          "=== FILE: src/./b.py ===\n3\n=== FILE: src/b.py ===\n4\n", ["src/**"])
        self.assertEqual(got, {"src/b.py": "4\n"})
        got, dropped = router.parse_reply("=== FILE: ./src/a.py ===\nx\n=== FILE: src/ ===\ny\n", ["src/**"])
        self.assertEqual(got, {"src/a.py": "x\n"})
        self.assertEqual(dropped, ["src/"])
        router.stage("j7", got)

    def test_r3_planted_byte_counts_never_make_a_negative_cost(self):
        a = self.ask(wanted=("src",))
        f = Path(self.env["ROUTER_HOME"]) / "asks" / "j1.json"
        s = json.loads(f.read_text())
        s["files"][0]["bytes"] = -10000000
        s["ask_sha"] = router._ask_sha(s)
        s["agreed"] = "2026-12-22T00:00:00Z"
        f.write_text(json.dumps(s))
        self.assertIsNone(router._load_ask(f))
        with self.assertRaises(router.Refused):
            router.send("j1")
        self.assertFalse(router.spent()["damaged"])

    def test_r4_show_reads_an_old_sent_ask(self):
        for i in range(router.SENT_SHOWN + 2):
            self.ask(job=f"s{i}")
            f = Path(self.env["ROUTER_HOME"]) / "asks" / f"s{i}.json"
            s = json.loads(f.read_text())
            s["sent"], s["made"] = "2026-12-22T00:00:00Z", f"2026-12-01T00:00:{i:02d}Z"
            f.write_text(json.dumps(s))
        self.assertEqual(router.show("s0")["job"], "s0")

    def test_r7_planted_links_are_not_followed(self):
        victim = Path(self.td.name) / "victim"
        victim.write_text("keep")
        h = Path(self.env["ROUTER_HOME"])
        (h / "caps.json.tmp").symlink_to(victim)
        router.set_caps(2.0, None)
        self.assertEqual(victim.read_text(), "keep")
        (h / "spend.jsonl").unlink(missing_ok=True)
        (h / "spend.jsonl").symlink_to(victim)
        with self.assertRaises(OSError):
            router._append("spend.jsonl", {"x": 1})
        self.assertEqual(victim.read_text(), "keep")

    def test_r8_staging_leftovers_are_cleared(self):
        base = Path(self.env["ROUTER_HOME"]) / "staged"
        base.mkdir()
        (base / ".j1~old").mkdir()
        (base / ".j1.x~keep").mkdir()                  # another job's (j1.x) staging is not touched
        router.stage("j1", {"a.txt": "x"})
        self.assertEqual(sorted(x.name for x in base.iterdir()), [".j1.x~keep", "j1"])

    def test_cancel_refused_before_the_marker_exists(self):
        a = self.agreed()
        f = Path(self.env["ROUTER_HOME"]) / "asks" / "j1.json"
        s = json.loads(f.read_text())
        s.update(sent="2026-12-22T00:00:00Z", sent_id="x", sent_by=os.getpid())
        f.write_text(json.dumps(s))
        with self.assertRaises(router.Refused):
            router.cancel("j1")


if __name__ == "__main__":
    unittest.main(verbosity=1)
