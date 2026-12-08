#!/usr/bin/env python3
"""organism serve — the console gateway: HTTP API, event stream and MCP for one organism. Local by default.

  organism serve [--port 7420] [--host 127.0.0.1] [--cors-origin URL ...] [--public-host HOST ...] [--allow-remote]
  organism serve token create --name NAME --scope owner|agent|read      prints the token ONCE (only its hash is kept)
  organism serve token list | revoke --name NAME
  organism serve openapi                                                  print the OpenAPI document (generated)

The gateway is a lens plus an actuator: it reads the organism's own files (through a disposable SQLite index,
core/serve/index.py) and every change runs the same `organism` command the CLI runs (core/serve/commands.py).
It keeps no state of its own besides hashed tokens (.organism/serve_tokens.json) and its audit log
(logs/serve_audit.jsonl).

Security: binds to loopback unless --allow-remote (put your own TLS reverse proxy in front); every /api route needs
`Authorization: Bearer <token>`; requests whose Host header is not this server (or a --public-host) are refused
(DNS rebinding); CORS only for --cors-origin origins; every response is scrubbed of .env values and the URGENT key.
Token scopes: owner (everything, including decide), agent (READ; ACT/HEAVY become proposals), read (READ only).
The event stream (GET /api/v1/events/stream, Server-Sent Events) takes the bearer header, or a single-use ticket
from POST /api/v1/stream-ticket as ?ticket= (browsers' EventSource cannot send headers).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import commands  # noqa: E402
from commands import oc, events  # noqa: E402
import mcp  # noqa: E402

DEFAULT_PORT = 7420
MAX_BODY = 1_000_000
MAX_STREAMS = 16
SCOPES = ("owner", "agent", "read")
TICKET_TTL = 60


# ------------------------------------------------------------------ tokens
def _tok_file(root: Path) -> Path:
    return root / ".organism" / "serve_tokens.json"


def load_tokens(root: Path) -> list[dict]:
    try:
        d = json.loads(_tok_file(root).read_text())
        return d.get("tokens", []) if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def save_tokens(root: Path, toks: list[dict]) -> None:
    f = _tok_file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.tmp.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps({"tokens": toks}, indent=2) + "\n")
    os.replace(tmp, f)


def _h(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def create_token(root: Path, name: str, scope: str) -> str:
    if scope not in SCOPES:
        oc.die(f"--scope must be one of {', '.join(SCOPES)}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", name or ""):
        oc.die("--name: letters, digits, . _ - (max 48)")
    toks = load_tokens(root)
    if any(t["name"] == name and not t.get("revoked_at") for t in toks):
        oc.die(f"a token named '{name}' exists; revoke it first")
    tok = f"sdl_{scope[0]}_" + secrets.token_urlsafe(32)
    toks.append({"name": name, "scope": scope, "sha256": _h(tok), "created_at": oc.utc_now(), "revoked_at": None})
    save_tokens(root, toks)
    return tok


def check_token(root: Path, tok: str) -> dict | None:
    if not tok:
        return None
    h = _h(tok)
    for t in load_tokens(root):
        if not t.get("revoked_at") and hmac.compare_digest(t.get("sha256", ""), h):
            return t
    return None


def token_active(root: Path, tok: dict) -> bool:
    """A token (record) is still valid: not revoked since the request or stream began."""
    return any(t.get("sha256") == tok.get("sha256") and not t.get("revoked_at") for t in load_tokens(root))


# ------------------------------------------------------------------ OpenAPI (generated from the registry)
def _schema_for(p: dict) -> dict:
    s: dict = {"type": p["type"]}
    if p["type"] == "array":
        s["items"] = {"type": p["items"]}
    for k in ("enum", "pattern", "maxLength", "default"):
        if p.get(k) is not None:
            s[k] = p[k]
    return s


def openapi() -> dict:
    paths: dict = {}
    sec = [{"bearer": []}]
    err = {"description": "error", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}
    for v in commands.VERBS.values():
        method, path = (v["http"] or ("POST", f"/api/v1/commands/{v['name']}"))
        pnames = re.findall(r"{(\w+)}", path)
        op = {"operationId": v["name"], "summary": v["summary"], "tags": [v["tier"]], "x-tier": v["tier"],
              "x-mcp-tool": v["tier"] != commands.OWNER_ONLY, "security": sec,
              "responses": {"200": {"description": "result", "content": {"application/json": {
                  "schema": {"$ref": f"#/components/schemas/{_resp_schema(v)}"}}}},
                  "400": err, "401": err, "403": err, "404": err}}
        params = [{"name": n, "in": "path", "required": True, "schema": {"type": "string"}} for n in pnames]
        body_params = [p for p in v["params"] if p["name"] not in pnames]
        if method == "GET":
            params += [{"name": p["name"], "in": "query", "required": p["required"], "description": p["help"] or None,
                        "schema": _schema_for(p) if p["type"] != "array" else {"type": "string"}} for p in body_params]
            params = [{k: x for k, x in q.items() if x is not None} for q in params]
        elif body_params:
            props = {p["name"]: dict(_schema_for(p), **({"description": p["help"]} if p["help"] else {}))
                     for p in body_params}
            req = [p["name"] for p in body_params if p["required"]]
            op["requestBody"] = {"required": bool(req), "content": {"application/json": {"schema": dict(
                {"type": "object", "properties": props, "additionalProperties": False},
                **({"required": req} if req else {}))}}}
        if params:
            op["parameters"] = params
        paths.setdefault(path, {})[method.lower()] = op
        if v["http"]:     # every verb is also reachable at the generic route
            gp = f"/api/v1/commands/{v['name']}"
            g = {k: x for k, x in op.items() if k != "parameters"}
            g["operationId"] = v["name"] + "_command"
            g["requestBody"] = {"required": bool([p for p in v["params"] if p["required"]]), "content": {
                "application/json": {"schema": commands.json_schema(v)}}}
            paths.setdefault(gp, {})["post"] = g
    paths["/api/v1/health"] = {"get": {"operationId": "health", "summary": "Liveness (no auth).", "security": [],
                                       "responses": {"200": {"description": "ok"}}}}
    paths["/api/v1/stream-ticket"] = {"post": {
        "operationId": "stream_ticket", "summary": f"A single-use ticket (valid {TICKET_TTL} s) for the event "
        "stream, for clients that cannot send headers (EventSource).", "security": sec,
        "responses": {"200": {"description": "ticket", "content": {"application/json": {"schema": {
            "type": "object", "properties": {"ticket": {"type": "string"}, "expires_in": {"type": "integer"}}}}}}}}}
    paths["/api/v1/events/stream"] = {"get": {
        "operationId": "event_stream", "summary": "Server-Sent Events: one `event:` per journal event (kind), `id:` = "
        "event id (send Last-Event-ID or ?since= to resume), plus `snapshot_changed` when the files changed (refetch "
        "/api/v1/snapshot). Starts at the newest event unless since is given (since=-1 replays all).",
        "security": sec + [{"ticket": []}],
        "parameters": [{"name": "since", "in": "query", "schema": {"type": "integer"}},
                       {"name": "ticket", "in": "query", "schema": {"type": "string"}}],
        "responses": {"200": {"description": "text/event-stream",
                              "content": {"text/event-stream": {"schema": {"type": "string"}}}}}}}
    paths["/mcp"] = {"post": {"operationId": "mcp", "summary": "MCP (JSON-RPC 2.0 over HTTP, JSON responses). Tools "
                              "= every non-owner-only verb; ACT/HEAVY calls become proposed actions.", "security": sec,
                              "requestBody": {"required": True, "content": {"application/json": {
                                  "schema": {"type": "object"}}}},
                              "responses": {"200": {"description": "JSON-RPC response"},
                                            "202": {"description": "notification accepted"}}}}
    return {"openapi": "3.1.0",
            "info": {"title": "Seedling organism gateway", "version": "1",
                     "description": "Generated from core/serve/commands.py (one command registry). Files in the "
                                    "organism are the truth; this API reads them and runs the same commands as the "
                                    "CLI. Fixtures: docs/console/fixtures/."},
            "servers": [{"url": f"http://127.0.0.1:{DEFAULT_PORT}"}],
            "paths": dict(sorted(paths.items())),
            "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"},
                                               "ticket": {"type": "apiKey", "in": "query", "name": "ticket"}},
                           "schemas": _schemas()}}


def _resp_schema(v: dict) -> str:
    return {"organism_status": "Snapshot", "member_status": "MemberDetail", "timeline": "Events",
            "list_walls": "WallList", "read_wall": "WallFile", "pending_decisions": "OwnerInbox",
            "list_actions": "Actions", "confirm_action": "Action", "reject_action": "Action",
            "set_autopilot": "Settings"}.get(v["name"], "Result" if v["tier"] != commands.READ else "Object")


def _schemas() -> dict:
    o = {"type": "object"}
    s = lambda **p: {"type": "object", "properties": p}
    arr = lambda x: {"type": "array", "items": x}
    st, nst = {"type": "string"}, {"type": ["string", "null"]}
    signals = s(live={"type": "boolean"}, owner_waiting={"type": "boolean"}, pressure={"type": "boolean"},
                dormant={"type": "boolean"})
    member_req = ["id", "kind", "level", "parent", "status", "binder", "session", "walls", "pressure", "signals"]
    member = s(id=st, kind={"enum": ["root", "steward", "subroot"]}, level={"type": "integer"}, parent=nst, dir=st,
               pipe=st, status={"enum": ["ACTIVE", "DORMANT", "RETIRED"]}, binder=st, owns=arr(st),
               children=arr(st), phase=nst, session=o, last_session={"type": ["object", "null"]}, walls=o,
               pressure=arr(o), signals=signals, last_activity_at=nst, model=nst, certified={"type": "boolean"})
    member["required"] = member_req
    wall_row = s(path=st, channel=st, source=st, target=st, type=nst, status=st, created_at=nst, updated_at=nst,
                 urgency=nst, summary=nst, valid_adjudication={"type": "boolean"}, input_type=nst)
    inbox_row = s(path=st, source=st, type=nst, status=st, created_at=nst, lane={"enum": ["decision", "fyi"]},
                  urgency=nst, input_type=nst, summary=nst)
    event = {"type": "object", "required": ["id", "ts", "kind", "by", "via"], "properties": {
        "id": {"type": "integer"}, "ts": st, "kind": {"enum": sorted(events.KINDS)}, "by": st, "via": st}}
    adj_req = s(question=st, context=s(background=st, wall_references=arr(s(path=st, label=st)),
                                       canon_citations=arr(st)),
                options=arr(s(id=st, label=st, description=st, recommended={"type": "boolean"},
                              custom_element=s(kind={"enum": ["svg-inline", "image", "color-swatch", "code",
                                                              "markdown"]}, content=st, alt=st, caption=st))),
                input_type={"enum": ["single-select", "multi-select", "free-text", "yes-no", "rank-order",
                                     "approve-with-notes"]},
                urgency={"enum": ["routine", "elevated", "critical"]}, recommendation=st,
                blocked_dispatches=arr(st))
    return {
        "Error": s(error=st), "Object": o,
        "Result": {"description": "A change ran (ok/rc/output) or, for agent callers, was proposed "
                                  "(status=confirmation_required, action_id, command).",
                   "type": "object", "properties": {"ok": {"type": "boolean"}, "rc": {"type": ["integer", "null"]},
                                                    "output": st, "status": st, "action_id": st, "command": st}},
        "Member": member, "WallRow": wall_row, "Event": event,
        "MemberDetail": {"allOf": [{"$ref": "#/components/schemas/Member"}, s(
            handoff_focus=nst, canon_summary=nst, recent_walls_in=arr({"$ref": "#/components/schemas/WallRow"}),
            recent_walls_out=arr({"$ref": "#/components/schemas/WallRow"}), decision_log_tail=arr(o))]},
        "Action": s(id=st, verb=st, tier={"enum": ["ACT", "HEAVY"]}, args=o, command=nst, status={"enum": [
            "PROPOSED", "CONFIRMED", "REJECTED", "EXPIRED", "FAILED"]}, proposed_by=st, via=st, proposed_at=st,
            resolved_at=st, resolved_by=st, result=o, invalid=st),
        "Settings": s(autopilot_act={"type": "boolean"}, updated_at=st),
        "Snapshot": s(schema={"type": "integer"}, generated_at=st, organism=s(name=st, created_at=st, binder=st),
                      members=arr({"$ref": "#/components/schemas/Member"}),
                      tree=arr(s(parent=st, child=st)),
                      traffic=arr(s(**{"from": st, "to": st, "walls_total": {"type": "integer"},
                                       "walls_24h": {"type": "integer"}, "open": {"type": "integer"}})),
                      owner=s(decisions={"type": "integer"}, fyi={"type": "integer"},
                              top=arr({"$ref": "#/components/schemas/InboxRow"})),
                      live_sessions=arr(o), surprises=o, patches=o, walls=o,
                      last_event_id={"type": ["integer", "null"]}),
        "Events": s(events=arr({"$ref": "#/components/schemas/Event"}), last_id={"type": ["integer", "null"]}),
        "WallList": s(walls=arr({"$ref": "#/components/schemas/WallRow"}), total={"type": "integer"}),
        "WallFile": s(path=st, wall=o),
        "InboxRow": inbox_row,
        "OwnerInbox": s(decisions=arr({"$ref": "#/components/schemas/InboxRow"}),
                        fyi=arr({"$ref": "#/components/schemas/InboxRow"})),
        "Actions": s(actions=arr({"$ref": "#/components/schemas/Action"}), autopilot_act={"type": "boolean"}),
        "AdjudicationRequestPayload": adj_req,
        "AdjudicationResponse": s(decision=st, notes=nst, selected_option_ids=arr(st), rank_order=arr(st),
                                  decided_at=st, decided_by=st, via=st),
    }


# ------------------------------------------------------------------ HTTP
class Gateway:
    def __init__(self, root: Path, port: int, hosts: list[str], cors: list[str]):
        import index
        self.root = root
        self.port = port
        self.index = index.Index(root)
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"} | set(hosts)
        self.cors = set(cors)
        self.tickets: dict = {}
        self.tlock = threading.Lock()
        self.streams = threading.BoundedSemaphore(MAX_STREAMS)
        self.stop = threading.Event()
        self.routes = []
        for v in commands.VERBS.values():
            if v["http"]:
                m, p = v["http"]
                rx = "^" + re.sub(r"{(\w+)}", r"(?P<\1>[A-Za-z0-9_.-]+)", p) + "$"
                self.routes.append((m, re.compile(rx), v["name"]))

    def audit(self, **kw) -> None:
        kw = {"ts": oc.utc_now(), **kw}
        (self.root / "logs").mkdir(exist_ok=True)
        with open(self.root / "logs" / "serve_audit.jsonl", "a") as fh:
            fh.write(json.dumps(kw) + "\n")

    def ticket(self, tok: dict) -> str:
        t = secrets.token_urlsafe(24)
        with self.tlock:
            now = time.time()
            self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}
            self.tickets[t] = (tok, now + TICKET_TTL)
        return t

    def use_ticket(self, t: str):
        with self.tlock:
            v = self.tickets.pop(t, None)
        if v and v[1] > time.time():
            return v[0]
        return None


def make_handler(gw: Gateway):
    class H(BaseHTTPRequestHandler):
        server_version = "seedling-gateway/1"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):      # keep tokens and query strings out of stderr
            sys.stderr.write(f"[organism serve] {self.command} {urlsplit(self.path).path} {args[1] if len(args) > 1 else ''}\n")

        # ---------------- helpers
        def _cors(self):
            o = self.headers.get("Origin")
            if o and o in gw.cors:
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Last-Event-ID")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def send_json(self, code: int, obj):
            body = json.dumps(mcp.redact_obj(gw.root, obj), ensure_ascii=False, indent=1).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self._cors()
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def err(self, code: int, msg: str):
            self.send_json(code, {"error": msg})

        def host_ok(self) -> bool:
            return (self.headers.get("Host") or "") in gw.allowed_hosts

        def auth(self):
            h = self.headers.get("Authorization") or ""
            if h.startswith("Bearer "):
                return check_token(gw.root, h[7:].strip())
            return None

        def body(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise commands.CommandError("bad Content-Length")
            if n < 0:
                raise commands.CommandError("bad Content-Length")
            if n > MAX_BODY:
                raise commands.CommandError("request body too large", 413)
            raw = self.rfile.read(n) if n else b""
            if not raw:
                return {}
            try:
                return json.loads(raw)
            except ValueError:
                raise commands.CommandError("body is not JSON")

        def ctx(self, tok: dict) -> dict:
            return {"surface": "http", "scope": tok["scope"], "actor": f"{tok['scope']}:{tok['name']}",
                    "actor_label": "owner" if tok["scope"] == "owner" else f"agent:{tok['name']}",
                    "via": "console" if tok["scope"] == "owner" else "concierge", "index": gw.index}

        # ---------------- verbs
        def do_OPTIONS(self):
            if not self.host_ok():
                return self.err(421, "unknown host")
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def dispatch(self, method: str):
            if not self.host_ok():
                return self.err(421, "unknown host (start with --public-host for a proxy name)")
            u = urlsplit(self.path)
            path = u.path.rstrip("/") or "/"
            q = {k: (v if len(v) > 1 else v[0]) for k, v in parse_qs(u.query).items()}
            if method == "GET" and path == "/api/v1/health":
                return self.send_json(200, {"ok": True, "service": "seedling-gateway", "api": "v1"})
            if method == "GET" and path in ("/openapi.json", "/api/v1/openapi.json"):
                return self.send_json(200, openapi())
            if method == "GET" and path == "/api/v1/events/stream":
                tok = self.auth() or (gw.use_ticket(q.get("ticket", "")) if isinstance(q.get("ticket"), str) else None)
                if not tok or not token_active(gw.root, tok):
                    return self.err(401, "bearer token or stream ticket required")
                return self.stream(q, tok)
            tok = self.auth()
            if not tok:
                return self.err(401, "Authorization: Bearer <token> required (organism serve token create)")
            verb, args = None, {}
            try:
                if method == "POST" and path == "/api/v1/stream-ticket":
                    return self.send_json(200, {"ticket": gw.ticket(tok), "expires_in": TICKET_TTL})
                if method == "POST" and path == "/mcp":
                    msg = self.body()
                    c = self.ctx(tok)
                    c["via"] = "mcp"
                    if isinstance(msg, list):
                        resp = [r for r in (mcp.handle(gw.root, m, c) for m in msg) if r is not None]
                    else:
                        resp = mcp.handle(gw.root, msg, c)
                    if not resp:
                        self.send_response(202)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    return self.send_json(200, resp)
                m = re.match(r"^/api/v1/commands/([a-z_]+)$", path)
                if m and method == "POST":
                    verb, args = m.group(1), self.body()
                else:
                    for rm, rx, name in gw.routes:
                        mm = rx.match(path)
                        if mm and rm == method:
                            verb = name
                            args = dict(q) if method == "GET" else self.body()
                            if not isinstance(args, dict):
                                raise commands.CommandError("body must be a JSON object")
                            args.update(mm.groupdict())
                            break
                if verb is None:
                    return self.err(404, "no such route (GET /openapi.json lists them)")
                res = commands.run(gw.root, verb, args, self.ctx(tok))
                if method == "POST" or commands.VERBS[verb]["tier"] != commands.READ:
                    gw.audit(token=tok["name"], scope=tok["scope"], method=method, path=path, verb=verb,
                             ok=res.get("ok", True) if isinstance(res, dict) else True,
                             action_id=res.get("action_id") if isinstance(res, dict) else None)
                code = 200
                if isinstance(res, dict) and res.get("ok") is False:
                    code = 422
                return self.send_json(code, res)
            except commands.CommandError as e:
                if verb and commands.VERBS.get(verb, {}).get("tier") != commands.READ:
                    gw.audit(token=tok["name"], scope=tok["scope"], method=method, path=path, verb=verb,
                             ok=False, error=str(e))
                return self.err(e.status, str(e))

        def stream(self, q: dict, tok: dict):
            if not gw.streams.acquire(blocking=False):
                return self.err(429, "too many open streams")
            try:
                le = self.headers.get("Last-Event-ID") or q.get("since")
                try:
                    since = int(le) if le is not None else None
                except ValueError:
                    since = None
                reset = False
                if since is not None and since >= 0:
                    try:
                        if since >= events.journal_path(gw.root).stat().st_size:
                            reset, since = True, None     # an id from a replaced journal: tell the client
                    except OSError:
                        pass
                if since is None:
                    last = events.tail(gw.root, 1)
                    since = last[-1]["id"] if last else -1
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self._cors()
                self.end_headers()
                self.close_connection = True
                self.wfile.write(b"retry: 3000\n\n")
                if reset:
                    self.wfile.write(f"event: reset\ndata: {json.dumps({'since': since})}\n\n".encode())
                self.wfile.flush()
                ver, idle = gw.index.version, 0.0
                while not gw.stop.is_set():
                    if not token_active(gw.root, tok):          # revoked while the stream was open
                        break
                    evs, _ = events.read(gw.root, since=since, limit=500)
                    out = []
                    for e in evs:
                        since = e["id"]
                        out.append(f"id: {e['id']}\nevent: {e.get('kind', 'event')}\ndata: "
                                   f"{json.dumps(mcp.redact_obj(gw.root, e), ensure_ascii=False)}\n\n")
                    if gw.index.version != ver:
                        ver = gw.index.version
                        out.append(f"event: snapshot_changed\ndata: {json.dumps({'version': ver})}\n\n")
                    if out:
                        self.wfile.write("".join(out).encode())
                        self.wfile.flush()
                        idle = 0.0
                    else:
                        idle += 1.0
                        if idle >= 15:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            idle = 0.0
                    with gw.index.change:
                        gw.index.change.wait(timeout=1.0)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                gw.streams.release()

    return H


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def serve(root: Path, host: str, port: int, public_hosts: list[str], cors: list[str], ready=None) -> None:
    gw = Gateway(root, port, public_hosts, cors)
    httpd = ThreadingHTTPServer((host.strip("[]"), port), make_handler(gw))
    httpd.daemon_threads = True
    real_port = httpd.server_address[1]
    if real_port != port:
        gw.port = real_port
        gw.allowed_hosts |= {f"127.0.0.1:{real_port}", f"localhost:{real_port}", f"[::1]:{real_port}"}
    w = threading.Thread(target=gw.index.run_watcher, args=(gw.stop,), daemon=True)
    w.start()
    info = {"pid": os.getpid(), "host": host, "port": real_port, "started_at": oc.utc_now()}
    oc.atomic_write(root / ".organism" / "run" / "serve.json", json.dumps(info) + "\n")
    print(f"organism serve: http://{host}:{real_port}  (OpenAPI: /openapi.json, events: /api/v1/events/stream, "
          f"MCP: /mcp)", flush=True)
    if ready:
        ready(real_port)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        gw.stop.set()
        httpd.server_close()


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv and argv[0] == "openapi":
        print(json.dumps(openapi(), indent=2, ensure_ascii=False))
        return 0
    if argv and argv[0] == "token":
        oc.refuse_in_member_session("organism serve token")
        root = oc.org_root()
        sub = argv[1] if len(argv) > 1 else ""
        ap = argparse.ArgumentParser(prog=f"organism serve token {sub}")
        ap.add_argument("--name")
        ap.add_argument("--scope", default="owner")
        a = ap.parse_args(argv[2:])
        if sub == "create":
            tok = create_token(root, a.name or "", a.scope)
            print(tok)
            print(f"token '{a.name}' ({a.scope}) created; it is shown once. Use: Authorization: Bearer <token>",
                  file=sys.stderr)
            return 0
        if sub == "list":
            for t in load_tokens(root):
                print(f"{t['name']:<20} {t['scope']:<6} created {t['created_at']}"
                      f"{'  REVOKED ' + t['revoked_at'] if t.get('revoked_at') else ''}")
            return 0
        if sub == "revoke":
            toks = load_tokens(root)
            hit = [t for t in toks if t["name"] == a.name and not t.get("revoked_at")]
            if not hit:
                oc.die(f"no active token '{a.name}'")
            for t in hit:
                t["revoked_at"] = oc.utc_now()
            save_tokens(root, toks)
            print(f"revoked '{a.name}'")
            return 0
        oc.die("usage: organism serve token create|list|revoke")
    ap = argparse.ArgumentParser(prog="organism serve")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("ORGANISM_SERVE_PORT", DEFAULT_PORT)))
    ap.add_argument("--public-host", action="append", default=[])
    ap.add_argument("--cors-origin", action="append", default=[])
    ap.add_argument("--allow-remote", action="store_true")
    a = ap.parse_args(argv)
    root = oc.org_root()
    if not _loopback(a.host) and not a.allow_remote:
        oc.die(f"refusing to listen on {a.host}: loopback only unless --allow-remote (and then put a TLS reverse "
               "proxy in front; tokens are bearer secrets)", 2)
    if not any(not t.get("revoked_at") for t in load_tokens(root)):
        oc.die("no tokens yet: organism serve token create --name me --scope owner", 2)
    serve(root, a.host, a.port, a.public_host, a.cors_origin)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
