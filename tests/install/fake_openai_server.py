#!/usr/bin/env python3
"""fake_openai_server.py PORT MODE [KIND] — a tiny OpenAI-compatible server for the installer tests.
MODE: tools-ok (answers with a tool call) | tools-text (puts the call in the text, like llama-server without --jinja)
      | tools-400 (refuses requests that offer tools) | needs-key (401 everywhere)
      | keyed (tools-ok, but only with "Authorization: Bearer $FAKE_MODEL_KEY"; else 401 {"detail": ...} like
        Unsloth Studio / FastAPI). Every request's key verdict is appended to $FAKE_KEY_LOG when set (never the key).
KIND: llama.cpp (serves /props with n_ctx 32768) | ollama (serves /api/version) | plain (only /v1/*)"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, MODE = int(sys.argv[1]), sys.argv[2]
KIND = sys.argv[3] if len(sys.argv) > 3 else "plain"
MODEL = "qwen-test-4b"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def keyed_refused(self):
        if MODE != "keyed":
            return False
        good = self.headers.get("Authorization", "") == "Bearer " + os.environ.get("FAKE_MODEL_KEY", "")
        if os.environ.get("FAKE_KEY_LOG"):
            with open(os.environ["FAKE_KEY_LOG"], "a") as fh:
                fh.write(f"{self.command} {self.path} {'good' if good else 'bad'} "
                         f"{self.headers.get('User-Agent', '-').split('/')[0].replace(' ', '_')}\n")
        if not good:
            self.send(401, {"detail": "Invalid or missing API key"})
        return not good

    def do_GET(self):
        if self.keyed_refused():
            return
        if MODE == "needs-key":
            return self.send(401, {"error": "unauthorized"})
        if self.path in ("/v1/models",):
            m = {"id": MODEL, "object": "model", "owned_by": "test"}
            if KIND == "vllm":
                m.update(owned_by="vllm", max_model_len=65536)
            return self.send(200, {"object": "list", "data": [m]})
        if self.path == "/props" and KIND == "llama.cpp":
            return self.send(200, {"default_generation_settings": {"n_ctx": 32768}})
        if self.path == "/api/version" and KIND == "ollama":
            return self.send(200, {"version": "0.9.0"})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n) or b"{}")
        if self.keyed_refused():
            return
        if MODE == "needs-key":
            return self.send(401, {"error": "unauthorized"})
        if self.path != "/v1/chat/completions":
            return self.send(404, {"error": "not found"})
        if MODE == "tools-400" and req.get("tools"):
            return self.send(400, {"error": {"message": "tools param requires --jinja flag"}})
        if MODE == "tools-text":
            msg = {"role": "assistant", "content": '<tool_call>{"name": "add", "arguments": {"a": 2, "b": 3}}</tool_call>'}
        else:
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "add", "arguments": '{"a":2,"b":3}'}}]}
        self.send(200, {"id": "x", "object": "chat.completion", "model": req.get("model"),
                        "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls"}]})


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
