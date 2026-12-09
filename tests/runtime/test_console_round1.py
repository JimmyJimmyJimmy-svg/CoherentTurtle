#!/usr/bin/env python3
"""Console round 1 (owner test): the agent connection check, session outcomes in plain words (a watering without a
credential fails visibly with the reason and the next step; a working one reports its summary), durations in seconds,
renaming the organism from the console (owner only, not an agent tool), and readable wall summaries. The agent CLI
here is the stub, signed in or not through STUB_AUTH_FILE."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_serve as ts  # noqa: E402

KIT, ROOT, check, org = ts.KIT, ts.ROOT, ts.check, ts.org
sys.path.insert(0, str(KIT / "lib"))
import session_outcome  # noqa: E402


def classify_text(text: str, rc, pipe="claude") -> dict:
    f = ts.TMP / f"log-{time.time_ns()}.jsonl"
    f.write_text(text)
    return session_outcome.classify(f, rc, pipe)


def wait_usage(member: str, n: int, timeout=30) -> list:
    t = time.time()
    while time.time() - t < timeout:
        try:
            rows = [json.loads(l) for l in (ROOT / "logs/usage.jsonl").read_text().splitlines() if l.strip()]
        except OSError:
            rows = []
        rows = [r for r in rows if r.get("member") == member]
        if len(rows) >= n:
            return rows
        time.sleep(0.3)
    return []


def member_of(snap: dict, mid: str) -> dict:
    return next(m for m in snap["members"] if m["id"] == mid)


def run() -> int:
    # ---------------------------------------------------------------- classifier (no server)
    real_nocred = ('{"type":"assistant","message":{"model":"<synthetic>","content":[{"type":"text","text":"Not logged in '
                   '\\u00b7 Please run /login"}]},"error":"authentication_failed","is_api_error_message":true,'
                   '"api_error":"no_credential"}\n{"is_error":true,"num_turns":1,"subtype":"success",'
                   '"api_error":"no_credential","result":"Not logged in \\u00b7 Please run /login","type":"result"}\n')
    o = classify_text(real_nocred, 1)
    check("claude 'Not logged in' log -> no_credential, 'Claude is not connected', with a next step",
          o["kind"] == "no_credential" and o["text"] == "Claude is not connected" and "connect" in o["next"])
    check("rate limit text -> rate_limit", classify_text("API Error: 429 rate_limit_error\n", 1)["kind"] == "rate_limit")
    check("credit text -> credit", classify_text('{"type":"result","is_error":true,"result":"Credit balance is too low"}\n', 1)["kind"] == "credit")
    check("exit 127 -> not installed", classify_text("", 127)["kind"] == "not_installed")
    check("exit 143 with no error -> stopped", classify_text('{"type":"system","subtype":"init"}\n', 143)["kind"] == "stopped")
    check("unexplained exit 1 -> crash with the last line as detail",
          (lambda c: c["kind"] == "crash" and "boom" in c["detail"])(classify_text("Traceback...\nValueError: boom\n", 1)))
    ok = classify_text('{"type":"system","subtype":"init"}\n{"type":"result","result":"wrote the plan"}\n', 0)
    check("success -> ok with the agent's summary", ok["kind"] == "ok" and ok["detail"] == "wrote the plan")
    check("codex pipe names Codex", classify_text("401 Unauthorized\n", 1, "codex")["text"] == "Codex is not connected")

    # ---------------------------------------------------------------- organism + server
    subprocess.run(["organism", "init", str(ROOT), "--name", "round1", "--binder", "test round one"], check=True,
                   capture_output=True, env=dict(ts.ENV))
    r = org("speciate", "steward", "ops", "--binder", "run the ops")
    assert r.returncode == 0, r.stderr
    auth = ts.TMP / "stub_auth"
    auth.write_text("none")
    ts.ENV["STUB_AUTH_FILE"] = str(auth)
    owner = org("serve", "token", "create", "--name", "me", "--scope", "owner").stdout.strip()
    agent = org("serve", "token", "create", "--name", "steward-ops", "--scope", "agent").stdout.strip()
    srv = ts.Srv()
    try:
        code, c = ts.jreq(srv, "GET", "/api/v1/connection", tok=owner)
        cl = c.get("agents", {}).get("claude", {}) if code == 200 else {}
        check("connection: claude installed but not signed in", code == 200 and cl.get("installed") is True
              and cl.get("connected") is False and c.get("claude_ready") is False)
        check("connection: lists the swarms on the pipe and the .env path, never a value",
              "steward-ops" in cl.get("members", []) and c.get("env_file", "").endswith("/.env"))

        # a watering without a credential: fails, and says why
        code, j = ts.jreq(srv, "POST", "/api/v1/commands/water", tok=owner, body={"member": "steward-ops", "task": "go"})
        check("water (not signed in) is accepted and runs", code == 200 and j.get("ok") is not False)
        rows = wait_usage("steward-ops", 1)
        check("the session's outcome is recorded at exit: no_credential",
              rows and rows[-1].get("outcome", {}).get("kind") == "no_credential")
        time.sleep(1.0)
        code, snap = ts.jreq(srv, "GET", "/api/v1/snapshot", tok=owner)
        ls = member_of(snap, "steward-ops").get("last_session") or {}
        check("snapshot last_session carries the plain outcome + next step",
              ls.get("outcome", {}).get("text") == "Claude is not connected" and ls["outcome"].get("next"))
        check("a sub-second session reports its real seconds (not a minute)", ls.get("seconds") is not None and ls["seconds"] < 60)
        evs = [json.loads(l) for l in (ROOT / ".organism/events.jsonl").read_text().splitlines() if l.strip()]
        check("session_exited event carries the outcome kind",
              any(e.get("kind") == "session_exited" and e.get("outcome") == "no_credential" for e in evs))

        # older sessions (no outcome recorded) are classified from their log
        u = ROOT / "logs/usage.jsonl"
        lines = u.read_text().splitlines()
        last = json.loads(lines[-1])
        last.pop("outcome", None)
        u.write_text("\n".join(lines[:-1] + [json.dumps(last)]) + "\n")
        code, snap = ts.jreq(srv, "GET", "/api/v1/snapshot", tok=owner)
        ls = member_of(snap, "steward-ops").get("last_session") or {}
        check("a session recorded before outcomes existed is classified from its log",
              ls.get("outcome", {}).get("kind") == "no_credential")

        # sign in: cached answer until refresh; then a working session reports its summary
        auth.write_text("ok")
        code, c = ts.jreq(srv, "GET", "/api/v1/connection?refresh=true", tok=owner)
        check("connection refresh=true sees the sign-in", c["agents"]["claude"]["connected"] is True)
        code, j = ts.jreq(srv, "POST", "/api/v1/commands/water", tok=owner, body={"member": "steward-ops", "task": "go"})
        rows = wait_usage("steward-ops", 2)
        check("a working session's outcome is ok with the agent's summary",
              rows and rows[-1].get("outcome", {}).get("kind") == "ok" and rows[-1]["outcome"].get("detail") == "OK")
        check("the task the session was given is recorded with it", rows and rows[-1].get("task") == "go")
        # a running session is live, carries its task, and is never shown as the 'last' (ended) session
        r = org("water", "steward-ops", "--task", "a long job for the records", env={"STUB_SLEEP": "30", "ORGANISM_PULSE_SEC": "1"})
        time.sleep(2.0)
        code, snap = ts.jreq(srv, "GET", "/api/v1/snapshot", tok=owner)
        m = member_of(snap, "steward-ops")
        check("running session: live, with its task", m["session"]["live"] and m["session"].get("task") == "a long job for the records")
        ls = m.get("last_session") or {}
        check("running session is not reported as the last (ended) session",
              ls.get("ended_at") and ls.get("task") == "go" and ls.get("outcome", {}).get("kind") == "ok")
        org("stop", "steward-ops", "--from", "owner", "--grace", "1")
        wait_usage("steward-ops", 3)
        # an API key in .env counts as connected even when the CLI is not signed in
        auth.write_text("none")
        (ROOT / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-test-not-real-000\n")
        code, c = ts.jreq(srv, "GET", "/api/v1/connection?refresh=true", tok=owner)
        check("API key in .env -> connected (method api key), value not returned",
              c["agents"]["claude"]["connected"] is True and "sk-ant" not in json.dumps(c))
        (ROOT / ".env").write_text("")

        # rename
        code, j = ts.jreq(srv, "POST", "/api/v1/organism/rename", tok=owner, body={"name": "  Acme   swarms "})
        code2, snap = ts.jreq(srv, "GET", "/api/v1/snapshot", tok=owner)
        check("rename: owner renames, spaces tidied, snapshot shows it", code == 200 and j.get("name") == "Acme swarms"
              and snap["organism"]["name"] == "Acme swarms")
        check("rename: the registry and folders are untouched", (ROOT / "stewards/ops").is_dir()
              and json.loads((ROOT / ".organism/organism.json").read_text())["name"] == "Acme swarms")
        code, j = ts.jreq(srv, "POST", "/api/v1/organism/rename", tok=owner, body={"name": "   "})
        check("rename: an empty name is refused", code >= 400)
        code, j = ts.jreq(srv, "POST", "/api/v1/organism/rename", tok=owner, body={"name": "x" * 61})
        check("rename: over 60 characters refused", code >= 400)
        code, j = ts.jreq(srv, "POST", "/api/v1/organism/rename", tok=agent, body={"name": "pwned"})
        check("rename: an agent token cannot rename", code in (401, 403))
        code, j = ts.jreq(srv, "POST", "/mcp", tok=agent, body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [t["name"] for t in (j.get("result") or {}).get("tools", [])] if isinstance(j, dict) else []
        check("rename is not an agent (MCP) tool; agent_connection is a READ tool",
              names and "rename_organism" not in names and "agent_connection" in names)

        # readable wall summaries (nested answers, result fields)
        r = org("wall", "write", "--from", "steward-ops", "--to", "root", "--type", "REPORT", "--payload-json",
                json.dumps({"result": "the backup ran in 4 minutes", "id": "x1"}), "--cite", "F-CT-12: x",
                "--anti-binder", "a", "--why-rejected", "b", "--resurrection", "c")
        time.sleep(1.0)
        code, w = ts.jreq(srv, "GET", "/api/v1/walls?from=steward-ops&type=REPORT", tok=owner)
        rows = w.get("walls", []) if isinstance(w, dict) else []
        check("wall summary reads payload.result", any(x.get("summary") == "the backup ran in 4 minutes" for x in rows))
    finally:
        srv.close()
        ts.ENV.pop("STUB_AUTH_FILE", None)
    print(f"test_console_round1.py: {ts.PASS} passed, {ts.FAIL} failed")
    return 1 if ts.FAIL else 0


def main() -> int:
    try:
        return run()
    finally:
        shutil.rmtree(ts.TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
