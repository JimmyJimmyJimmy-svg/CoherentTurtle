#!/usr/bin/env python3
"""keyed_proxy.py — put an access key in front of a model server that has none (mlx_lm.server), on this machine only.

  keyed_proxy.py --listen PORT --key-file F --upstream-port P -- <server command ...>

Starts the server command (which must listen on 127.0.0.1:P), then serves 127.0.0.1:PORT:
  - every request needs "Authorization: Bearer <key>" (the key read from F, mode 600); else 401
  - requests sent by a web page (an Origin header) are refused (403): no browser page can drive the model
  - JSON bodies are passed on with "model" set to "default_model" (the model the server was started with) and
    "adapters" / "adapter" / "draft_model" removed, so a caller cannot make the server load something else
  - answers (including streamed ones) are passed back as they arrive
The proxy and the server stop together (SIGTERM/SIGINT to the proxy ends the server; the server ending ends the proxy).
Stdlib only. Never prints the key.
"""
from __future__ import annotations

import hmac
import http.client
import http.server
import json
import os
import signal
import subprocess
import sys
import threading
import time

DROP = ("adapters", "adapter", "adapter_path", "draft_model")
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
       "proxy-authenticate", "content-length", "authorization", "host", "origin"}


def main(a: list[str]) -> int:
    if "--" not in a:
        print(__doc__, file=sys.stderr)
        return 2
    i = a.index("--")
    opts, cmd = a[:i], a[i + 1:]

    def opt(n):
        return opts[opts.index(n) + 1]
    listen, up = int(opt("--listen")), int(opt("--upstream-port"))
    with open(opt("--key-file")) as f:
        key = f.read().strip()
    if not key:
        print("keyed_proxy: empty key file", file=sys.stderr)
        return 2
    want = ("Bearer " + key).encode()
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", listen), None)     # bound before the server starts (N4)
    srv.daemon_threads = True
    # a start marker for the engine log: model.py reads only the last start's lines for the engine's error (C1)
    print(f"keyed_proxy: starting {os.path.basename(cmd[0]) if cmd else '?'} {' '.join(cmd[1:3])}", flush=True)
    child = subprocess.Popen(cmd)          # same process group: stopping the group stops both

    def stop(*_):
        try:
            child.terminate()
            child.wait(timeout=20)
        except Exception:      # noqa: BLE001
            child.kill()
        os._exit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def watch():
        child.wait()
        os._exit(1)            # the server ended: so does the proxy (the turtle sees it and starts both again)
    threading.Thread(target=watch, daemon=True).start()

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *x):
            pass

        def deny(self, code: int, msg: str):
            b = json.dumps({"error": {"message": msg}}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def relay(self, method: str):
            if self.headers.get("Origin") is not None:
                return self.deny(403, "requests from web pages are not accepted")
            if not hmac.compare_digest((self.headers.get("Authorization") or "").encode(), want):
                return self.deny(401, "Invalid API Key")
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return self.deny(411, "send the body with a Content-Length")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > 64 << 20:
                    raise ValueError
            except ValueError:
                self.close_connection = True
                return self.deny(400, "bad Content-Length")
            body = self.rfile.read(n) if n else b""
            if body:
                try:
                    j = json.loads(body)
                except ValueError:
                    return self.deny(400, "the body is not JSON")
                if isinstance(j, dict):
                    j["model"] = "default_model"
                    for k in DROP:
                        j.pop(k, None)
                body = json.dumps(j).encode()
            hd = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            hd["Content-Length"] = str(len(body))
            try:
                c = http.client.HTTPConnection("127.0.0.1", up, timeout=3600)
                c.request(method, self.path, body=body or None, headers=hd)
                r = c.getresponse()
            except OSError:
                return self.deny(503, "the model server is not answering yet")
            try:
                self.send_response_only(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in HOP and not k.lower().startswith("access-control-"):
                        self.send_header(k, v)
                if r.status in (204, 304) or 100 <= r.status < 200:
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while True:
                    b = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                    if not b:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(b), b))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            finally:
                c.close()

        def do_GET(self):
            self.relay("GET")

        def do_POST(self):
            self.relay("POST")

        def do_OPTIONS(self):
            self.deny(403, "requests from web pages are not accepted")

    srv.RequestHandlerClass = H
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
