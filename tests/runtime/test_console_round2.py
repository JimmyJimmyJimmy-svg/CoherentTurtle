#!/usr/bin/env python3
"""Console round 2 (owner test): provider credentials and access keys from the console, browser sessions that survive
a restart, and the AI-provider (pipe) selector: an organism default plus a per-member choice, one store for the CLI
and the console. Secret-leak checks run over every route, the event journal, logs, the snapshot and the MCP tools for
each credential field. Hermetic: stub agent CLIs, no network (provider tests here only hit a closed local port)."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_serve as ts  # noqa: E402

KIT, ROOT, check, org = ts.KIT, ts.ROOT, ts.check, ts.org
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "serve"), str(KIT / "core" / "registry")]
import session_outcome  # noqa: E402


def login(srv, token):
    """Sign in like the console: returns (cookie, csrf) or (None, None)."""
    r = urllib.request.Request(srv.base + "/api/v1/session", data=json.dumps({"token": token}).encode(), method="POST",
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            ck = resp.headers.get("Set-Cookie", "").split(";")[0]
            return ck, json.loads(resp.read())["csrf"]
    except urllib.error.HTTPError:
        return None, None


def creq(srv, method, path, cookie, csrf=None, body=None):
    h = {"Cookie": cookie}
    if csrf:
        h["X-CSRF-Token"] = csrf
    return ts.jreq(srv, method, path, body=body, headers=h)


def closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def pipes() -> dict:
    return json.loads(org("pipe", "show", "--json").stdout)


def run() -> int:
    # ---------------------------------------------------------------- outcome classifier: non-claude failures
    def cls(text, rc, pipe):
        f = ts.TMP / f"log-{time.time_ns()}.jsonl"
        f.write_text(text)
        return session_outcome.classify(f, rc, pipe)
    check("gemini 'API key not valid' -> no_credential (Gemini)",
          (lambda o: o["kind"] == "no_credential" and o["text"] == "Gemini is not connected")(
              cls("Error: API key not valid. Please pass a valid API key. API_KEY_INVALID\n", 1, "gemini")))
    check("antigravity 402 prepaid credits -> credit",
          cls('{"event":"error","error":"402 Your prepaid credits are depleted"}\n', 1, "antigravity")["kind"] == "credit")
    check("codex missing key -> no_credential",
          cls("Error: Missing environment variable: `OPENAI_API_KEY`\n", 1, "codex")["kind"] == "no_credential")
    check("missing harness (exit 127) -> not_installed with another-provider hint",
          (lambda o: o["kind"] == "not_installed" and "another AI provider" in o["next"])(cls("", 127, "codex")))

    # ---------------------------------------------------------------- organism
    r = subprocess.run(["organism", "init", str(ROOT), "--name", "round2", "--binder", "test round two"],
                       capture_output=True, text=True, env=dict(ts.ENV))
    assert r.returncode == 0, r.stderr
    org("speciate", "steward", "ops", "--binder", "run the ops")
    org("speciate", "subroot", "sub-a", "--parent", "steward-ops", "--binder", "do a")
    reg = json.loads((ROOT / ".organism/registry.json").read_text())
    check("init: default_pipe claude, root follows the default; speciate: members follow it too",
          reg.get("default_pipe") == "claude" and all(m["pipe"] == "default" for m in reg["members"]))
    check("registry validates with 'default' members", org("registry", "validate").returncode == 0)

    # ---------------------------------------------------------------- pipe CLI (one store)
    check("pipe show: default claude, everyone follows", (lambda p: p["default"] == "claude" and
          all(m["follows_default"] and m["pipe"] == "claude" for m in p["members"]))(pipes()))
    check("pipe default codex", org("pipe", "default", "codex").returncode == 0 and pipes()["default"] == "codex")
    dr = org("water", "sub-a", "--task", "x", "--dry-run").stdout
    check("water resolves a following member to the default (codex)", "pipe=codex" in dr)
    check("pipe set sub-a gemini", org("pipe", "set", "sub-a", "gemini").returncode == 0)
    dr = org("water", "sub-a", "--task", "x", "--dry-run").stdout
    check("water uses the member's own choice (gemini)", "pipe=gemini" in dr)
    check("--pipe still wins for one run", "pipe=claude" in org("water", "sub-a", "--task", "x", "--pipe", "claude",
                                                                 "--dry-run").stdout)
    check("unknown pipe refused", org("pipe", "set", "sub-a", "gpt").returncode != 0
          and org("pipe", "default", "default").returncode != 0)
    check("pipe set: refused inside a member session",
          org("pipe", "default", "claude", env={"ORGANISM_MEMBER": "steward-ops"}).returncode != 0
          and pipes()["default"] == "codex")
    dr = org("water", "sub-a", "--task", "x", "--pipe", "codex", "--dry-run").stdout
    check("codex dry run exports the OpenAI key names only", "OPENAI_API_KEY" in dr and "CODEX_API_KEY" in dr)
    org("pipe", "default", "claude")
    org("pipe", "set", "sub-a", "default")

    # ---------------------------------------------------------------- server
    auth = ts.TMP / "stub_auth"
    auth.write_text("none")
    ts.ENV["STUB_AUTH_FILE"] = str(auth)
    owner = org("serve", "token", "create", "--name", "me", "--scope", "owner").stdout.strip()
    agent = org("serve", "token", "create", "--name", "steward-ops", "--scope", "agent").stdout.strip()
    reader = org("serve", "token", "create", "--name", "viewer", "--scope", "read").stdout.strip()
    srv = ts.Srv()
    secrets_seen: list[str] = []
    try:
        # ------------------------------------------------ C. sessions persist, hashed, expiring, revocable
        ck, csrf = login(srv, owner)
        check("owner signs in", bool(ck and csrf))
        sf = ROOT / ".organism/serve_sessions.json"
        raw = sf.read_text() if sf.exists() else ""
        check("session file: mode 600, hashes only (no id, csrf or token)",
              sf.exists() and oct(sf.stat().st_mode & 0o777) == "0o600" and ck.split("=", 1)[1] not in raw
              and csrf not in raw and owner not in raw)
        check("session record expires (expires_ts in the future, <= 14 days)",
              all(time.time() < v["expires_ts"] <= time.time() + 14 * 86400 + 5
                  for v in json.loads(raw)["sessions"].values()))
        srv.close()
        srv = ts.Srv()
        code, j = creq(srv, "GET", "/api/v1/session", ck)
        check("after a restart the browser is still signed in, same CSRF", code == 200 and j.get("csrf") == csrf)
        code, _ = creq(srv, "POST", "/api/v1/settings/autopilot", ck, csrf, {"act": False})
        check("after a restart a change with the CSRF value works", code == 200)
        code, _ = creq(srv, "POST", "/api/v1/settings/autopilot", ck, "wrong", {"act": False})
        check("a wrong CSRF value is still refused", code == 403)
        ck2, csrf2 = login(srv, owner)
        creq(srv, "POST", "/api/v1/session/logout", ck2, csrf2, {})
        check("sign out ends that session only", creq(srv, "GET", "/api/v1/session", ck2)[0] == 401
              and creq(srv, "GET", "/api/v1/session", ck)[0] == 200)

        # ------------------------------------------------ B. access keys from the console
        code, k = creq(srv, "POST", "/api/v1/tokens", ck, csrf, {"name": "laptop", "scope": "read"})
        newtok = k.get("token", "") if isinstance(k, dict) else ""
        check("create key: shown once in the answer", code == 200 and newtok.startswith("sdl_r_"))
        code, lst = creq(srv, "GET", "/api/v1/tokens", ck)
        txt = json.dumps(lst)
        check("key list: names and kinds, never a key or a hash",
              code == 200 and any(t["name"] == "laptop" for t in lst["tokens"]) and newtok not in txt
              and owner not in txt and not re.search(r"[0-9a-f]{64}", txt) and "sha256" not in txt)
        check("key list marks this browser's key", any(t["name"] == "me" and t["this_browser"] for t in lst["tokens"]))
        lk, _ = login(srv, newtok)
        check("the new key signs in another browser", bool(lk))
        code, _ = creq(srv, "POST", "/api/v1/tokens", ck, csrf, {"name": "laptop", "scope": "owner"})
        check("a second key with the same name is refused", code == 409)
        code, _ = creq(srv, "POST", "/api/v1/tokens", ck, csrf, {"name": "bad name", "scope": "owner"})
        check("a bad key name is refused", code == 400)
        code, _ = creq(srv, "POST", "/api/v1/tokens/revoke", ck, csrf, {"name": "laptop"})
        check("revoke: done, and the browser signed in with it is signed out",
              code == 200 and creq(srv, "GET", "/api/v1/session", lk)[0] == 401)
        check("revoked key no longer signs in", login(srv, newtok)[0] is None)
        code, _ = ts.jreq(srv, "POST", "/api/v1/tokens", tok=agent, body={"name": "x1", "scope": "owner"})
        check("an agent token cannot make keys", code == 403)
        code, _ = ts.jreq(srv, "GET", "/api/v1/tokens", tok=reader)
        check("a view-only token cannot list keys", code == 403)
        code, _ = creq(srv, "POST", "/api/v1/tokens", ck, None, {"name": "x2", "scope": "owner"})
        check("making a key without the CSRF value is refused", code == 403)

        # ------------------------------------------------ A. credentials: write-only
        vals = {"claude": ("ANTHROPIC_API_KEY", "sk-ant-dummy-" + os.urandom(12).hex()),
                "codex": ("OPENAI_API_KEY", "sk-dummy-" + os.urandom(12).hex()),
                "gemini": ("GEMINI_API_KEY", "AIza-dummy-" + os.urandom(12).hex()),
                "open": ("OPEN_PIPE_API_KEY", "open-dummy-" + os.urandom(12).hex())}
        for pid, (name, v) in vals.items():
            code, j = creq(srv, "POST", "/api/v1/providers/credential", ck, csrf, {"provider": pid, "name": name, "value": v})
            check(f"set {name}: ok, answer has no value", code == 200 and v not in json.dumps(j))
            secrets_seen.append(v)
        port = closed_port()
        base_url = f"http://127.0.0.1:{port}/v1"
        code, _ = creq(srv, "POST", "/api/v1/providers/credential", ck, csrf,
                       {"provider": "open", "name": "OPEN_PIPE_BASE_URL", "value": base_url})
        check("set the open server address", code == 200)
        envtxt = (ROOT / ".env").read_text()
        check(".env holds them, mode 600", all(v in envtxt for _, v in vals.values())
              and oct((ROOT / ".env").stat().st_mode & 0o777) == "0o600")
        check("open server address selects the 'custom' endpoint", "OPEN_PIPE_ENDPOINT=custom" in envtxt)
        code, p = creq(srv, "GET", "/api/v1/providers?refresh=true", ck)
        byid = {x["id"]: x for x in p["providers"]}
        check("providers: each credential shows set, with no value",
              all(any(f["name"] == n and f["set"] for f in byid[pid]["fields"]) for pid, (n, _) in vals.items()))
        check("providers: claude uses the API key, ready until tested", byid["claude"]["uses"] == "API key")
        check("providers: concierge always on Claude, stated", p["concierge"]["provider"] == "claude"
              and p["concierge"]["follows_default"] is False)
        code, j = creq(srv, "POST", "/api/v1/providers/credential", ck, csrf,
                       {"provider": "claude", "name": "ANTHROPIC_API_KEY", "value": "short"})
        check("a too-short value is refused (and not echoed)", code == 400 and "short" not in json.dumps(j))
        code, _ = creq(srv, "POST", "/api/v1/providers/credential", ck, csrf,
                       {"provider": "claude", "name": "PATH", "value": "xxxxxxxxxxxx"})
        check("a name that is not one of the provider's settings is refused", code == 400)
        code, _ = creq(srv, "POST", "/api/v1/providers/credential", ck, csrf,
                       {"provider": "claude", "name": "ANTHROPIC_API_KEY", "value": "abc\ndef=1234567"})
        check("a value with a newline is refused (no .env injection)", code == 400 and "def=1234567" not in (ROOT / ".env").read_text())

        # tests: real minimal calls (stub CLI for claude; closed local port for open; nothing for missing keys)
        code, t = creq(srv, "POST", "/api/v1/providers/test", ck, csrf, {"provider": "claude"})
        check("claude test with a wrong key fails with a plain reason",
              code == 200 and t["passed"] is False and "refused the API key" in t["reason"])
        code, t = creq(srv, "POST", "/api/v1/providers/test", ck, csrf, {"provider": "open"})
        check("open test against a closed port: 'could not reach'", t.get("passed") is False and "could not reach" in t["reason"])
        code, p = creq(srv, "GET", "/api/v1/providers", ck)
        cl = next(x for x in p["providers"] if x["id"] == "claude")
        check("a failed test makes the provider not ready, with the reason",
              cl["ready"] is False and "last test failed" in cl["reason"])
        code, c = creq(srv, "GET", "/api/v1/connection", ck)
        check("watering pre-flight (connection) is per provider and says why",
              c["agents"]["claude"]["connected"] is False and "refused" in c["agents"]["claude"]["reason"]
              and set(c["agents"]) == {"claude", "codex", "gemini", "antigravity", "open"})

        # who may touch credentials
        code, _ = ts.jreq(srv, "POST", "/api/v1/providers/credential", tok=agent,
                          body={"provider": "claude", "name": "ANTHROPIC_API_KEY", "value": "sk-ant-agent-000000000"})
        check("an agent token cannot set a credential", code == 403)
        code, _ = creq(srv, "POST", "/api/v1/providers/credential", ck, None,
                       {"provider": "claude", "name": "ANTHROPIC_API_KEY", "value": "sk-ant-nocsrf-0000000000"})
        check("setting a credential without the CSRF value is refused", code == 403)
        code, j = ts.jreq(srv, "POST", "/mcp", tok=agent, body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [t["name"] for t in (j.get("result") or {}).get("tools", [])]
        new_owner = {"set_credential", "remove_credential", "test_provider", "claude_signin_start", "claude_signin_finish",
                     "claude_signin_cancel", "claude_signout", "set_default_pipe", "set_member_pipe", "access_tokens",
                     "create_access_token", "revoke_access_token"}
        check("none of the new owner verbs is an MCP tool; ai_providers (names only) is",
              not (set(names) & new_owner) and "ai_providers" in names)
        code, j = ts.jreq(srv, "POST", "/mcp", tok=agent, body={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "set_credential", "arguments": {"provider": "claude",
                                     "name": "ANTHROPIC_API_KEY", "value": "sk-ant-mcp-00000000000"}}})
        check("set_credential over MCP is refused", "sk-ant-mcp" not in (ROOT / ".env").read_text())
        r = org("call", "set_credential", "--provider", "claude", "--name", "ANTHROPIC_API_KEY", "--value", "sk-ant-cli-000000000")
        check("set_credential from the CLI is refused (values never on a command line)",
              r.returncode != 0 and "sk-ant-cli" not in (ROOT / ".env").read_text())

        # ------------------------------------------------ leak sweep: every route, MCP, journal, logs, snapshot
        blobs = []
        code, spec = ts.jreq(srv, "GET", "/openapi.json")
        for path, ops in spec["paths"].items():
            if "get" in ops and "{" not in path and "stream" not in path:
                blobs.append(ts.req(srv, "GET", path + ("?refresh=true" if "provider" in path or "connection" in path else ""),
                                    tok=owner)[1])
        for mid in ("root", "steward-ops", "sub-a"):
            for sub in ("", "/handoff", "/canon", "/log", "/artifacts"):
                blobs.append(ts.req(srv, "GET", f"/api/v1/members/{mid}{sub}", tok=owner)[1])
        blobs.append(ts.req(srv, "GET", "/api/v1/events?since=-1&limit=1000", tok=owner)[1])
        for v in ("organism_status", "ai_providers", "agent_connection", "timeline", "list_walls", "doctor", "usage"):
            blobs.append(json.dumps(ts.jreq(srv, "POST", "/mcp", tok=agent, body={"jsonrpc": "2.0", "id": 9,
                                    "method": "tools/call", "params": {"name": v, "arguments": {}}})[1]))
        files = [p for p in ROOT.rglob("*") if p.is_file() and p.name != ".env" and ".git/" not in str(p)]
        blobs += [p.read_text(errors="replace") for p in files]
        blobs.append(org("snapshot").stdout + org("events").stdout + org("doctor").stdout)
        leaks = [v[:14] for v in secrets_seen if any(v in b for b in blobs)]
        check(f"no credential value in any route, MCP tool, event, log, snapshot or state file ({len(blobs)} reads)",
              not leaks)

        # remove
        for pid, (name, v) in vals.items():
            code, _ = creq(srv, "POST", "/api/v1/providers/credential/remove", ck, csrf, {"provider": pid, "name": name})
        creq(srv, "POST", "/api/v1/providers/credential/remove", ck, csrf, {"provider": "open", "name": "OPEN_PIPE_BASE_URL"})
        envtxt = (ROOT / ".env").read_text()
        check("remove: values gone from .env, endpoint back to local",
              not any(v in envtxt for _, v in vals.values()) and "OPEN_PIPE_ENDPOINT=custom" not in envtxt)
        code, p = creq(srv, "GET", "/api/v1/providers?refresh=true", ck)
        check("remove: shows not set, and old test results are cleared",
              all(not f["set"] for x in p["providers"] for f in x["fields"])
              and next(x for x in p["providers"] if x["id"] == "claude")["last_check"] is None)

        # ------------------------------------------------ Claude account sign-in through the browser (stub CLI)
        code, s1 = creq(srv, "POST", "/api/v1/providers/claude/signin", ck, csrf, {})
        check("sign-in start returns the Claude sign-in link", code == 200 and s1["url"].startswith("https://claude.com/"))
        code, f1 = creq(srv, "POST", "/api/v1/providers/claude/signin/finish", ck, csrf, {"code": "bad-code-12345678"})
        check("a wrong code: not signed in, plain reason", code == 200 and f1["signed_in"] is False
              and "wasn't accepted" in f1["reason"])
        code, _ = creq(srv, "POST", "/api/v1/providers/claude/signin/finish", ck, csrf, {"code": "good-code-12345678"})
        check("finishing with no sign-in waiting is refused", code == 409)
        creq(srv, "POST", "/api/v1/providers/claude/signin", ck, csrf, {})
        code, f2 = creq(srv, "POST", "/api/v1/providers/claude/signin/finish", ck, csrf, {"code": "good-code-12345678"})
        check("the right code signs Claude in", code == 200 and f2["signed_in"] is True)
        code, p = creq(srv, "GET", "/api/v1/providers?refresh=true", ck)
        cl = next(x for x in p["providers"] if x["id"] == "claude")
        check("Claude ready, using the Claude account", cl["ready"] is True and cl["uses"] == "Claude account")
        code, t = creq(srv, "POST", "/api/v1/providers/test", ck, csrf, {"provider": "claude"})
        check("test with the Claude account passes", t.get("passed") is True)
        audit = (ROOT / "logs/serve_audit.jsonl").read_text()
        check("the sign-in code is in no log", "good-code-12345678" not in audit and "bad-code-12345678" not in audit)
        code, _ = creq(srv, "POST", "/api/v1/providers/claude/signout", ck, csrf, {})
        code, p = creq(srv, "GET", "/api/v1/providers?refresh=true", ck)
        check("sign out: Claude not signed in again", next(x for x in p["providers"] if x["id"] == "claude")["account"]["signed_in"] is False)
        r = org("call", "claude_signin_start")
        check("sign-in from the CLI is refused (run claude auth login)", r.returncode != 0)

        # ------------------------------------------------ D. pipe selector over HTTP == CLI
        code, _ = creq(srv, "POST", "/api/v1/providers/default", ck, csrf, {"pipe": "gemini"})
        check("console default -> gemini; CLI agrees", code == 200 and pipes()["default"] == "gemini")
        code, _ = creq(srv, "POST", "/api/v1/members/steward-ops/pipe", ck, csrf, {"pipe": "codex"})
        mm = {m["id"]: m for m in pipes()["members"]}
        check("console override steward-ops -> codex; CLI agrees", code == 200 and mm["steward-ops"]["pipe"] == "codex"
              and not mm["steward-ops"]["follows_default"])
        time.sleep(1.2)
        code, snap = creq(srv, "GET", "/api/v1/snapshot", ck)
        sm = {m["id"]: m for m in snap["members"]}
        check("snapshot shows the effective provider and the choice", sm["steward-ops"]["pipe"] == "codex"
              and sm["steward-ops"]["pipe_choice"] == "codex" and sm["sub-a"]["pipe"] == "gemini"
              and sm["sub-a"]["pipe_choice"] == "default" and snap["organism"]["default_pipe"] == "gemini")
        code, c = creq(srv, "GET", "/api/v1/connection?refresh=true", ck)
        check("pre-flight lists members per effective provider", "steward-ops" in c["agents"]["codex"]["members"]
              and "sub-a" in c["agents"]["gemini"]["members"] and c["agents"]["gemini"]["connected"] is False)
        code, _ = creq(srv, "POST", "/api/v1/members/nobody/pipe", ck, csrf, {"pipe": "codex"})
        check("unknown member refused", code == 404)
        code, _ = ts.jreq(srv, "POST", "/api/v1/members/steward-ops/pipe", tok=agent, body={"pipe": "claude"})
        check("an agent cannot change a member's provider", code == 403 and pipes()["members"][1]["pipe"] == "codex")
        code, _ = creq(srv, "POST", "/api/v1/members/all/pipe", ck, csrf, {"pipe": "default"})
        check("make all follow the default", code == 200 and all(m["follows_default"] for m in pipes()["members"]))
        creq(srv, "POST", "/api/v1/providers/default", ck, csrf, {"pipe": "claude"})
        ev = [json.loads(l) for l in (ROOT / ".organism/events.jsonl").read_text().splitlines() if l.strip()]
        check("changes are journaled (no values): default, member pipe, credential, access key",
              {"default_pipe", "pipe", "credential", "access_key"} <= {e.get("setting") for e in ev})

        # revoking a token ends its persisted sessions even across restarts
        ck3, _ = login(srv, reader)
        org("serve", "token", "revoke", "--name", "viewer")
        srv.close()
        srv = ts.Srv()
        check("a session from a revoked token stays signed out after a restart", creq(srv, "GET", "/api/v1/session", ck3)[0] == 401)
        sess = json.loads((ROOT / ".organism/serve_sessions.json").read_text())["sessions"]
        check("revoking removed that token's session records", len(sess) == 1)

        # the write-deny hook covers the sessions file
        hook = KIT / "core/hooks/refocus_hook.sh"
        inp = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(ROOT / ".organism/serve_sessions.json"),
                                                               "content": "{}"}})
        r = subprocess.run(["bash", str(hook)], input=inp, capture_output=True, text=True,
                           env=dict(ts.ENV, ORGANISM_MEMBER="steward-ops", ORGANISM_ROOT=str(ROOT)))
        check("member sessions may not write serve_sessions.json (hook)", '"deny"' in r.stdout)
    finally:
        srv.close()
        ts.ENV.pop("STUB_AUTH_FILE", None)
    print(f"test_console_round2.py: {ts.PASS} passed, {ts.FAIL} failed")
    return 1 if ts.FAIL else 0


def main() -> int:
    try:
        return run()
    finally:
        shutil.rmtree(ts.TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
