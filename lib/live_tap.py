#!/usr/bin/env python3
"""live_tap.py --upstream http://127.0.0.1:PORT --out FILE [--port-file F] [--parent PID] — watch a local model's answer as it is written.

The turtle starts one for each turn on a local model and points that turn's OpenCode at it (ORGANISM_OPEN_TAP, read by
lib/pipes/open_config.py). Every request is passed to the model server unchanged (headers including Authorization,
body) and every answer, streamed or not, is passed back unchanged as it arrives. On the side it records, in FILE (JSON,
mode 600, rewritten at most every 0.4 s):
  requests        requests sent so far;      in_flight  a request is waiting for or receiving its answer (several
                  at once count as one answer: the text and counts start fresh when the first of them is sent)
  sent_at         when the last request went out; first_token_at  its first streamed token (None while the model
                  is still reading the request)
  tokens          streamed pieces of the current answer (one per token on llama.cpp / mlx-lm); last_token_at
  thinking        the last piece was reasoning (reasoning_content), not the answer
  text            the last ~600 characters written (answer and reasoning, as written)
  done_at, total_tokens   when the last answer ended and its usage, when the server sent one
So the app can show "Reading your request", the words as they come, tokens per second, and "waiting for the model".
Upstream must be on this machine (127.0.0.1 / localhost); the tap listens on 127.0.0.1 only, on a free port written to
--port-file. Stdlib only. Never writes headers, keys or request bodies anywhere. Ends with its parent (the turtle) when
the turtle sends SIGTERM, or after --max-hours.
"""
from __future__ import annotations

import http.client
import http.server
import json
import os
import signal
import socket
import sys
import threading
import time
import urllib.parse

HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
       "proxy-authenticate", "content-length", "host"}
LOCAL = {"127.0.0.1", "localhost", "::1"}
TEXT_KEEP = 600


class Tap:
    def __init__(self, out: str):
        self.out = out
        self.lock = threading.Lock()
        self.s = {"requests": 0, "in_flight": False, "sent_at": None, "first_token_at": None, "tokens": 0,
                  "last_token_at": None, "thinking": False, "text": "", "done_at": None, "total_tokens": None,
                  "status": None}
        self.wrote = 0.0
        self.active = 0          # requests in flight (OpenCode may ask for a title while the answer is written)
        self.flush(force=True)

    def flush(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.wrote < 0.4:
            return
        self.wrote = now
        tmp = f"{self.out}.tmp.{os.getpid()}"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(dict(self.s, at=now), f)
            os.replace(tmp, self.out)
        except OSError:
            pass

    def sent(self) -> None:
        with self.lock:
            self.active += 1
            self.s["requests"] += 1
            if self.active == 1:      # a new answer: its own text and counts (not the previous answer's)
                self.s.update(in_flight=True, sent_at=time.time(), first_token_at=None, tokens=0, last_token_at=None,
                              thinking=False, text="", done_at=None, total_tokens=None, status=None)
            self.flush(force=True)

    def status(self, code: int) -> None:
        with self.lock:
            self.s["status"] = code

    def piece(self, text: str, thinking: bool) -> None:
        with self.lock:
            now = time.time()
            if self.s["first_token_at"] is None:
                self.s["first_token_at"] = now
            self.s["tokens"] += 1
            self.s["last_token_at"] = now
            self.s["thinking"] = thinking
            self.s["text"] = (self.s["text"] + text)[-TEXT_KEEP:]
            self.flush()

    def usage(self, u: dict) -> None:
        with self.lock:
            v = u.get("completion_tokens")
            if isinstance(v, int):
                self.s["total_tokens"] = v

    def done(self) -> None:
        with self.lock:
            self.active = max(0, self.active - 1)
            if self.active == 0:
                self.s.update(in_flight=False, done_at=time.time())
            self.flush(force=True)


def read_sse(tap: Tap, buf: bytearray) -> None:
    """Take complete 'data: {...}' lines out of buf and record their pieces (OpenAI chat-completions chunks)."""
    while True:
        i = buf.find(b"\n")
        if i < 0:
            if len(buf) > 1 << 20:          # a line this long is not SSE: stop looking
                buf.clear()
            return
        line = bytes(buf[:i]).strip()
        del buf[:i + 1]
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if not data or data == b"[DONE]":
            continue
        try:
            o = json.loads(data)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        if isinstance(o.get("usage"), dict):
            tap.usage(o["usage"])
        for ch in o.get("choices") or []:
            d = ch.get("delta") if isinstance(ch, dict) else None
            if not isinstance(d, dict):
                continue
            r = d.get("reasoning_content") or d.get("reasoning")
            if isinstance(r, str) and r:
                tap.piece(r, True)
            c = d.get("content")
            if isinstance(c, str) and c:
                tap.piece(c, False)


def main(a: list[str]) -> int:
    def opt(n, default=None):
        return a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else default
    up_s, out = opt("--upstream"), opt("--out")
    if not up_s or not out:
        print(__doc__, file=sys.stderr)
        return 2
    u = urllib.parse.urlsplit(up_s)
    if u.scheme != "http" or (u.hostname or "") not in LOCAL or "@" in u.netloc or not u.port:
        print("live_tap: the upstream must be http://127.0.0.1:PORT (a model server on this machine)", file=sys.stderr)
        return 2
    up_host, up_port = u.hostname, u.port
    tap = Tap(out)
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), None)
    srv.daemon_threads = True
    port = srv.server_address[1]
    pf = opt("--port-file")
    if pf:
        tmp = pf + ".tmp"
        with open(tmp, "w") as f:
            f.write(f"{port}\n")
        os.replace(tmp, pf)
    print(f"live_tap: 127.0.0.1:{port} -> {up_host}:{up_port}", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    parent = int(opt("--parent", "0") or 0)

    def orphaned():                # the turtle loop that started it is gone: so is the tap
        while True:
            time.sleep(5)
            try:
                os.kill(parent, 0)
            except ProcessLookupError:
                os._exit(0)
            except PermissionError:
                pass
    if parent > 1:
        threading.Thread(target=orphaned, daemon=True).start()
    end = time.time() + float(opt("--max-hours", "12")) * 3600
    threading.Thread(target=lambda: (time.sleep(max(1.0, end - time.time())), os._exit(0)), daemon=True).start()

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *x):
            pass

        def fail(self, code: int, msg: str):
            b = json.dumps({"error": {"message": msg}}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def relay(self, method: str):
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return self.fail(411, "send the body with a Content-Length")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > 64 << 20:
                    raise ValueError
            except ValueError:
                self.close_connection = True
                return self.fail(400, "bad Content-Length")
            body = self.rfile.read(n) if n else b""
            watch = method == "POST" and self.path.split("?")[0].rstrip("/").endswith("/completions")
            hd = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            hd["Content-Length"] = str(len(body))
            if watch:
                tap.sent()
            c = http.client.HTTPConnection(up_host, up_port, timeout=3600)
            try:
                try:
                    c.request(method, self.path, body=body or None, headers=hd)
                    r = c.getresponse()
                except ConnectionRefusedError:
                    # the same words a direct connection gives, so the turtle sees a stopped engine as one (502)
                    return self.fail(502, "connect ECONNREFUSED: connection refused (the model server is not running)")
                except (OSError, http.client.HTTPException) as e:
                    return self.fail(502, f"socket hang up: the model server closed the connection ({type(e).__name__})")
                if watch:
                    tap.status(r.status)
                self.send_response_only(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                if r.status in (204, 304) or 100 <= r.status < 200:
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                sse = watch and "text/event-stream" in (r.getheader("Content-Type") or "")
                whole = bytearray()
                buf = bytearray()
                while True:
                    try:
                        b = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                    except (OSError, http.client.HTTPException):
                        # the server died in the middle of its answer: break the caller's connection too (no final
                        # chunk), so the session sees a reset at once, as it would talking to the server directly
                        self.close_connection = True
                        try:
                            self.connection.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        return
                    if not b:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(b), b))
                    self.wfile.flush()
                    if sse:
                        buf += b
                        read_sse(tap, buf)
                    elif watch and len(whole) < 4 << 20:
                        whole += b
                self.wfile.write(b"0\r\n\r\n")
                if watch and not sse and whole:          # a whole (not streamed) answer: record it at once
                    try:
                        o = json.loads(bytes(whole))
                        for ch in o.get("choices") or []:
                            m = ch.get("message") or {}
                            if m.get("content"):
                                tap.piece(str(m["content"]), False)
                        if isinstance(o.get("usage"), dict):
                            tap.usage(o["usage"])
                    except (ValueError, AttributeError):
                        pass
            except (OSError, http.client.HTTPException):
                pass               # the caller went away (the turn was stopped), or the server dropped the answer
            finally:
                c.close()
                if watch:
                    tap.done()

        def do_GET(self):
            self.relay("GET")

        def do_POST(self):
            self.relay("POST")

    srv.RequestHandlerClass = H
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
