#!/usr/bin/env python3
"""organism serve (console gateway): tokens and scopes, every READ route, snapshot == CLI snapshot, decide over HTTP
reaches the member's next run, proposals/confirm/reject/autopilot, MCP over HTTP and stdio (no owner-only tools),
SSE with tickets and resume, watcher events for hand-written walls, host/CORS/bind guards, no .env value or key on
any route, disposable index, the three surfaces generated from one registry, docs/console/openapi.json current."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="seedling-serve-test."))
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "STUB_")) and k != "WATERING_DOMAIN"}
ENV.update(PATH=f"{KIT}/tests/runtime/stub_bin:{KIT}/bin:{os.environ.get('PATH', '')}", ORGANISM_MIN_FREE_MB="1",
           GIT_CONFIG_NOSYSTEM="1", ORGANISM_SERVE_POLL_SEC="0.3")
ROOT = TMP / "org"
PASS = FAIL = 0
SECRETS = ["sk_test_serve_secret_value_9876", "ghp_fake_token_value_abcdef123456"]


def check(desc, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {desc}")
    else:
        FAIL += 1
        print(f"  FAIL {desc}")


def org(*args, env=None, inp=None, check_rc=None):
    e = dict(ENV, ORGANISM_ROOT=str(ROOT), **(env or {}))
    r = subprocess.run(["organism", *args], capture_output=True, text=True, env=e, cwd=str(ROOT), input=inp,
                       timeout=120)
    return r


class Srv:
    def __init__(self, extra=()):
        e = dict(ENV, ORGANISM_ROOT=str(ROOT))
        self.p = subprocess.Popen(["organism", "serve", "--port", "0", *extra], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, env=e, cwd=str(ROOT))
        line = self.p.stdout.readline()
        self.port = int(line.split("127.0.0.1:")[1].split()[0])
        self.base = f"http://127.0.0.1:{self.port}"

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()


def req(srv, method, path, tok=None, body=None, headers=None):
    h = dict(headers or {})
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(srv.base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            raw = resp.read().decode()
            return resp.status, raw, dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers)


def jreq(*a, **k):
    code, raw, _ = req(*a, **k)
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, raw


def main() -> int:
    try:
        return run()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


def run() -> int:
    r = subprocess.run(["organism", "init", str(ROOT), "--name", "serveorg", "--binder", "Test gateway."],
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    org("speciate", "steward", "ops", "--binder", "Keep ops working.")
    org("speciate", "subroot", "sub-billing", "--parent", "steward-ops", "--binder", "Invoices out on time.")
    org("speciate", "subroot", "sub-support", "--parent", "steward-ops", "--binder", "Support answered.")
    with open(ROOT / ".env", "a") as fh:
        fh.write(f"\nSTRIPE_SECRET_KEY={SECRETS[0]}\nGITHUB_TOKEN=\"{SECRETS[1]}\"\n")
    key = (ROOT / ".organism" / "urgent_hmac.key").read_text().strip()
    secret_vals = SECRETS + [key]
    # plant secrets where members might leak them: a wall payload, HANDOFF, CANON, a log, an artifact name/content
    ab = ["--cite", "F-CT-12", "--anti-binder", "a", "--why-rejected", "b", "--resurrection", "c"]
    org("wall", "write", "--from", "sub-billing", "--to", "steward-ops", "--type", "NOTE", "--message",
        f"the key is {SECRETS[0]}", *ab)
    hp = ROOT / "stewards/ops/sub-roots/sub-billing/.swarms/HANDOFF.md"
    hp.write_text(hp.read_text() + f"\nnote: token {SECRETS[1]}\n")
    cp = ROOT / "stewards/ops/CANON.md"
    cp.write_text(cp.read_text() + f"\n- key {key}\n")
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs/sub-billing-2026-01-01T00-00-00Z.jsonl").write_text(json.dumps(
        {"type": "assistant", "message": {"content": [{"type": "text", "text": f"I found {SECRETS[0]} in env"}]}}) + "\n")
    (ROOT / "stewards/ops/outputs/report.md").write_text("all good\n")
    (ROOT / "stewards/ops/outputs/leak.txt").write_text(f"oops {SECRETS[1]}\n")
    payload = {"question": "Ship the March invoices now?", "context": {"background": "totals checked twice"},
               "options": [{"id": "now", "label": "Ship now", "recommended": True}, {"id": "wait", "label": "Wait"}],
               "input_type": "single-select", "urgency": "critical", "recommendation": "now"}
    org("wall", "write", "--from", "sub-billing", "--to", "owner", "--type", "OWNER_ADJUDICATION", "--payload-json",
        json.dumps(payload), *ab)
    org("wall", "write", "--from", "steward-ops", "--to", "owner", "--type", "REPORT", "--message", "weekly report", *ab)
    adj = sorted((ROOT / "walls/sub-billing-to-owner").glob("*_OWNER_ADJUDICATION.json"))[0]
    adj_rel = str(adj.relative_to(ROOT))

    # ---------------------------------------------------------------- guards before start
    check("serve refuses without tokens", org("serve", "--port", "0").returncode == 2)
    owner = org("serve", "token", "create", "--name", "me", "--scope", "owner").stdout.strip()
    agent = org("serve", "token", "create", "--name", "bot", "--scope", "agent").stdout.strip()
    magent = org("serve", "token", "create", "--name", "sub-billing", "--scope", "agent").stdout.strip()
    ro = org("serve", "token", "create", "--name", "viewer", "--scope", "read").stdout.strip()
    old = org("serve", "token", "create", "--name", "old", "--scope", "owner").stdout.strip()
    check("tokens created", all(t.startswith("sdl_") for t in (owner, agent, ro, old)))
    check("token file holds hashes only", owner not in (ROOT / ".organism/serve_tokens.json").read_text())
    check("token file is mode 600", oct((ROOT / ".organism/serve_tokens.json").stat().st_mode & 0o777) == "0o600")
    check("duplicate token name refused", org("serve", "token", "create", "--name", "me").returncode != 0)
    check("non-loopback bind refused", org("serve", "--host", "0.0.0.0", "--port", "0").returncode == 2)
    org("serve", "token", "revoke", "--name", "old")

    s = Srv(["--cors-origin", "http://localhost:3000"])
    try:
        # ------------------------------------------------------------ auth + scopes
        check("health without auth", jreq(s, "GET", "/api/v1/health")[0] == 200)
        check("openapi without auth", jreq(s, "GET", "/openapi.json")[1].get("openapi") == "3.1.0")
        check("snapshot needs auth", jreq(s, "GET", "/api/v1/snapshot")[0] == 401)
        check("bad token refused", jreq(s, "GET", "/api/v1/snapshot", tok="sdl_o_nope")[0] == 401)
        check("revoked token refused", jreq(s, "GET", "/api/v1/snapshot", tok=old)[0] == 401)
        check("wrong Host refused (DNS rebinding)",
              jreq(s, "GET", "/api/v1/snapshot", tok=owner, headers={"Host": "evil.example:80"})[0] == 421)
        _, _, h = req(s, "GET", "/api/v1/snapshot", tok=ro, headers={"Origin": "http://localhost:3000"})
        check("CORS for the allowed origin", h.get("Access-Control-Allow-Origin") == "http://localhost:3000")
        _, _, h = req(s, "GET", "/api/v1/snapshot", tok=ro, headers={"Origin": "http://evil.example"})
        check("no CORS for other origins", "Access-Control-Allow-Origin" not in h)

        # ------------------------------------------------------------ every READ route answers
        reads = ["/api/v1/snapshot", "/api/v1/members/sub-billing", "/api/v1/members/root",
                 "/api/v1/members/sub-billing/handoff", "/api/v1/members/steward-ops/canon",
                 "/api/v1/members/sub-billing/log", "/api/v1/members/steward-ops/artifacts",
                 "/api/v1/members/steward-ops/artifact?path=stewards/ops/outputs/report.md",
                 "/api/v1/walls", "/api/v1/walls?to=owner&status=PENDING", f"/api/v1/wall?path={adj_rel}",
                 "/api/v1/decisions", "/api/v1/events?since=-1&limit=1000", "/api/v1/surprises",
                 "/api/v1/patches", "/api/v1/usage", "/api/v1/actions", "/api/v1/doctor", "/api/v1/commands"]
        bodies = []
        for path in reads:
            code, raw, _ = req(s, "GET", path, tok=ro)
            bodies.append(raw)
            check(f"GET {path.split('?')[0]} -> 200", code == 200)
        code, snap = jreq(s, "GET", "/api/v1/snapshot", tok=ro)
        cli = json.loads(org("snapshot").stdout)
        strip = lambda ms: [{k: m[k] for k in ("id", "kind", "level", "parent", "status", "signals", "walls")} for m in ms]
        check("API snapshot members == CLI snapshot members", strip(snap["members"]) == strip(cli["members"]))
        check("snapshot owner inbox: 1 decision + 1 fyi", snap["owner"]["decisions"] == 1 and snap["owner"]["fyi"] == 1)
        check("gold signal on the asking member",
              next(m for m in snap["members"] if m["id"] == "sub-billing")["signals"]["owner_waiting"])
        check("no absolute paths in the snapshot", str(ROOT) not in json.dumps(snap))
        code, inbox = jreq(s, "GET", "/api/v1/decisions", tok=ro)
        check("decision lane has the critical adjudication",
              inbox["decisions"][0]["path"] == adj_rel and inbox["decisions"][0]["urgency"] == "critical")
        check("fyi lane has the report", inbox["fyi"][0]["type"] == "REPORT")
        check("artifact leaking a secret refused (403)", jreq(
            s, "GET", "/api/v1/members/steward-ops/artifact?path=stewards/ops/outputs/leak.txt", tok=owner)[0] == 403)
        for bad in (".env", ".organism/urgent_hmac.key", ".organism/serve_tokens.json", "../etc/passwd"):
            c, _ = jreq(s, "GET", f"/api/v1/members/root/artifact?path={bad}", tok=owner)
            check(f"artifact {bad} refused", c in (400, 403, 404))
        check("wall path traversal refused", jreq(s, "GET", "/api/v1/wall?path=walls/../.env", tok=owner)[0] == 400)

        # ------------------------------------------------------------ changes: scopes, proposals, decide
        check("read token cannot ACT", jreq(s, "POST", "/api/v1/commands/wind_down", tok=ro,
                                            body={"member": "sub-billing"})[0] == 403)
        check("agent cannot decide", jreq(s, "POST", "/api/v1/decisions/decide", tok=agent,
                                          body={"path": adj_rel, "option": ["now"]})[0] == 403)
        check("read cannot decide", jreq(s, "POST", "/api/v1/decisions/decide", tok=ro,
                                         body={"path": adj_rel, "option": ["now"]})[0] == 403)
        wbody = {"to": "sub-support", "type": "REQUEST", "message": "please check ticket 7", "anti_binder": "a",
                 "why_rejected": "b", "resurrection": "c"}
        check("agent token not named after a member cannot write walls",
              jreq(s, "POST", "/api/v1/commands/write_wall", tok=agent, body=wbody)[0] == 403)
        check("member-named agent token cannot write as the owner", jreq(
            s, "POST", "/api/v1/commands/write_wall", tok=magent, body=dict(wbody, **{"from": "owner"}))[0] == 403)
        c, res = jreq(s, "POST", "/api/v1/commands/write_wall", tok=magent, body=wbody)
        check("agent ACT becomes a proposal", c == 200 and res.get("status") == "confirmation_required")
        aid, sha = res.get("action_id"), res.get("command_sha")
        check("proposal listed", any(a["id"] == aid for a in jreq(s, "GET", "/api/v1/actions", tok=ro)[1]["actions"]))
        check("nothing written before confirmation", not (ROOT / "walls/sub-billing-to-sub-support").exists()
              or not list((ROOT / "walls/sub-billing-to-sub-support").glob("*_REQUEST.json")))
        check("agent cannot confirm", jreq(s, "POST", f"/api/v1/actions/{aid}/confirm", tok=agent)[0] == 403)
        check("confirm without command_sha refused", jreq(s, "POST", f"/api/v1/actions/{aid}/confirm", tok=owner)[0] == 400)
        af = ROOT / ".organism/run/actions" / f"{aid}.json"
        orig = af.read_text()
        tampered = json.loads(orig)
        tampered["args"]["to"] = "sub-billing"
        af.write_text(json.dumps(tampered))
        check("action changed after it was shown: confirm refused", jreq(
            s, "POST", f"/api/v1/actions/{aid}/confirm", tok=owner, body={"command_sha": sha})[0] == 409)
        af.write_text(orig)
        c, res = jreq(s, "POST", f"/api/v1/actions/{aid}/confirm", tok=owner, body={"command_sha": sha})
        check("owner confirms -> runs", c == 200 and res.get("status") == "CONFIRMED")
        w = list((ROOT / "walls/sub-billing-to-sub-support").glob("*_REQUEST.json"))
        check("confirmed wall written under the member's own name", len(w) == 1)
        if w:
            wj = json.loads(w[0].read_text())
            check("wall history records the console path", wj["history"][0].get("via", "").startswith("concierge+confirmed"))
        check("confirm twice refused", jreq(s, "POST", f"/api/v1/actions/{aid}/confirm", tok=owner,
                                            body={"command_sha": sha})[0] == 409)
        c, res = jreq(s, "POST", "/api/v1/commands/stop", tok=agent, body={"member": "sub-support"})
        check("agent HEAVY is a proposal", res.get("status") == "confirmation_required")
        c, res2 = jreq(s, "POST", f"/api/v1/actions/{res['action_id']}/reject", tok=owner)
        check("owner rejects", res2.get("status") == "REJECTED")
        check("agent cannot set autopilot", jreq(s, "POST", "/api/v1/settings/autopilot", tok=agent,
                                                 body={"act": True})[0] == 403)
        jreq(s, "POST", "/api/v1/settings/autopilot", tok=owner, body={"act": True})
        c, res = jreq(s, "POST", "/api/v1/commands/file_surprise", tok=agent, body={
            "direction": "supplier changed API", "urgency": "routine", "anti_binder": "ignore"})
        check("autopilot: agent ACT runs", res.get("ok") is True)
        c, res = jreq(s, "POST", "/api/v1/commands/stop", tok=agent, body={"member": "sub-support"})
        check("autopilot never covers HEAVY", res.get("status") == "confirmation_required")
        jreq(s, "POST", "/api/v1/settings/autopilot", tok=owner, body={"act": False})
        check("bad params refused", jreq(s, "POST", "/api/v1/commands/water", tok=owner,
                                         body={"member": "Bad Id!", "task": "x"})[0] == 400)
        check("unknown params refused", jreq(s, "POST", "/api/v1/commands/water", tok=owner,
                                             body={"member": "sub-billing", "task": "x", "evil": 1})[0] == 400)
        c, res = jreq(s, "POST", "/api/v1/decisions/decide", tok=owner, body={"path": adj_rel, "option": ["zzz"]})
        check("decide with an unknown option fails cleanly", c == 422 and res.get("ok") is False)
        c, res = jreq(s, "POST", "/api/v1/decisions/decide", tok=owner,
                      body={"path": adj_rel, "option": ["now"], "notes": "go ahead"})
        check("owner decides over HTTP", c == 200 and res.get("ok") is True)
        req_w = json.loads(adj.read_text())
        check("request DECIDED via console", req_w["status"] == "DECIDED" and req_w["history"][-1].get("via") == "console")
        resp = sorted((ROOT / "walls/owner-to-sub-billing").glob("*_OWNER_ADJUDICATION_RESPONSE.json"))
        check("OWNER_ADJUDICATION_RESPONSE written", len(resp) == 1)
        if resp:
            rj = json.loads(resp[0].read_text())
            check("response: decision, by owner, via console", rj["payload"]["response"]["decision"] == "now"
                  and rj["payload"]["response"]["decided_by"] == "owner" and rj["payload"]["response"]["via"] == "console")
        inbox_log = TMP / "inbox.txt"
        r = org("water", "sub-billing", "--task", "act on your inbox", "--wait", env={"STUB_INBOX_LOG": str(inbox_log)})
        seen = inbox_log.read_text() if inbox_log.exists() else ""
        check("the member's next run sees the decision", '"decision":"now"' in seen and "go ahead" in seen)
        audit = (ROOT / "logs/serve_audit.jsonl").read_text()
        check("gateway audit names the token", '"token": "me"' in audit and '"verb": "decide"' in audit)
        check("audit never holds token values", owner not in audit and agent not in audit)

        # ------------------------------------------------------------ MCP over HTTP
        def mcp(method, params=None, tok=agent, i=1):
            return jreq(s, "POST", "/mcp", tok=tok, body={"jsonrpc": "2.0", "id": i, "method": method,
                                                          "params": params or {}})[1]
        init = mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
        check("mcp initialize", init["result"]["protocolVersion"] == "2025-06-18")
        names = {t["name"] for t in mcp("tools/list")["result"]["tools"]}
        check("mcp has READ/ACT/HEAVY tools", {"organism_status", "water", "stop"} <= names)
        check("mcp has no owner-only tool", not names & {"decide", "confirm_action", "reject_action", "set_autopilot"})
        r = mcp("tools/call", {"name": "decide", "arguments": {"path": adj_rel, "option": ["now"]}}, tok=owner)
        check("mcp decide refused even with the owner token", r["result"]["isError"] is True)
        r = mcp("tools/call", {"name": "water", "arguments": {"member": "sub-billing", "task": "x"}}, tok=owner)
        check("mcp ACT with the owner token is still a proposal", "confirmation_required" in r["result"]["content"][0]["text"])
        wb = {"to": "sub-support", "type": "NOTE", "message": "owner via mcp", "anti_binder": "a", "why_rejected": "b",
              "resurrection": "c"}
        r = mcp("tools/call", {"name": "write_wall", "arguments": wb}, tok=owner)
        check("mcp write_wall with the owner token is a proposal (not refused)",
              "confirmation_required" in r["result"]["content"][0]["text"])
        r = mcp("tools/call", {"name": "write_wall", "arguments": wb}, tok=agent)
        check("mcp write_wall with a non-member agent token is refused", r["result"]["isError"] is True)
        r = mcp("tools/call", {"name": "write_wall", "arguments": dict(wb, **{"from": "owner"})}, tok=magent)
        check("mcp write_wall: member-named token cannot write as owner", r["result"]["isError"] is True)
        r = mcp("tools/call", {"name": "organism_status", "arguments": {}})
        check("mcp READ tool works", '"members"' in r["result"]["content"][0]["text"])
        code, _, _ = req(s, "POST", "/mcp", tok=agent, body={"jsonrpc": "2.0", "method": "notifications/initialized"})
        check("mcp notification -> 202", code == 202)

        # ------------------------------------------------------------ SSE
        c, t = jreq(s, "POST", "/api/v1/stream-ticket", tok=ro)
        ticket = t["ticket"]
        got, ids = [], []
        def listen():
            try:
                with urllib.request.urlopen(f"{s.base}/api/v1/events/stream?ticket={ticket}", timeout=10) as resp:
                    for raw in resp:
                        line = raw.decode().rstrip("\n")
                        if line.startswith("id: "):
                            ids.append(int(line[4:]))
                        got.append(line)
                        if "WATCH_ME" in line:
                            return
            except Exception:
                pass
        th = threading.Thread(target=listen, daemon=True)
        th.start()
        time.sleep(1)
        org("wall", "write", "--from", "steward-ops", "--to", "sub-support", "--type", "WATCH_ME", "--message", "x", *ab)
        th.join(10)
        check("SSE delivers a new wall event", any("event: wall_written" in l for l in got) and any("WATCH_ME" in l for l in got))
        check("SSE ticket is single-use", req(s, "GET", f"/api/v1/events/stream?ticket={ticket}")[0] == 401)
        check("SSE needs auth", req(s, "GET", "/api/v1/events/stream")[0] == 401)
        # resume with Last-Event-ID: the event right after a known id comes back first
        evs = jreq(s, "GET", "/api/v1/events?since=-1&limit=2000", tok=ro)[1]["events"]
        pivot = evs[-3]["id"]
        lines = []
        def resume():
            rq = urllib.request.Request(f"{s.base}/api/v1/events/stream",
                                        headers={"Authorization": f"Bearer {ro}", "Last-Event-ID": str(pivot)})
            try:
                with urllib.request.urlopen(rq, timeout=5) as resp:
                    for raw in resp:
                        lines.append(raw.decode().rstrip("\n"))
                        if sum(1 for l in lines if l.startswith("id: ")) >= 2:
                            return
            except Exception:
                pass
        th = threading.Thread(target=resume, daemon=True)
        th.start()
        th.join(6)
        got_ids = [int(l[4:]) for l in lines if l.startswith("id: ")]
        check("SSE resumes after Last-Event-ID", got_ids[:2] == [evs[-2]["id"], evs[-1]["id"]])

        # ------------------------------------------------------------ watcher: changes made outside the kit
        hand = ROOT / "walls/steward-ops-to-sub-billing/2026-12-08T00-00-00Z_HANDMADE.json"
        hand.write_text(json.dumps({"id": "x", "source": "steward-ops", "target": "sub-billing", "type": "HANDMADE",
                                    "status": "PENDING", "created_at": "2026-12-08T00:00:00Z", "payload": {},
                                    "citations": ["F-CT-12"], "anti_binder": {"statement": "a", "why_rejected": "b",
                                                                              "resurrection_condition": "c"}}))
        found = False
        for _ in range(30):
            time.sleep(0.3)
            evs = jreq(s, "GET", "/api/v1/events?kind=wall_written&limit=50", tok=ro)[1]["events"]
            if any(e.get("path", "").endswith("HANDMADE.json") and e.get("via") == "watcher" for e in evs):
                found = True
                break
        check("watcher journals a hand-written wall", found)
        n_kit = sum(1 for e in jreq(s, "GET", "/api/v1/events?kind=wall_written&limit=2000", tok=ro)[1]["events"]
                    if "WATCH_ME" in e.get("path", ""))
        check("no duplicate event for a kit-written wall", n_kit == 1)

        # ------------------------------------------------------------ check findings 2026-12-08
        org("wall", "write", "--from", "sub-billing", "--to", "owner", "--type", "OWNER_ADJUDICATION", "--payload-json",
            json.dumps(payload), *ab)
        adj2 = sorted((ROOT / "walls/sub-billing-to-owner").glob("*_OWNER_ADJUDICATION*.json"))[-1]
        adj2_rel = str(adj2.relative_to(ROOT))
        acts = ROOT / ".organism/run/actions"
        forged = {"id": "20261208T180000Z-deadbeef", "verb": "decide", "tier": "ACT",
                  "args": {"path": adj2_rel, "option": ["now"]},
                  "command": "organism wall ack walls/x/y.json --status ACCEPTED", "status": "PROPOSED",
                  "proposed_by": "agent:bot", "via": "mcp", "proposed_ts": time.time()}
        (acts / "20261208T180000Z-deadbeef.json").write_text(json.dumps(forged))
        listed = [a for a in jreq(s, "GET", "/api/v1/actions", tok=owner)[1]["actions"] if a["id"] == forged["id"]]
        check("forged action: stored command text is not shown", listed and listed[0]["command"] is None
              and "invalid" in listed[0])
        c, _ = jreq(s, "POST", f"/api/v1/actions/{forged['id']}/confirm", tok=owner, body={"command_sha": "0" * 16})
        check("forged owner-only action cannot be confirmed", c == 409)
        check("the request was not decided", json.loads(adj2.read_text())["status"] == "PENDING")
        forged2 = dict(forged, id="20261208T180001Z-deadbeef", verb="wind_down", tier="HEAVY",
                       args={"member": "sub-support"})
        (acts / "20261208T180001Z-deadbeef.json").write_text(json.dumps(forged2))
        check("tier mismatch refused", jreq(s, "POST", f"/api/v1/actions/{forged2['id']}/confirm", tok=owner,
                                            body={"command_sha": "0" * 16})[0] == 409)
        forged3 = dict(forged, id="20261208T180002Z-deadbeef", verb="wind_down", tier="ACT",
                       args={"member": "sub-support"}, command="organism echo harmless")
        (acts / "20261208T180002Z-deadbeef.json").write_text(json.dumps(forged3))
        listed = [a for a in jreq(s, "GET", "/api/v1/actions", tok=owner)[1]["actions"] if a["id"] == forged3["id"]]
        check("shown command rebuilt from verb + args", listed and listed[0]["command"].startswith(
            "organism urgent send sub-support"))
        jreq(s, "POST", f"/api/v1/actions/{forged3['id']}/reject", tok=owner)
        # N1/N1b/N1c: bundles are member code; the console never applies them
        check("patch_apply is not a gateway verb", jreq(s, "POST", "/api/v1/commands/patch_apply", tok=owner,
                                                        body={"path": "patches/a-to-b/x"})[0] == 404)
        time.sleep(1)
        # m4: browser sign-in state under a harmless name
        (ROOT / "stewards/ops/outputs/auth").mkdir(parents=True, exist_ok=True)
        (ROOT / "stewards/ops/outputs/auth/owner.json").write_text(json.dumps(
            {"cookies": [{"name": "sid", "value": "abc"}], "origins": [{"origin": "https://x.example"}]}))
        (ROOT / "stewards/ops/outputs/report.json").write_text(json.dumps({"type": "service_account",
                                                                           "private_key": "-----BEGIN PRIVATE KEY-----"}))
        for f in ("auth/owner.json", "report.json"):
            check(f"credential-looking {f} refused", jreq(
                s, "GET", f"/api/v1/members/steward-ops/artifact?path=stewards/ops/outputs/{f}", tok=ro)[0] == 403)
        names = json.dumps(jreq(s, "GET", "/api/v1/members/steward-ops/artifacts", tok=ro)[1])
        check("credential-looking files not listed", "owner.json" not in names and "report.json" not in names)
        c, r = jreq(s, "GET", "/api/v1/events?since=999999999", tok=ro)
        check("stale since says reset", r.get("reset") is True)
        rq = urllib.request.Request(f"{s.base}/api/v1/events/stream", headers={"Authorization": f"Bearer {ro}",
                                                                               "Last-Event-ID": "999999999"})
        first = []
        with urllib.request.urlopen(rq, timeout=5) as resp:
            for raw in resp:
                first.append(raw.decode())
                if "event: reset" in raw.decode() or len(first) > 6:
                    break
        check("stream with a stale id sends a reset event", any("event: reset" in l for l in first))
        c, r = jreq(s, "POST", "/api/v1/commands/ack_wall", tok=owner, body={"path": adj2_rel, "status": "COMPLETED"})
        check("ack_wall cannot close an owner decision", r.get("ok") is False
              and json.loads(adj2.read_text())["status"] == "PENDING")
        check("limit 0 refused", jreq(s, "GET", "/api/v1/events?limit=0", tok=ro)[0] == 400)
        check("negative limit refused", jreq(s, "GET", "/api/v1/walls?limit=-5", tok=ro)[0] == 400)
        c, r = jreq(s, "GET", "/api/v1/events?since=999999999", tok=ro)
        check("since past the end returns nothing", c == 200 and r["events"] == [])
        check("bad usage since refused", jreq(s, "GET", "/api/v1/usage?since=garbage", tok=ro)[0] == 400)
        import socket
        sk = socket.create_connection(("127.0.0.1", s.port), timeout=5)
        sk.sendall(f"POST /api/v1/commands/usage HTTP/1.1\r\nHost: 127.0.0.1:{s.port}\r\nAuthorization: Bearer "
                   f"{owner}\r\nContent-Length: -1\r\n\r\n".encode())
        check("negative Content-Length answered with 400", b" 400 " in sk.recv(200))
        sk.close()
        import importlib
        sys.path.insert(0, str(KIT / "core" / "serve"))
        index = importlib.import_module("index")
        ix = index.Index(ROOT, TMP / "probe.sqlite")
        check("idle organism: polls report no change (no snapshot_changed churn)",
              [ix.refresh(emit=False) for _ in range(3)] == [False, False, False])
        tmp_tok = org("serve", "token", "create", "--name", "short", "--scope", "read").stdout.strip()
        lines2, done = [], threading.Event()
        def revoked_stream():
            rq = urllib.request.Request(f"{s.base}/api/v1/events/stream", headers={"Authorization": f"Bearer {tmp_tok}"})
            try:
                with urllib.request.urlopen(rq, timeout=15) as resp:
                    for raw in resp:
                        lines2.append(raw.decode())
            except Exception:
                pass
            done.set()
        th = threading.Thread(target=revoked_stream, daemon=True)
        th.start()
        time.sleep(1)
        org("serve", "token", "revoke", "--name", "short")
        check("revoking a token closes its open stream", done.wait(6))

        # ------------------------------------------------------------ no secret on any route
        more = [req(s, "GET", p, tok=owner)[1] for p in reads]
        more.append(json.dumps(mcp("tools/call", {"name": "log_summary", "arguments": {"member": "sub-billing"}})))
        more.append(json.dumps(mcp("tools/call", {"name": "read_handoff", "arguments": {"member": "sub-billing"}})))
        more.append(req(s, "GET", "/api/v1/events?since=-1&limit=2000", tok=owner)[1])
        blob = "\n".join(bodies + more)
        check("no .env value or signing key in any response", not any(v in blob for v in secret_vals))
        check("planted secrets show as [redacted]", blob.count("[redacted]") >= 3)
    finally:
        s.close()

    # ---------------------------------------------------------------- MCP stdio
    msgs = "\n".join(json.dumps(m) for m in [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "decide", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "stop", "arguments": {"member": "sub-support"}}},
    ]) + "\n"
    out = [json.loads(l) for l in org("mcp", inp=msgs).stdout.splitlines() if l.strip()]
    check("mcp stdio answers every request (not the notification)", [o["id"] for o in out] == [1, 2, 3, 4])
    stdio_names = {t["name"] for t in out[1]["result"]["tools"]}
    check("mcp stdio: no owner-only tools", "decide" not in stdio_names and "organism_status" in stdio_names)
    check("mcp stdio: decide is not callable", out[2]["result"]["isError"] is True)
    check("mcp stdio: HEAVY is a proposal", "confirmation_required" in out[3]["result"]["content"][0]["text"])

    # ---------------------------------------------------------------- one registry, three surfaces; docs current
    sys.path.insert(0, str(KIT / "core" / "serve"))
    import commands
    import server
    verbs = set(commands.VERBS)
    cli = {l.split()[1] for l in org("call", "--list").stdout.splitlines() if l.strip()}
    ops = {op["operationId"] for p in server.openapi()["paths"].values() for op in p.values()}
    import mcp as mcpmod
    tools = {t["name"] for t in mcpmod.tools()}
    owner_only = {n for n, v in commands.VERBS.items() if v["tier"] == commands.OWNER_ONLY}
    check("every verb on the CLI", verbs == cli)
    check("every verb in the HTTP API", verbs <= ops)
    check("every non-owner verb is an MCP tool, owner-only ones are not", tools == verbs - owner_only)
    doc = KIT / "docs" / "console" / "openapi.json"
    check("docs/console/openapi.json is current (regenerate: organism serve openapi)",
          doc.exists() and json.loads(doc.read_text()) == server.openapi())

    # ---------------------------------------------------------------- disposable index
    s2 = Srv()
    try:
        before = jreq(s2, "GET", "/api/v1/snapshot", tok=ro)[1]
    finally:
        s2.close()
    (ROOT / ".organism/run/index.sqlite").write_text("this is not a database")
    s3 = Srv()
    try:
        after = jreq(s3, "GET", "/api/v1/snapshot", tok=ro)[1]
    finally:
        s3.close()
    check("index corrupted -> rebuilt from files, identical snapshot",
          strip(before["members"]) == strip(after["members"]) and before["walls"] == after["walls"])
    print(f"test_serve.py: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
