#!/usr/bin/env python3
"""A fake One for Mac for Turtle's tests: the tool API and Turtle routes in the shapes one-core froze for T1-T5
(/api/core/tools/<ws>, /api/core/turtle/<ws>/pair|status|batches|unpair). Loopback only; writes <home>/run/server.json
like One's launcher. Records every request's headers so tests can check what Turtle sent."""
import http.server
import json
import os
import secrets
import threading
from pathlib import Path

TOOLS = [
    {"id": "crm.search_contacts", "kind": "read", "description": "Find contacts",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"},
                                                                          "limit": {"type": "number"}}}},
    {"id": "crm.create_contact", "kind": "write", "description": "Add a contact", "inputSchema": {"type": "object"}},
    {"id": "crm.create_company", "kind": "write", "description": "Add a company", "inputSchema": {"type": "object"}},
    {"id": "crm.send_message", "kind": "send", "description": "Email a contact", "inputSchema": {"type": "object"}},
    {"id": "crm.delete_contact", "kind": "delete", "description": "Delete a contact", "inputSchema": {"type": "object"}},
    {"id": "erp.pay_invoice", "kind": "money", "description": "Pay an invoice", "inputSchema": {"type": "object"}},
    {"id": "core.set_members", "kind": "settings", "description": "Change members", "inputSchema": {"type": "object"}},
    {"id": "crm.mystery", "description": "A tool with no kind", "inputSchema": {"type": "object"}},
]


class FakeOne:
    def __init__(self, home: Path, ws: str = "acme"):
        self.home, self.ws = Path(home), ws
        self.code = None                    # the code the person typed in One (a waiting pairing)
        self.agent = self.app = None
        self.batches = []                   # {tools, count, used, reason, sourceRef}
        self.contacts = []                  # {id, email, name, origin}
        self.requests = []                  # (method, path, headers)
        self.fail_next = False
        f = self

        class H(http.server.BaseHTTPRequestHandler):
            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                f.requests.append((self.command, self.path, dict(self.headers.items()), raw))
                st, out = f.route(self.command, self.path, dict((k.lower(), v) for k, v in self.headers.items()), raw)
                b = json.dumps(out).encode()
                self.send_response(st)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            do_GET = do_POST = _do

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        (self.home / "run").mkdir(parents=True, exist_ok=True)
        self.check = secrets.token_urlsafe(32)          # R6: per-launch value One proves itself with
        self.liar = False                                # answer /hello wrongly (a program posing as One)
        (self.home / "run" / "server.json").write_text(json.dumps({"url": self.url, "port": self.port,
                                                                  "server_pid": os.getpid(),
                                                                  "turtle_check": self.check}))

    @property
    def port(self):
        return self.srv.server_address[1]

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.srv.shutdown()
        (self.home / "run" / "server.json").unlink(missing_ok=True)

    def route(self, m, path, h, raw):
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        bearer = h.get("authorization", "")[7:] if h.get("authorization", "").startswith("Bearer ") else ""
        if "origin" in h:
            return 403, {"error": "Not accepted from web pages.", "code": "bad_origin"}
        parts = [p for p in path.split("?")[0].split("/") if p]
        if parts == ["api", "core", "turtle", "_", "hello"] and m == "GET":
            import hashlib
            import hmac
            import urllib.parse
            nonce = urllib.parse.parse_qs(path.split("?", 1)[1] if "?" in path else "").get("nonce", [""])[0]
            key = b"wrong" if self.liar else self.check.encode()
            return 200, {"hmac": hmac.new(key, nonce.encode(), hashlib.sha256).hexdigest()}
        if parts[:3] == ["api", "core", "turtle"] and len(parts) == 5:
            what = parts[4]
            if what == "pair" and m == "POST":
                if self.code is None:
                    return 404, {"error": "No pairing is waiting", "code": "no_pairing"}
                if str(body.get("code")) != self.code:
                    self.code = None
                    return 403, {"error": "The code did not match", "code": "code_mismatch"}
                self.code = None
                self.agent = "one_agent_" + secrets.token_hex(16)
                self.app = "one_turtle_" + secrets.token_hex(16)
                self.model = {k: body.get(k) for k in ("modelUrl", "modelKey", "modelName", "contextTokens")}
                return 200, {"workspace": self.ws, "agentId": "a3f1c2d4-0000-4000-8000-000000000001",
                             "agentToken": self.agent, "appToken": self.app, "batchHours": 24}
            if not self.app or bearer != self.app:
                return 401, {"error": "Turtle app token required.", "code": "UNAUTHORIZED"}
            if what == "batches" and m == "POST":
                tools = body.get("tools") or []
                known = {t["id"] for t in TOOLS if t.get("kind") != "settings"}
                if not tools or any(t not in known for t in tools):
                    return 400, {"error": "Not tools Turtle may use", "code": "unknown_tool"}
                b = {"id": secrets.token_hex(4), "tools": tools, "count": int(body.get("count") or 0), "used": 0,
                     "reason": body.get("reason"), "sourceRef": body.get("sourceRef"), "status": "active"}
                self.batches.append(b)
                return 201, {"batch": b}
            if what == "unpair" and m == "POST":
                self.agent = self.app = None
                self.batches = []
                return 200, {"unpaired": True}
            if what == "status":
                return 200, {"paired": True, "agentId": "x", "modelOnThisMac": False}
            return 404, {"code": "not_found"}
        if parts[:3] == ["api", "core", "tools"] and len(parts) >= 4:
            if not self.agent or bearer != self.agent:
                return 401, {"error": "Not signed in", "code": "UNAUTHORIZED"}
            if len(parts) == 4 and m == "GET":
                return 200, {"tools": TOOLS}
            tool = parts[4]
            t = next((x for x in TOOLS if x["id"] == tool and x.get("kind") != "settings"), None)
            if not t:
                return 404, {"error": "unknown tool", "code": "unknown_tool"}
            kind = t.get("kind") or "send"
            batch = None
            if kind != "read":
                batch = next((b for b in self.batches if tool in b["tools"] and b["used"] < b["count"]
                              and b["status"] == "active"), None)
                if not batch:
                    return 409, {"error": "approval needed", "code": "approval_needed"}
                batch["used"] += 1
            if self.fail_next:
                self.fail_next = False
                if batch:
                    batch["used"] -= 1
                return 500, {"error": "boom"}
            inp = body.get("input") or {}
            if tool == "crm.search_contacts" and isinstance(inp, dict) and "q" in inp and "query" not in inp:
                return 400, {"error": "query is required", "code": "bad_input"}
            origin = {"via": "turtle", "job": body.get("sourceRef"), "safeMode": h.get("x-turtle-safe-mode") == "1"}
            if tool == "crm.search_contacts":
                q = str(inp.get("query") or inp.get("q") or "")
                found = [{k: v for k, v in c.items() if k != "origin"} for c in self.contacts
                         if q in c["email"] or q in c["name"]]
                marks = {c["id"]: {"via": "turtle", "safeMode": True} for c in self.contacts
                         if c["origin"]["safeMode"] and any(f["id"] == c["id"] for f in found)}     # R5b read side
                return 200, {"result": {"contacts": found}, "batchId": None, "usesLeft": None, "marks": marks}
            if tool == "crm.create_contact":
                if any(c["email"] == inp.get("email") for c in self.contacts):
                    res = {"created": False, "duplicate": True}
                else:
                    c = {"id": secrets.token_hex(4), "email": inp.get("email"), "name": inp.get("name", ""),
                         "origin": origin}
                    self.contacts.append(c)
                    res = {"created": True, "id": c["id"]}
            else:
                res = {"done": tool}
            return 200, {"result": res, "batchId": batch and batch["id"],
                         "usesLeft": batch and batch["count"] - batch["used"]}
        return 404, {"code": "not_found"}
