"""netproxy.py — Turtle's own loopback proxy for tasks that may not use the internet (0.2 M4). Stdlib only.

A task in safe mode, or one that may drive the person's own browser, runs with network to this Mac only (the turn
sandbox, core/turtle/access.py + taint.net_rules). Its agent still has to reach its model. So the loop runs this
proxy outside the sandbox, on 127.0.0.1, and the task gets HTTPS_PROXY pointing at it:
  * only HTTPS tunnels (CONNECT host:443) to the hosts of the task's own model company are opened (provider_hosts);
    a task on the local model gets none at all;
  * the proxy looks the name up itself (the task has no DNS) and refuses names that point at this Mac or a private
    network (a name cannot be used to reach the LAN);
  * everything is counted per task: hosts reached (bytes up/down) and hosts refused. immune.turn_ended turns refusals
    into an alert (the network sensor, red-team M9: built from what an unprivileged app can see).
What it cannot do: see inside the tunnel (no interception), or stop a task from sending what it read to its own
model's company (the person chose that model; the own-browser setup says so).

Programs that ignore HTTPS_PROXY simply get no network in such a task (the sandbox), never a way around it.
"""
from __future__ import annotations

import ipaddress
import os
import select
import socket
import socketserver
import sys
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]

IDLE_S = 600                 # a tunnel with no traffic for this long is closed
MAX_TUNNELS = 64
MAX_CONNS = 96               # open client connections at once (tunnels + ones still sending their request line)
HEAD_MAX = 8192

# the hosts each agent needs to reach its model (and sign in): one table, refit from what the proxy log shows refused
PIPE_HOSTS = {
    # not claude.ai (its web back end can publish what a task sends: review 020 test.6 B1c); sign-in refresh only
    "claude": ("api.anthropic.com", "console.anthropic.com", "platform.claude.com"),
    "codex": ("api.openai.com", "chatgpt.com", "auth.openai.com"),
    "gemini": ("generativelanguage.googleapis.com", "cloudcode-pa.googleapis.com", "oauth2.googleapis.com"),
    "antigravity": ("generativelanguage.googleapis.com", "cloudcode-pa.googleapis.com", "oauth2.googleapis.com"),
}


def provider_hosts(pipe: str, endpoint_url: str | None = None) -> set[str]:
    """Hosts a task on this pipe may reach through the proxy. 'open[:endpoint]': the endpoint's own host (the caller
    passes its address) when it is not on this Mac. Unknown pipe: none (fail closed)."""
    p = str(pipe or "").split(":")[0]
    if p in PIPE_HOSTS:
        return set(PIPE_HOSTS[p])
    if p == "open" and endpoint_url:
        h = urllib.parse.urlsplit(endpoint_url).hostname
        if h and not _local_name(h) and urllib.parse.urlsplit(endpoint_url).scheme == "https":
            return {h.lower().rstrip(".")}
    return set()


def _local_name(h: str) -> bool:
    h = h.lower().rstrip(".")
    if h in ("localhost",) or h.endswith(".localhost") or h.endswith(".local"):
        return True
    try:
        return not ipaddress.ip_address(h).is_global
    except ValueError:
        return False


def _clean_host(h: str) -> str:
    """Host text a task chose, as it may appear in an alert: letters, digits, . - : [ ] only, at most 100 characters."""
    h = "".join(ch for ch in str(h).lower() if ch.isascii() and (ch.isalnum() or ch in ".-:[]_"))
    return h[:100] or "?"


def _public(addr: str) -> bool:
    try:
        return ipaddress.ip_address(addr).is_global
    except ValueError:
        return False


class Proxy:
    """One per loop. set_turn() before a task starts, take() after it ended."""

    def __init__(self, port: int = 0, resolve=None, public=None):
        self.g = threading.Lock()
        self.turn: str | None = None
        self.allow: set[str] = set()
        self.log: dict = {}
        self.tunnels = 0
        self.conns = 0
        self.resolve = resolve or (lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM))
        self.public = public or _public      # (tests let a loopback echo server stand in for a provider)
        outer = self

        class H(socketserver.BaseRequestHandler):
            def handle(self):
                with outer.g:
                    if outer.conns >= MAX_CONNS:
                        return
                    outer.conns += 1
                try:
                    outer._handle(self.request)
                finally:
                    with outer.g:
                        outer.conns -= 1

        class S(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.srv = S(("127.0.0.1", port), H)
        self.port = self.srv.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "Proxy":
        threading.Thread(target=self.srv.serve_forever, name="netproxy", daemon=True).start()
        return self

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def set_turn(self, turn: str, hosts) -> None:
        with self.g:
            self.turn, self.allow = turn, {h.lower().rstrip(".") for h in hosts}
            self.log[turn] = {"reached": {}, "refused": {}}

    def clear(self) -> None:
        """No task may use the proxy now (a task without network lock, or between tasks)."""
        with self.g:
            self.turn, self.allow = None, set()

    def take(self, turn: str) -> dict:
        """What this task's network did; the proxy allows nothing more for it."""
        with self.g:
            if self.turn == turn:
                self.turn, self.allow = None, set()
            return self.log.pop(turn, {"reached": {}, "refused": {}})

    def env(self) -> dict:
        """What a task gets so its tools use the proxy (Node 24+ needs NODE_USE_ENV_PROXY)."""
        u = self.url
        return {"HTTPS_PROXY": u, "https_proxy": u, "HTTP_PROXY": u, "http_proxy": u, "ALL_PROXY": u,
                "all_proxy": u, "NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1",
                "NODE_USE_ENV_PROXY": "1"}

    def _count(self, kind: str, host: str, up: int = 0, down: int = 0) -> None:
        host = _clean_host(host)
        with self.g:
            if not self.turn or self.turn not in self.log:
                return
            d = self.log[self.turn][kind]
            if len(d) > 200 and host not in d:
                host = "(more)"
            if kind == "refused":
                d[host] = d.get(host, 0) + 1
            else:
                e = d.setdefault(host, {"n": 0, "up": 0, "down": 0})
                e["n"] += 1
                e["up"] += up
                e["down"] += down

    def _handle(self, c: socket.socket) -> None:
        c.settimeout(20)
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = c.recv(2048)
                if not chunk:
                    return
                head += chunk
                if len(head) > HEAD_MAX:
                    return
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            parts = line.split()
            if len(parts) < 2:
                return
            method, target = parts[0].upper(), parts[1]
            if method != "CONNECT":
                host = urllib.parse.urlsplit(target).hostname or target[:80]
                self._count("refused", str(host).lower())
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            host, _, port = target.rpartition(":")
            host = host.strip("[]").lower().rstrip(".")
            with self.g:
                ok = bool(self.turn) and host in self.allow and port == "443" and self.tunnels < MAX_TUNNELS
            if not ok:
                self._count("refused", host[:120] or "?")
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            try:
                infos = [i for i in self.resolve(host, 443) if self.public(i[4][0])]
            except OSError:
                infos = []
            if not infos:          # unknown, or a name that points into this Mac / the LAN
                self._count("refused", host)
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            u = None
            for fam, typ, proto, _cn, sa in infos:
                try:
                    u = socket.socket(fam, typ, proto)
                    u.settimeout(20)
                    u.connect(sa)
                    break
                except OSError:
                    if u:
                        u.close()
                    u = None
            if u is None:
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            rest = head.split(b"\r\n\r\n", 1)[1]
            with self.g:
                self.tunnels += 1
            try:
                up, down = self._pipe(c, u, rest)
            finally:
                with self.g:
                    self.tunnels -= 1
                u.close()
            self._count("reached", host, up, down)
        except OSError:
            return
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _pipe(self, c: socket.socket, u: socket.socket, rest: bytes) -> tuple[int, int]:
        up = down = 0
        if rest:
            u.sendall(rest)
            up += len(rest)
        c.setblocking(True)
        u.setblocking(True)
        last = time.time()
        while time.time() - last < IDLE_S:
            r, _, _ = select.select([c, u], [], [], 30)
            if not r:
                continue
            for s in r:
                try:
                    data = s.recv(65536)
                except OSError:
                    return up, down
                if not data:
                    return up, down
                last = time.time()
                if s is c:
                    u.sendall(data)
                    up += len(data)
                else:
                    c.sendall(data)
                    down += len(data)
        return up, down


# ------------------------------------------------------------------ local forwarding-proxy block
def _ports_from(text: str, rx: str) -> set[int]:
    import re
    out = set()
    for m in re.finditer(rx, text, re.M):
        if m.group(1).isdigit():
            out.add(int(m.group(1)))
    return out


def listeners() -> set[int] | None:
    """TCP ports something on this machine listens on now, from every user (netstat on macOS, ss on Linux: both list
    sockets of other users and root without privileges) plus lsof; None when none of them can be read."""
    return listen_scan()[0]


def listen_scan() -> tuple[set[int] | None, bool]:
    """(ports, whole_machine): whole_machine is True when netstat (macOS) or ss (Linux) was read, which list every
    user's and root's sockets; lsof alone sees only this user's."""
    ports, sys_ports = _scan()
    return ports, bool(sys_ports)


def _scan() -> tuple[set[int] | None, set[int]]:
    """(all ports seen, the ports netstat/ss listed: empty when they failed or listed nothing)."""
    import shutil
    import subprocess

    def run(cmd, need_ok=False):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return None if need_ok and r.returncode != 0 else r.stdout
    found: set[int] | None = None
    whole: set[int] = set()
    ns = shutil.which("netstat") or ("/usr/sbin/netstat" if os.path.exists("/usr/sbin/netstat") else None)
    if sys.platform == "darwin" and ns:
        out = run([ns, "-anv", "-p", "tcp"], True)      # "tcp4  0  0  127.0.0.1.8080  *.*  LISTEN ..."
        if out is not None:
            found = _ports_from(out, r"^tcp\S*\s+\d+\s+\d+\s+\S*?[.:](\d+)\s+\S+\s+LISTEN")
            whole |= found            # a listing with no listener at all is not believed (format change, failure)
    ss = shutil.which("ss")
    if sys.platform != "darwin" and ss:
        out = run([ss, "-ltnH"], True)                  # "LISTEN 0 128 127.0.0.1:8080 0.0.0.0:*"
        if out is not None:
            got = _ports_from(out, r"^\S+\s+\d+\s+\d+\s+\S*:(\d+)\s")
            found = (found or set()) | got
            whole |= got
    lsof = shutil.which("lsof") or ("/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else None)
    if lsof:
        out = run([lsof, "-nP", "-iTCP", "-sTCP:LISTEN", "-Fn"])
        if out is not None:
            found = (found or set()) | _ports_from(out, r"^n.*:(\d+)$")
    return found, whole


# ports local proxies and tunnels commonly use: always shut to a network-locked task (a proxy started after the task
# began is not in the listener scan)
PROXY_PORTS = (53, 1080, 1086, 1087, 3128, 7890, 7891, 8080, 8118, 8888, 9050, 9150, 10808, 10809)
# of those, the usual dev-server ports: a task's own server listens there (0.2.1, owner 2026-12-25). They are left to
# the task only when the scan read the whole machine and saw Turtle's own listener in it; then a program already
# listening there at the task's start is shut by the scan itself
DEV_PORTS = (8080, 8888)


def block_rules(keep) -> list[str]:
    """SBPL lines for a network-locked task (after its localhost allow): every TCP port that already listens on this
    Mac when the task starts (any user's, root's too) is shut, except
    Turtle's own (model engine, live view tap, browser broker, this proxy).
    A local proxy or tunnel of another program can then not carry the task's data out. Ports a task opens itself
    (its own dev server) stay reachable. DNS on this Mac (port 53) and the common proxy ports are always shut, except
    the dev-server ports 8080 and 8888 when the scan is trusted: it read every user's listeners (netstat/ss, exit 0)
    and listed one of Turtle's own listeners (`keep`; the proxy always listens). 0.2.0 shut 8080/8888 always, so a task's
    own server there was unreachable to its own tests (owner 2026-12-25). Stated residual: a proxy another program
    starts on 8080 or 8888 AFTER the task started is not shut."""
    keep = {int(k) for k in keep if k}
    ports, sys_ports = _scan()
    seen = set(ports) if ports is not None else set()
    # trusted only when netstat/ss itself listed one of Turtle's own listeners (lsof always sees those: same user)
    trusted = bool(keep & sys_ports)
    shut = seen | {53} | set(PROXY_PORTS)
    if trusted:
        shut -= set(DEV_PORTS) - seen
    return [f'(deny network-outbound (remote ip "localhost:{p}"))' for p in sorted(shut - keep)]
