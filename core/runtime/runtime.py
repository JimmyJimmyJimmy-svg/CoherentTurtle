#!/usr/bin/env python3
"""runtime.py — apps Turtle builds use Turtle's own parts on this machine, with no setup: its text model, its picture
model and its headless browser. Each app is served by Turtle on its own local address; the app's page calls them
through a small client (/_turtle/turtle.js). No keys reach the app.

  organism app add <folder> --name NAME [--uses text,images,web]
                                 serve this folder (it holds index.html) as an app that may use those parts; prints
                                 its address. Inside a task this is a request Turtle checks (the folder must be the
                                 organism's or one the owner granted; paid models are never granted by a task)
  organism app list [--json]     the apps, their addresses, what each may use, calls made
  organism app open <id|url> [--json]   make sure Turtle serves the apps, print the app's address
  organism app calls <id> [--json]      the app's last calls to Turtle (proof that the app really calls it)
  organism app set <id> text|images|web on|off      (owner) let the app use that part, or not
  organism app allow <id> paid --daily-tokens N | paid off
                                 (owner) let the app use a paid model when Turtle's model is not on this machine
  organism app revoke <id>       (owner) every part off, the app's access code replaced
  organism app remove <id>       (owner) stop serving it (its folder is left as it is)
  organism app token <id>        (owner, outside tasks) the app's access code, for programs that call its address
  organism app review start|verdict|status <id>   the design check: a separate checker session looks at the app's
                                 screenshots, the builder fixes, until it passes or 4 rounds (docs/APP_DESIGN.md)
  organism app look <file.png> [--ask "..."]     ask a model that can see pictures about a screenshot
  organism app kit <folder>      copy the design kit into <folder>/turtle-ui/ (pages opened without Turtle's address)
  organism app serve | ensure | status [--json]
                                 run the server (foreground) / start it if it is not running / is it running

Security (built apps are untrusted code): loopback only; one port per app (one browser origin per app); the Host must
be that address; API calls need the app's code (an HttpOnly SameSite=Strict cookie set with the app's page, or a
Bearer header) AND, when a browser sends an Origin, the app's own origin, AND on POST the header X-Turtle: 1 (a page
elsewhere cannot send it without a preflight, which is refused: no CORS is ever granted). The app reaches nothing but
the parts below; models, engines and picture models are chosen by Turtle, never by a request. Web reads go through
this server's proxy, which connects only to public internet addresses. Stdlib only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
for _p in ("lib", "core/turtle", "core/model", "core/registry"):
    sys.path.insert(0, str(KIT / _p))
import organism_common as oc  # noqa: E402

USES = ("text", "images", "web")
USE_WORD = {"text": "Turtle's text model", "images": "Turtle's picture model", "web": "Turtle's browser"}
PORT0 = 47810                      # CONVENTIONAL: first app port; each app keeps its port
CHAT_MAX_TOKENS, CHAT_DEFAULT_TOKENS = 4096, 1024
CHAT_MAX_CHARS = 200_000
MAX_BODY = 1 << 20
MINUTE, HOUR = 60, 3600
RATES = {                          # CONVENTIONAL: (calls, per period) per app
    "text": (30, MINUTE),
    "images": (20, HOUR),
    "web": (20, MINUTE),
    "jobs": (120, MINUTE),
}
IMAGE_WAIT_MIN = 30.0
MAX_APPS = 50                      # CONVENTIONAL: each app holds one local port
IMAGES_KEPT = 500                  # per app
WEB_TIMEOUT = 60
TEXT_MAX_CHARS = 40_000
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{6}$")
JOB_RE = re.compile(r"^[0-9a-f]{16}$")
HIDDEN_BUILD = {"node_modules", "__pycache__"}
# Outside apps (Turtle x One, T4): a program on this Mac with its own server (One for Mac) that thinks with Turtle's
# text model. No folder, no page: only the text calls, OpenAI-shaped at /v1/chat/completions too. Registered only by
# the person's pairing in Turtle's window (owner_only), never by a task.
OUTSIDE = {"one": "One"}
GAP_WAIT = 20.0                    # CONVENTIONAL: how long an outside call waits for a gap between a turn's steps
BUSY_RETRY = 10                    # seconds; the Retry-After an outside app gets while the turn holds the model
QUEUE_WAIT = 240.0                 # CONVENTIONAL: an outside call waits this long behind the program's own earlier
                                   # call (measured: a 20 s wait starved a second job). Under 300 s: Node's fetch
                                   # (undici) drops a call with no response headers after 300 s whatever its own
                                   # timeout (measured UND_ERR_HEADERS_TIMEOUT at 301 s); raise once One sets its own
TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
         ".md": "text/plain; charset=utf-8", ".woff2": "font/woff2", ".woff": "font/woff", ".wasm": "application/wasm",
         ".mp3": "audio/mpeg", ".wav": "audio/wav", ".mp4": "video/mp4", ".webm": "video/webm", ".csv": "text/csv"}


# ------------------------------------------------------------------ places
def org_root() -> Path:
    import model as modelmod
    r = modelmod.root_or_none()
    if r is None:
        raise SystemExit("organism app: not inside an organism (set ORGANISM_ROOT or run it in the organism's folder)")
    return r.resolve()


def state_dir(root: Path) -> Path:
    """Private: outside the organism tree; on macOS a task's sandbox cannot write it (owner_seal / access)."""
    import slot as slotmod
    d = slotmod.state_dir(root).resolve() / "runtime"      # (recheck N2) ~/.local may itself be a link
    try:
        d.mkdir(parents=True, exist_ok=True)
        if d.stat().st_mode & 0o077:
            os.chmod(d, 0o700)
    except OSError:          # a task (macOS sandbox) reads it but cannot write it
        pass
    return d


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIRFLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW


def open_dir(path: Path, create: bool = False) -> int:
    """A directory fd reached from / one component at a time without following any link (review B1-B3: this
    process runs outside a task's sandbox, and a task can swap a folder in the organism tree for a link). Raises
    OSError when any component is a link or missing (and create is False)."""
    path = Path(os.path.abspath(path))
    if os.name == "nt":                     # 8.3 short names (C:\\Users\\RUNNER~1 in TEMP) are not followed by the walk
        import winat
        path = Path(winat.long_path(str(path)))
    fd = os.open(path.anchor or "/", DIRFLAGS)          # "/" on POSIX; the drive (C:\\) on Windows
    try:
        for part in path.parts[1:]:
            try:
                nfd = os.open(part, DIRFLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                nfd = os.open(part, DIRFLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def write_in(dfd: int, name: str, data: bytes, mode: int = 0o600) -> None:
    """Write `name` in the directory fd atomically: a new random temp file (O_EXCL|O_NOFOLLOW), then rename over the
    name (a link left at the name is replaced, never followed)."""
    tmp = f".{name}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, mode, dir_fd=dfd)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        raise


def read_in(dfd: int, name: str, limit: int) -> bytes | None:
    """A regular file's bytes (no link followed), or None when it is not one or is larger than limit."""
    import stat
    try:
        fd = os.open(name, os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        return os.read(fd, limit + 1)[:limit]
    finally:
        os.close(fd)


def inbox_dir(root: Path, sub: str) -> int:
    """fd of .organism/runtime/<sub> (requests | answers), where a task asks for an app to be served: the organism
    tree, which a task can write; reached without following links, made when missing."""
    return open_dir(Path(root).resolve() / ".organism" / "runtime" / sub, create=True)


def _rj(p: Path, dflt):
    try:
        j = json.loads(p.read_text())
        return j if isinstance(j, type(dflt)) else dflt
    except (OSError, ValueError):
        return dflt


def _wj(p: Path, obj, mode: int = 0o600) -> None:
    dfd = open_dir(p.parent)
    try:
        write_in(dfd, p.name, (json.dumps(obj, indent=1) + "\n").encode(), mode)
    finally:
        os.close(dfd)


def apps_path(root: Path) -> Path:
    return state_dir(root) / "apps.json"


import contextlib  # noqa: E402


@contextlib.contextmanager
def apps_lock(root: Path):
    """One writer at a time for the app list (the server, the owner's commands)."""
    import fcntl
    fd = os.open(state_dir(root) / "apps.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def load_apps(root: Path) -> dict:
    d = _rj(apps_path(root), {})
    d.setdefault("apps", [])
    return d


# ------------------------------------------------------------------ access codes (review M3a)
# Kept apart from the app list: on macOS a task's sandbox may read Turtle's private state but not this folder
# (access.sandbox_profile denies reading <state>/runtime/keys), so a task cannot take an app's code.
def keys_path(root: Path) -> Path:
    d = state_dir(root) / "keys"
    try:
        d.mkdir(exist_ok=True)
        if d.stat().st_mode & 0o077:
            os.chmod(d, 0o700)
    except OSError:
        pass
    return d / "tokens.json"


def app_token(root: Path, aid: str, new: bool = False) -> str:
    """The app's access code (made the first time; new=True replaces it)."""
    p = keys_path(root)
    with apps_lock(root):
        d = _rj(p, {})
        if new or not isinstance(d.get(aid), str) or len(d[aid]) < 20:
            d[aid] = secrets.token_urlsafe(24)
            _wj(p, d)
        return d[aid]


def peek_token(root: Path, aid: str) -> str | None:
    v = _rj(keys_path(root), {}).get(aid)
    return v if isinstance(v, str) and len(v) >= 20 else None


def drop_token(root: Path, aid: str) -> None:
    p = keys_path(root)
    with apps_lock(root):
        d = _rj(p, {})
        if d.pop(aid, None) is not None:
            _wj(p, d)


def in_task() -> bool:
    try:
        import owner_seal
        return owner_seal.in_session()
    except Exception:      # noqa: BLE001
        return bool(os.environ.get("ORGANISM_TURN") or oc.member_session())


def owner_only(what: str) -> None:
    if in_task():
        raise SystemExit(f"organism app {what} is the owner's (the app's Settings or the owner's own shell), not a task's")


# ------------------------------------------------------------------ registration (single writer: the server, or the owner)
def app_id(name: str, folder: Path) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "app"
    return f"{s}-{hashlib.sha256(str(folder).encode()).hexdigest()[:6]}"


def folder_problem(root: Path, folder: Path) -> str | None:
    """Why this folder cannot be served as an app, or None. The folder must hold index.html, sit inside the organism
    or a folder the owner granted, and not be (or contain) the organism itself, the home folder or Turtle's state."""
    import access
    import slot as slotmod
    try:
        f = folder.resolve(strict=True)
    except OSError:
        return f"{folder} does not exist"
    if not f.is_dir():
        return f"{folder} is not a folder"
    home = Path.home().resolve()
    sd = slotmod.state_dir(root).resolve()
    if f in (home, Path("/")):
        return "the home folder cannot be served as an app; put the app in its own folder"
    if f == root or f in root.parents:
        return "that folder holds the organism; put the app in its own folder"
    if not (f / "index.html").is_file():
        return f"{folder} has no index.html (the app's first page)"
    if sd == f or f in sd.parents or sd in f.parents:
        return "that folder holds Turtle's private state"
    roots = [Path(os.path.realpath(r)) for r in access.allowed_roots(slotmod.state_dir(root), root)]
    inside = [r for r in roots if f == r or r in f.parents]
    if not inside:
        return f"{folder} is not inside the organism or a folder the owner lets Turtle use"
    r = max(inside, key=lambda x: len(x.parts))
    if f == r and r != root:
        return "a whole folder the owner granted cannot be served as an app; put the app in a folder inside it"
    if any(p.startswith(".") or p in HIDDEN_BUILD for p in f.relative_to(r).parts):
        return "apps are not served from hidden folders"
    return None


def free_port(taken: set[int]) -> int:
    for p in range(PORT0, PORT0 + 2000):
        if p in taken:
            continue
        s = socket.socket()
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise SystemExit("no free local port for the app")


def register(root: Path, folder: str, name: str, uses: list[str], by: str) -> dict:
    """Add or update the app for this folder. Returns the app row. Uses the owner turned off stay off; a new use the
    app asks for is on (the owner's own switches still govern: Pictures, Use a browser)."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()[:60]
    if not name:
        raise SystemExit("--name is required (what the app is called in Settings)")
    bad = [u for u in uses if u not in USES]
    if bad:
        raise SystemExit(f"unknown use {bad[0]!r}: text, images or web")
    f = Path(folder)
    if not f.is_absolute():
        raise SystemExit("the app folder must be an absolute path")
    why = folder_problem(root, f)
    if why:
        raise SystemExit(why)
    f = f.resolve()
    with apps_lock(root):
        return _register(root, f, name, uses, by)


def _register(root: Path, f: Path, name: str, uses: list[str], by: str) -> dict:
    d = load_apps(root)
    row = next((a for a in d["apps"] if a.get("dir") == str(f)), None)
    if row is None and by != "owner" and str(f) in (d.get("removed_dirs") or []):
        raise SystemExit("the owner removed this app; only the owner can serve it again (organism app add, outside a task)")
    if row is None and len(d["apps"]) >= MAX_APPS:
        raise SystemExit(f"{MAX_APPS} apps are already served; the owner removes some first (organism app remove)")
    if row is None:
        aid = app_id(name, f)
        ids = {a.get("id") for a in d["apps"]}
        while aid in ids:                    # (review m4) never two apps with one id
            aid = aid.rsplit("-", 1)[0][:33] + "-" + secrets.token_hex(3)
        used = set(d.get("ports_used") or []) | {a.get("port") for a in d["apps"]}
        port = free_port(used)               # (review m5) a port is never given to a second app: each app keeps
        d["ports_used"] = sorted(used | {port})[-5000:]      # its own browser storage
        row = {"id": aid, "dir": str(f), "port": port,
               "created_at": oc.utc_now(), "created_by": by, "granted": {},
               "owner_off": [], "paid": False, "daily_tokens": 0, "revoked": False}
        d["apps"].append(row)
    row["name"] = name
    row["uses"] = sorted(set(uses), key=USES.index)
    for u in row["uses"]:
        if u not in row.get("owner_off", []) and not row.get("revoked"):
            row["granted"][u] = True
        else:
            row["granted"].setdefault(u, False)
    row["updated_at"] = oc.utc_now()
    _wj(apps_path(root), d)
    return row


def public(row: dict, root: Path | None = None, calls: bool = True) -> dict:
    out = {k: row.get(k) for k in ("id", "name", "dir", "uses", "paid", "daily_tokens", "revoked", "created_at",
                                   "created_by", "last_used_at")}
    out["url"] = f"http://127.0.0.1:{row['port']}/"
    out["granted"] = {u: bool((row.get("granted") or {}).get(u)) for u in row.get("uses") or []}
    if calls and root is not None:
        c = {u: 0 for u in USES}
        for x in read_calls(root, row["id"], 5000):
            if x.get("use") in c and x.get("ok"):
                c[x["use"]] += 1
        out["calls"] = c
    return out


def get_app(d: dict, ref: str) -> dict:
    ref = str(ref)
    m = re.match(r"^https?://(?:127\.0\.0\.1|localhost):(\d+)(?:/.*)?$", ref)
    for a in d["apps"]:
        if a.get("id") == ref or (m and a.get("port") == int(m.group(1))):
            return a
    raise SystemExit(f"no app '{ref}' (organism app list)")


# ------------------------------------------------------------------ call log
def calls_path(root: Path, aid: str) -> Path:
    d = state_dir(root) / "calls"
    d.mkdir(exist_ok=True)
    return d / f"{aid}.jsonl"


def log_call(root: Path, aid: str, use: str, ok: bool, ms: int, why: str | None = None, **kw) -> None:
    line = json.dumps({"t": oc.utc_now(), "use": use, "ok": ok, "ms": ms, "why": why, **kw}) + "\n"
    p = calls_path(root, aid)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(line)
    try:
        if p.stat().st_size > 2 << 20:
            keep = p.read_text(errors="replace").splitlines()[-2000:]
            _wj_text(p, "\n".join(keep) + "\n")
    except OSError:
        pass


def _wj_text(p: Path, text: str) -> None:
    dfd = open_dir(p.parent)
    try:
        write_in(dfd, p.name, text.encode())
    finally:
        os.close(dfd)


def read_calls(root: Path, aid: str, n: int = 50) -> list[dict]:
    try:
        lines = calls_path(root, aid).read_text(errors="replace").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ what works now
def caps(root: Path) -> dict:
    try:
        import access
        import slot as slotmod
        return access.caps_on(slotmod.state_dir(root))
    except Exception:      # noqa: BLE001
        return {"pictures": True, "browser": True}


def turn_running(root: Path) -> bool:
    return bool(current_turn(root))


def current_turn(root: Path) -> dict | None:
    """The turtle's running turn (its private record), or None."""
    try:
        import image
        cur = json.loads(image._cur_path(root).read_text())
        return cur if isinstance(cur, dict) and cur.get("status") == "RUNNING" else None
    except Exception:      # noqa: BLE001
        return None


def turn_on_engine(root: Path) -> bool:
    """A running turn thinks with Turtle's own engine: the turtle owns the engine then (it may be switching models),
    so an app waits instead of starting it."""
    cur = current_turn(root)
    return bool(cur) and str(cur.get("pipe") or "").startswith("open")


def text_backend(root: Path) -> dict:
    """Where an app's text goes: Turtle's own engine (on this machine, free) or, when Turtle runs on a hosted model,
    the organism's default open endpoint (paid). {base, key, model, local, why}."""
    import model as modelmod
    ch = modelmod.choice(root)
    if ch:
        try:
            base, key, mname = modelmod.endpoint_of(root, ch)
            return {"base": base.rstrip("/"), "key": key, "model": mname, "local": True, "engine": True}
        except (Exception, SystemExit) as e:      # noqa: BLE001
            return {"why": f"Turtle's model is not set up ({str(e)[:120]})"}
    try:
        eps = json.loads((root / ".organism" / "open_endpoints.json").read_text())
        name = eps.get("default")
        ep = (eps.get("endpoints") or {}).get(name) or {}
        base = ep.get("base_url")
        env = {}
        import local_model
        kenv = ep.get("key_env")
        key = local_model.getenv(root, kenv) if kenv else None
        if base:
            import model_probe
            return {"base": base.rstrip("/"), "key": key, "model": ep.get("model"),
                    "local": bool(model_probe.is_local(base)), "engine": False, "env": env}
    except (OSError, ValueError, Exception):      # noqa: BLE001
        pass
    return {"why": "Turtle has no text model on this machine yet (Settings > Models)"}


def model_limits(root: Path) -> dict:
    """What a caller may send (T4, N2): the context the text model has loaded and the most it writes per answer.
    context_tokens None = not known now (the engine is not running or does not say)."""
    ctx = None
    be = text_backend(root)
    if be.get("base") and be.get("local"):
        try:
            import context_budget
            ctx = context_budget.engine_context(be["base"], be.get("key"))[0]
        except Exception:      # noqa: BLE001
            ctx = None
        if ctx is None and be.get("engine"):
            try:
                import model as modelmod
                ctx = int((modelmod.choice(root) or {}).get("context") or 0) or None
            except Exception:      # noqa: BLE001
                ctx = None
    out = CHAT_MAX_TOKENS if ctx is None else max(256, min(CHAT_MAX_TOKENS, ctx // 4))
    return {"context_tokens": ctx, "max_output_tokens": out}


def register_outside(root: Path, key: str) -> tuple[dict, str]:
    """The person is pairing an outside program (Turtle's window, outside any task). Returns (row, code) for the
    pairing call. The code is a NEXT code: it opens nothing until activate_outside(code), after the program accepted
    the pairing (review T4 M2). A row that is already served keeps serving with its current code meanwhile (a new
    pairing that fails or is abandoned never cuts the paired program off; T4 recheck Major 1). The pairing polls reuse
    the next code; a new pairing after an accepted one gets a new code (m3)."""
    owner_only("pairing")
    if key not in OUTSIDE:
        raise SystemExit(f"unknown outside app {key!r}")
    aid = f"{key}-outside"
    with apps_lock(root):
        d = load_apps(root)
        row = next((a for a in d["apps"] if a.get("id") == aid), None)
        if row is None:
            used = set(d.get("ports_used") or []) | {a.get("port") for a in d["apps"]}
            port = free_port(used)
            d["ports_used"] = sorted(used | {port})[-5000:]
            row = {"id": aid, "outside": True, "dir": None, "port": port, "created_at": oc.utc_now(),
                   "created_by": "owner", "owner_off": [], "paid": False, "daily_tokens": 0, "pending": True,
                   "name": OUTSIDE[key], "uses": ["text"], "granted": {"text": True}, "revoked": False,
                   "updated_at": oc.utc_now()}
            d["apps"].append(row)
            _wj(apps_path(root), d)
    nxt = peek_token(root, aid + "+next")
    return row, nxt or app_token(root, aid + "+next")


def activate_outside(root: Path, key: str, code: str) -> bool:
    """The program accepted the pairing with `code`: that code becomes the row's code and the row is served. A code
    that is not the waiting next code (an unpair and a new pairing ran meanwhile; T4 recheck Minor 3) changes
    nothing."""
    aid = f"{key}-outside"
    with apps_lock(root):
        nxt = peek_token(root, aid + "+next")
        d = load_apps(root)
        row = next((a for a in d["apps"] if a.get("id") == aid), None)
        if row is None or not nxt or not hmac.compare_digest(nxt.encode(), str(code).encode()):
            return False
        kp = keys_path(root)
        t = _rj(kp, {})
        t[aid] = nxt
        t.pop(aid + "+next", None)
        _wj(kp, t)
        row.update(pending=False, revoked=False, granted={"text": True}, owner_off=[], paid=False, daily_tokens=0,
                   updated_at=oc.utc_now())
        _wj(apps_path(root), d)
    kick(root)
    return True


def drop_next_outside(root: Path, key: str) -> None:
    """A pairing attempt ended without being accepted: its next code is gone; a row never served goes too."""
    aid = f"{key}-outside"
    drop_token(root, aid + "+next")
    with apps_lock(root):
        d = load_apps(root)
        n = len(d["apps"])
        d["apps"] = [a for a in d["apps"] if not (a.get("id") == aid and a.get("pending"))]
        if len(d["apps"]) != n:
            _wj(apps_path(root), d)


def remove_outside(root: Path, key: str) -> bool:
    """Unpaired: the outside app's port closes and its code is gone."""
    aid = f"{key}-outside"
    with apps_lock(root):
        d = load_apps(root)
        n = len(d["apps"])
        d["apps"] = [a for a in d["apps"] if a.get("id") != aid]
        if len(d["apps"]) != n:
            _wj(apps_path(root), d)
    drop_token(root, aid)
    drop_token(root, aid + "+next")
    kick(root)
    return True


def use_status(root: Path, row: dict) -> dict:
    out = {}
    c = caps(root)
    for u in row.get("uses") or []:
        granted = bool((row.get("granted") or {}).get(u)) and not row.get("revoked")
        why = None
        if not granted:
            why = "the owner turned this off for this app"
        elif u == "text":
            b = text_backend(root)
            why = b.get("why")
            if not why and row.get("outside") and not b.get("engine"):
                # only Turtle's own engine: the endpoint list is in the organism folder a task can write (review T4 M3)
                why = "Turtle's own model is not set up on this Mac (Settings > Models)"
            elif not why and not b.get("local") and not row.get("paid"):
                why = "Turtle's model is a paid one; the owner has not let this app use it"
        elif u == "images":
            import image
            if not c.get("pictures", True):
                why = "the owner turned pictures off"
            elif not image.enabled(root):
                why = "no picture model is turned on (Settings > Pictures)"
        elif u == "web":
            if not c.get("browser", True):
                why = "the owner turned the browser off"
            elif net_locked(root):
                why = LOCKED_WHY
        out[u] = {"granted": granted, "works": why is None, "why": why}
    return out


LOCKED_WHY = "paused while a task in safe mode runs (it may not reach the internet); try again when it has finished"


def net_locked(root: Path) -> bool:
    """A network-locked turn (safe mode, or one using the person's own browser) is running now. This runtime is
    outside the turn's sandbox, so while it runs nothing here may fetch for anyone: an app port that opened after the
    turn started is not shut to it (review 020 RC B1). Fail closed (core/turtle/taint.locked_turn)."""
    try:
        import taint
        return taint.locked_turn(root) is not None
    except Exception:      # noqa: BLE001 -- cannot tell: locked
        return True


def build_hint(root: Path) -> list[str]:
    """What every session is told (both run modes, core/water/prompt.py): how an app it builds uses Turtle's own parts,
    and how to name the main result. Only the parts that can work on this machine are named."""
    parts = []
    try:
        if not text_backend(root).get("why"):
            parts.append("text: await turtle.chat(\"...\")")
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    c = caps(root)
    try:
        import image
        if c.get("pictures", True) and image.enabled(root):
            parts.append("pictures: (await turtle.image(\"...\")).url")
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    if c.get("browser", True):
        parts.append("web pages: await turtle.web.read(url)")
    out = []
    if parts:
        out.append("- Apps you build can use this machine's own AI with no keys, servers or setup by the owner (never "
                   "ask the owner to install or configure anything for it): make a web app in its own folder with "
                   "index.html, load <script src=\"/_turtle/turtle.js\"></script>, then " + "; ".join(parts) + ". "
                   "Serve it: organism app add <folder> --name \"...\" --uses " +
                   ",".join(u for u, w in (("text", "text:"), ("images", "pictures:"), ("web", "web pages:"))
                            if any(p.startswith(w) for p in parts)) +
                   " (prints its address). Before you finish, prove the app really uses them: an organism browser "
                   "flow on that address that clicks each button that calls Turtle, then organism app calls <id> must "
                   "list those calls as ok (a picture can take many minutes on a slow computer: then the call made and "
                   "the page showing it is waiting is enough). Guide: " + str(KIT / "docs" / "APP_RUNTIME.md"))
    out.append("- If the work has a screen (an app, a tool, a page): design it first, build it with Turtle's bundled "
               "design kit, then have it checked. Write DESIGN.md in its folder (who it is for, the screens with one "
               "main action each, the empty, loading and error states in plain words); in the page load "
               "<link rel=\"stylesheet\" href=\"/_turtle/ui/turtle-ui.css\"> (calm Apple-like look, works offline; "
               "plain HTML is styled; never a UI kit, font or icons from the internet); make ?state=full "
               "(realistic content, one long name), ?state=empty, ?state=loading and ?state=error show those screens. Serve it with organism app add (--uses none "
               "when it needs no AI). When it works, run organism app review start <id> and end your session: a "
               "separate checker session looks at its screenshots and its findings come back to you as a task, "
               "until it passes. Guide: " + str(KIT / "docs" / "APP_DESIGN.md"))
    out.append("- End your last message with one line 'Main result: <absolute path of the main file, or the app's "
               "address>' (what the owner should open first).")
    return out


# ------------------------------------------------------------------ the server
class Limits:
    def __init__(self):
        self.lock = threading.Lock()
        self.hits: dict = {}
        self.sems: dict = {}

    def allow(self, aid: str, use: str) -> bool:
        n, per = RATES[use]
        now = time.time()
        with self.lock:
            h = [t for t in self.hits.get((aid, use), []) if now - t < per]
            if len(h) >= n:
                self.hits[(aid, use)] = h
                return False
            h.append(now)
            self.hits[(aid, use)] = h
            return True

    def sem(self, aid: str, use: str) -> threading.Semaphore:
        with self.lock:
            return self.sems.setdefault((aid, use), threading.Semaphore(1))


class Runtime:
    def __init__(self, root: Path):
        self.root = root
        self.sd = state_dir(root)
        self.limits = Limits()
        self.servers: dict[str, ThreadingHTTPServer] = {}
        self.lock = threading.RLock()
        self.engine_starting = threading.Event()
        self.outside_lock = threading.Lock()      # one outside program's call at a time (D-T4)
        self.jobs: dict[str, dict] = {}
        self.jobq: list[str] = []
        self.job_cv = threading.Condition()
        self.proxy_port: int | None = None
        self.stop = threading.Event()
        self.touched: dict = {}
        self.unserved: set = set()
        self.load_jobs()

    # apps ----------------------------------------------------------
    def apps(self) -> dict:
        return load_apps(self.root)

    def app(self, aid: str) -> dict | None:
        return next((a for a in self.apps()["apps"] if a.get("id") == aid), None)

    def sync(self) -> None:
        """Serve every app in the list on its port; stop serving removed ones; answer registration requests."""
        self.take_requests()
        d = self.apps()
        want = {}
        for a in d["apps"]:
            if a.get("outside"):
                if not a.get("pending"):
                    want[a["id"]] = a
                continue
            why = folder_problem(self.root, Path(a["dir"]))      # checked again every time (review B1)
            if why is None and Path(a["dir"]).resolve() == Path(a["dir"]):
                want[a["id"]] = a
            elif a["id"] not in self.unserved:
                self.unserved.add(a["id"])
                print(f"runtime: app {a['id']} is not served: {why or 'its folder was replaced'}", flush=True)
        with self.lock:
            for aid in list(self.servers):
                if aid not in want or want[aid]["port"] != self.servers[aid].server_address[1]:
                    srv = self.servers.pop(aid)
                    threading.Thread(target=srv.shutdown, daemon=True).start()
            for aid, a in want.items():
                if aid in self.servers:
                    continue
                try:
                    srv = ThreadingHTTPServer(("127.0.0.1", int(a["port"])), make_handler(self, aid))
                except OSError as e:
                    print(f"runtime: app {aid}: port {a['port']} is taken ({e}); trying another", flush=True)
                    self.move_port(aid)
                    continue
                srv.daemon_threads = True
                self.servers[aid] = srv
                threading.Thread(target=srv.serve_forever, daemon=True, name=f"app-{aid}").start()
        self.write_status()

    def move_port(self, aid: str) -> None:
        with apps_lock(self.root):
            d = self.apps()
            row = next((a for a in d["apps"] if a["id"] == aid), None)
            if row:
                row["port"] = free_port({a.get("port") for a in d["apps"]} | {row["port"]})
                _wj(apps_path(self.root), d)

    def write_status(self) -> None:
        _wj(self.sd / "server.json", {"pid": os.getpid(), "updated_at": oc.utc_now(),
                                      "ports": {aid: s.server_address[1] for aid, s in self.servers.items()},
                                      "proxy_port": self.proxy_port})

    def take_requests(self) -> None:
        """Answer the tasks' requests to serve an app. The folders are in the organism tree, which a task can write:
        every read, write and delete goes through directory fds reached without following links (review B2/B3)."""
        rq = an = -1
        try:
            rq = inbox_dir(self.root, "requests")
            an = inbox_dir(self.root, "answers")
        except OSError as e:
            for fd in (rq, an):
                if fd >= 0:
                    os.close(fd)                     # (recheck N1) never leak the one that opened
            if not getattr(self, "said_inbox", False):
                self.said_inbox = True
                print(f"runtime: the request folder is not usable ({e}); requests are not read", flush=True)
            return
        self.said_inbox = False
        try:
            names = sorted(n for n in os.listdir(rq) if n.endswith(".json") and not n.startswith("."))[:20]
            for name in names:
                rid = name[:-5]
                raw = read_in(rq, name, 8192)
                try:
                    os.unlink(name, dir_fd=rq)          # the entry itself (a link is removed, never followed)
                except OSError:
                    pass
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", rid):
                    continue
                try:
                    if raw is None:
                        raise ValueError("malformed request (not a small regular file)")
                    q = json.loads(raw)
                    if not isinstance(q, dict):
                        raise ValueError("malformed request")
                    uses = q.get("uses") or []
                    if not isinstance(uses, list):
                        raise ValueError("uses must be a list")
                    if net_locked(self.root):    # (review 020 RC B1) a new port a locked task asked for: never
                        raise ValueError("a task in safe mode cannot ask Turtle to serve an app; the person adds it "
                                         "(organism app add) after the task has finished")
                    row = register(self.root, str(q.get("dir") or ""), str(q.get("name") or ""),
                                   [str(u) for u in uses], by=f"task:{str(q.get('by') or '?')[:64]}")
                    ans = {"ok": True, "app": public(row, calls=False)}
                except (SystemExit, ValueError, OSError) as e:
                    ans = {"ok": False, "error": str(e)[:300]}
                try:
                    write_in(an, f"{rid}.json", json.dumps(ans).encode(), 0o644)
                except OSError:
                    pass
            for name in os.listdir(an):                  # answers nobody read
                try:
                    st = os.stat(name, dir_fd=an, follow_symlinks=False)
                    if time.time() - st.st_mtime > 3600:
                        os.unlink(name, dir_fd=an)
                except OSError:
                    pass
        finally:
            os.close(rq)
            os.close(an)

    # pictures ------------------------------------------------------
    def jobs_file(self) -> Path:
        return self.sd / "image_jobs.json"

    def load_jobs(self) -> None:
        d = _rj(self.jobs_file(), {})
        for jid, j in (d.get("jobs") or {}).items():
            if isinstance(j, dict) and JOB_RE.match(jid):
                if j.get("status") in ("waiting", "making"):
                    j.update(status="waiting", why="Turtle restarted; it is made again")
                    self.jobq.append(jid)
                self.jobs[jid] = j

    def save_jobs(self) -> None:
        with self.job_cv:
            keep = sorted(self.jobs.items(), key=lambda kv: kv[1].get("created_at", ""))[-2000:]
            _wj(self.jobs_file(), {"jobs": dict(keep)})

    def add_job(self, aid: str, body: dict) -> dict:
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("prompt is required: describe the picture")
        given = {}
        for k, lo, hi in (("width", 256, 1536), ("height", 256, 1536), ("steps", 1, 60), ("seed", 0, 2 ** 31 - 1)):
            v = body.get(k)
            if v is not None:
                given[k] = int(min(hi, max(lo, int(v))))
        if body.get("negative"):
            given["negative"] = str(body["negative"])[:1000]
        with self.job_cv:
            mine = [j for j in self.jobs.values() if j.get("app") == aid and j.get("status") in ("waiting", "making")]
            if len(mine) >= 8:
                raise OverflowError("8 pictures are already waiting for this app")
            jid = secrets.token_hex(8)
            j = {"id": jid, "app": aid, "prompt": prompt[:4000], "given": given, "status": "waiting",
                 "why": "in line", "created_at": oc.utc_now()}
            self.jobs[jid] = j
            self.jobq.append(jid)
            self.job_cv.notify_all()
        self.save_jobs()
        return j

    def image_worker(self) -> None:
        while not self.stop.is_set():
            with self.job_cv:
                while not self.jobq and not self.stop.is_set():
                    self.job_cv.wait(5)
                if self.stop.is_set():
                    return
                jid = self.jobq.pop(0)
                j = self.jobs.get(jid)
            if not j:
                continue
            t0 = time.time()
            try:
                self.make_one(j)
            except (Exception, SystemExit) as e:      # noqa: BLE001
                j.update(status="failed", why=f"{type(e).__name__}: {str(e)[:200]}")
            self.save_jobs()
            log_call(self.root, j["app"], "images", j.get("status") == "done", int((time.time() - t0) * 1000),
                     None if j.get("status") == "done" else j.get("why"), job=jid)

    def make_one(self, j: dict) -> None:
        import image
        import model as modelmod
        import organism_proc as proc
        import slot as slotmod
        row = self.app(j["app"])
        st = use_status(self.root, row or {"uses": []}).get("images") if row else None
        if not st or not st["works"]:
            j.update(status="failed", why=(st or {}).get("why") or "the app was removed")
            return
        mid = image.enabled(self.root)[0]
        try:
            need = int(image.resolve(mid).get("mem_mb") or 0)
        except SystemExit as e:
            j.update(status="failed", why=str(e)[:200])
            return

        def free() -> int:
            return int(proc.memory().get("available_mb") or 0)
        holder = None
        deadline = time.time() + IMAGE_WAIT_MIN * 60
        stopped_text = False
        while True:
            if self.stop.is_set():
                return
            holder = slotmod.try_take(self.root, f"image app:{j['app']}", j["id"])
            if holder is not None:
                if free() < need and not turn_running(self.root) and not stopped_text:
                    try:
                        modelmod.stop_ours(self.root)        # as the picture step does: the text model makes room
                        stopped_text = True
                    except (Exception, SystemExit):      # noqa: BLE001
                        pass
                break
            if free() >= need + 512:      # a task holds the machine but there is room: make it alongside
                break
            j.update(why="waiting: Turtle is busy with a task")
            if time.time() > deadline:
                j.update(status="failed", why=f"Turtle was busy for {IMAGE_WAIT_MIN:.0f} minutes; ask again later")
                return
            time.sleep(5)
        try:
            out_dir = self.sd / "files" / j["app"]
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / f"{j['id']}.png"
            log = self.sd / "logs" / f"image-{j['id']}.log"
            log.parent.mkdir(exist_ok=True)
            j.update(status="making", why=None, started_at=oc.utc_now(), log=str(log))
            self.save_jobs()
            res = image.make(j["prompt"], mid, j.get("given") or {}, out, log, timeout=1800,
                             should_stop=lambda: self.stop.is_set())
            if res.get("ok") and out.is_file():
                j.update(status="done", url=f"/_turtle/files/{j['id']}.png", seconds=res.get("seconds"),
                         ended_at=oc.utc_now())
                self.prune_images(j["app"])
            else:
                j.update(status="failed", why=str(res.get("error") or "the picture was not made")[:300],
                         ended_at=oc.utc_now())
        finally:
            if holder is not None:
                holder.release()

    def prune_images(self, aid: str) -> None:
        d = self.sd / "files" / aid
        fs = sorted(d.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for p in fs[:-IMAGES_KEPT]:
            p.unlink(missing_ok=True)

    # text ----------------------------------------------------------
    def turn_gap(self, wait: float | None = None) -> bool:
        """True when no turn thinks with the engine, or the running one is between two model requests (its tap says
        no request is in flight). Waits up to `wait` seconds for such a gap. No tap (live view off, an older turn):
        never a gap while the turn runs (the outside app waits for the turn to end)."""
        import model_live
        end = time.time() + (GAP_WAIT if wait is None else wait)
        while True:
            if not turn_on_engine(self.root):
                return True
            try:
                tf = model_live.tap_file(self.root)
                t = json.loads(tf.read_text())
                import sense
                began = sense._ts((current_turn(self.root) or {}).get("started_at")) or time.time()
                # the tap of THIS turn (written after the turn began; it starts at requests 0), between two requests
                if isinstance(t, dict) and tf.stat().st_mtime >= began and t.get("requests") and not t.get("in_flight"):
                    return True
            except (OSError, ValueError, TypeError):
                pass
            if time.time() >= end:
                return False
            time.sleep(0.5)

    def ensure_engine(self) -> str | None:
        """Start Turtle's engine when nothing runs it (not while a task runs: the turtle owns it then). Returns None
        when it answers, else what the app is told."""
        import model as modelmod
        import model_probe
        ch = modelmod.choice(self.root)
        if not ch:
            return "Turtle has no model on this machine yet"
        base, key, _m = modelmod.endpoint_of(self.root, ch)
        if model_probe.models(base, key)[0] == 200:
            return None
        if turn_on_engine(self.root):
            return "Turtle's model is busy with a task; try again in a minute"
        if not self.engine_starting.is_set():
            self.engine_starting.set()

            def go():
                try:
                    env = clean_env(self.root)
                    subprocess.run([sys.executable, "-B", str(KIT / "core" / "model" / "model.py"), "start",
                                    "--timeout", "600"], cwd=str(self.root), env=env, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=700)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                finally:
                    self.engine_starting.clear()
            threading.Thread(target=go, daemon=True).start()
        return "starting Turtle's model; try again in a moment"

    def daily_used(self, aid: str) -> int:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        d = _rj(self.sd / "paid_tokens.json", {})
        return int((d.get(day) or {}).get(aid) or 0)

    def add_daily(self, aid: str, n: int) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        with self.lock:
            d = _rj(self.sd / "paid_tokens.json", {})
            d = {day: d.get(day) or {}}
            d[day][aid] = int(d[day].get(aid) or 0) + int(n)
            _wj(self.sd / "paid_tokens.json", d)

    # web -----------------------------------------------------------
    def start_proxy(self) -> None:
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(64)
        self.proxy_port = srv.getsockname()[1]
        threading.Thread(target=proxy_loop, args=(srv, self.stop, self.root), daemon=True, name="web-proxy").start()


def clean_env(root: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in (*oc.SESSION_MARKERS, "ORGANISM_TURN", "ORGANISM_MEMBER")
           and not k.startswith("WATERING_")}
    env["ORGANISM_ROOT"] = str(root)
    return env


# ------------------------------------------------------------------ the web proxy: public internet addresses only
NOT_PUBLIC6 = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "::/96", "2002::/16")]   # (m9)
# NAT64 and 6to4 / IPv4-compatible forms can carry a private IPv4 address inside a "global" IPv6 one


def public_addr(host: str, port: int) -> tuple | None:
    """The first address of host that is a public internet address (resolved once here; the connection goes to that
    address, so a name cannot be re-pointed at this machine or the local network in between)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return None
    for fam, _t, _p, _c, sa in infos:
        try:
            ip = ipaddress.ip_address(sa[0].split("%")[0])
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or any(ip in n for n in NOT_PUBLIC6):
            return None                  # any non-public answer: refuse the name (no mixed answers)
    for fam, _t, _p, _c, sa in infos:
        return fam, sa
    return None


def proxy_loop(srv: socket.socket, stop: threading.Event, root: Path | None = None) -> None:
    srv.settimeout(1.0)
    while not stop.is_set():
        try:
            c, _a = srv.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        threading.Thread(target=proxy_one, args=(c, root), daemon=True).start()


def _pipe(a: socket.socket, b: socket.socket, limit: int = 200 << 20) -> None:
    moved = 0
    socks = [a, b]
    try:
        while moved < limit:
            r, _w, _x = select.select(socks, [], [], 60)
            if not r:
                return
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
                moved += len(data)
    except OSError:
        return


def proxy_one(c: socket.socket, root: Path | None = None) -> None:
    c.settimeout(30)
    up = None
    try:
        if root is not None and net_locked(root):   # (review 020 RC B1) a locked task must not find this port
            msg = (LOCKED_WHY + "\r\n").encode()
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nX-Turtle-Refused: safe-mode\r\n"
                      b"Connection: close\r\nContent-Length: " + str(len(msg)).encode() + b"\r\n\r\n" + msg)
            return
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 65536:
            chunk = c.recv(4096)
            if not chunk:
                return
            head += chunk
        line, _, rest = head.partition(b"\r\n")
        parts = line.decode("latin-1").split(" ")
        if len(parts) != 3:
            return
        method, target, ver = parts
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            host = host.strip("[]")
            port = int(port) if port.isdigit() else 443
        else:
            u = urllib.parse.urlsplit(target)
            if u.scheme != "http" or not u.hostname:
                c.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                return
            host, port = u.hostname, u.port or 80
        dest = public_addr(host, port)
        if dest is None:
            msg = b"only public internet addresses can be opened.\r\n"
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nX-Turtle-Refused: not-public\r\n"
                      b"Connection: close\r\nContent-Length: " + str(len(msg)).encode() + b"\r\n\r\n" + msg)
            return
        up = socket.socket(dest[0], socket.SOCK_STREAM)
        up.settimeout(30)
        up.connect(dest[1])
        if method == "CONNECT":
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            body_start = head.split(b"\r\n\r\n", 1)[1]
            if body_start:
                up.sendall(body_start)
        else:
            u = urllib.parse.urlsplit(target)
            path = (u.path or "/") + ("?" + u.query if u.query else "")
            hdrs = rest.split(b"\r\n\r\n", 1)
            lines = [h for h in hdrs[0].split(b"\r\n") if h and not h.lower().startswith((b"proxy-", b"connection:"))]
            up.sendall(f"{method} {path} {ver}\r\n".encode("latin-1") + b"\r\n".join(lines)
                       + b"\r\nConnection: close\r\n\r\n" + (hdrs[1] if len(hdrs) > 1 else b""))
        c.settimeout(None)
        up.settimeout(None)
        _pipe(c, up)
    except (OSError, ValueError):
        return
    finally:
        for s in (c, up):
            try:
                if s:
                    s.close()
            except OSError:
                pass


# ------------------------------------------------------------------ per-app HTTP handler
CLIENT_JS = (HERE / "turtle.js")
# the design kit (docs/APP_DESIGN.md): fixed names only, read from the toolkit (never from the app or the organism)
UI_DIR = HERE / "ui"
UI_FILES = {"turtle-ui.css": ".css", "pico.min.css": ".css", "starter.html": ".html", "LICENSE-pico.md": ".txt"}


def make_handler(rt: Runtime, aid: str):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Turtle"
        timeout = 120                         # (review m8) a slow or silent client does not hold a thread forever
        sys_version = ""

        def log_message(self, *a):
            pass

        # -- answers
        def send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def js(self, code: int, obj, extra: dict | None = None):
            self.send(code, json.dumps(obj).encode(), "application/json", extra)

        def err(self, code: int, msg: str, extra: dict | None = None):
            self.js(code, {"error": {"message": msg}}, extra)

        # -- checks
        def row(self) -> dict | None:
            return rt.app(aid)

        def host_ok(self, row: dict) -> bool:
            h = (self.headers.get("Host") or "").lower()
            return h in (f"127.0.0.1:{row['port']}", f"localhost:{row['port']}")

        def origin_ok(self, row: dict) -> bool:
            o = self.headers.get("Origin")
            return o is None or o in (f"http://127.0.0.1:{row['port']}", f"http://localhost:{row['port']}")

        def authed(self, row: dict) -> bool:
            want = peek_token(rt.root, aid) or ""
            if not want or row.get("revoked") or row.get("pending"):
                return False
            a = self.headers.get("Authorization") or ""
            if a.startswith("Bearer ") and hmac.compare_digest(a[7:].strip().encode(), want.encode()):
                return True
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == cookie_name(aid) and hmac.compare_digest(v.encode(), want.encode()):
                    return True
            return False

        def body(self) -> dict:
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("send the body with a Content-Length")
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > MAX_BODY:
                raise ValueError("the body is too large")
            raw = self.rfile.read(n) if n else b"{}"
            j = json.loads(raw or b"{}")
            if not isinstance(j, dict):
                raise ValueError("the body must be a JSON object")
            return j

        # -- routes
        def do_OPTIONS(self):
            self.close_connection = True
            self.err(403, "requests from other pages are not accepted")

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            row = self.row()
            if row is None:
                return self.err(404, "this app is no longer served")
            if not self.host_ok(row):
                return self.err(421, "wrong address")
            path = urllib.parse.urlsplit(self.path).path
            if path == "/_turtle/turtle.js":
                return self.send(200, CLIENT_JS.read_bytes(), TYPES[".js"])
            if path.startswith("/_turtle/ui/"):
                name = path[len("/_turtle/ui/"):]
                if name in UI_FILES and (UI_DIR / name).is_file():
                    return self.send(200, (UI_DIR / name).read_bytes(), TYPES.get(UI_FILES[name], "text/plain; charset=utf-8"))
                return self.err(404, "no such file in Turtle's design kit")
            if path.startswith("/_turtle/"):
                if not self.origin_ok(row) or not self.authed(row):
                    return self.err(401, "open this app from Turtle (its address), not from a file or another page")
                if path == "/_turtle/v1/status":
                    return self.js(200, {"app": aid, "name": row.get("name"), "uses": use_status(rt.root, row),
                                         **model_limits(rt.root),
                                         **({"jobs": 1} if row.get("outside") and not self.jobs_ok(row) else {})})
                if row.get("outside") and (path == "/_turtle/v1/jobs" or path.startswith("/_turtle/v1/jobs/")):
                    return self.jobs_get(row, path)
                m = re.fullmatch(r"/_turtle/v1/images/([0-9a-f]{16})", path)
                if m:
                    j = rt.jobs.get(m.group(1))
                    if not j or j.get("app") != aid:
                        return self.err(404, "no such picture")
                    out = {k: j.get(k) for k in ("id", "status", "why", "url", "seconds", "prompt")}
                    if j.get("status") == "making" and j.get("log"):
                        try:
                            import image
                            out["progress"] = image.progress_of(Path(j["log"]))
                        except Exception:      # noqa: BLE001
                            pass
                    return self.js(200, out)
                m = re.fullmatch(r"/_turtle/files/([0-9a-f]{16})\.png", path)
                if m:
                    f = rt.sd / "files" / aid / f"{m.group(1)}.png"
                    if f.is_file():
                        return self.send(200, f.read_bytes(), "image/png")
                    return self.err(404, "no such file")
                return self.err(404, "no such Turtle call")
            if row.get("outside"):
                return self.err(404, "not found")
            return self.static(row, path)

        def static(self, row: dict, path: str):
            """A file of the app's folder. Opened from / one component at a time with O_NOFOLLOW (review B1: a task can
            swap the folder, or a folder above it, for a link after the app was added): no link is ever followed, so
            nothing outside the folder can be served. Links inside an app are not served either."""
            import stat
            rel = urllib.parse.unquote(path).lstrip("/")
            parts = [p for p in rel.split("/") if p]
            # case-folded: on a case-insensitive volume (Windows, default macOS) NODE_MODULES opens node_modules
            if any(p.startswith(".") or p.casefold() in HIDDEN_BUILD or "\x00" in p or "\\" in p for p in parts):
                return self.err(404, "not found")
            try:
                dfd = open_dir(Path(row["dir"]))
            except OSError:
                return self.err(404, "this app's folder is gone or was replaced")
            fd = -1
            try:
                for i, part in enumerate(parts):
                    try:
                        nfd = os.open(part, DIRFLAGS, dir_fd=dfd)
                    except NotADirectoryError:
                        if i != len(parts) - 1:
                            return self.err(404, "not found")
                        fd = os.open(part, os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
                        break
                    os.close(dfd)
                    dfd = nfd
                if fd < 0:                                   # a folder: its index.html
                    if parts and not path.endswith("/"):
                        return self.send(301, b"", "text/plain", {"Location": path + "/"})
                    fd = os.open("index.html", os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
                    name = "index.html"
                else:
                    name = parts[-1]
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:     # (recheck) a hard link may name any file
                    return self.err(404, "not found")
                if st.st_size > 200 << 20:
                    return self.err(413, "file too large")
                ext = Path(name).suffix.lower()
                ctype = TYPES.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
                extra = {}
                if ext in (".html", ".htm"):
                    extra["Set-Cookie"] = (f"{cookie_name(aid)}={app_token(rt.root, aid)}; Path=/; HttpOnly; SameSite=Strict"
                                           if not row.get("revoked") else f"{cookie_name(aid)}=; Path=/; Max-Age=0")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(st.st_size))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                for k, v in extra.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    left = st.st_size
                    while left > 0:
                        b = os.read(fd, min(1 << 20, left))
                        if not b:
                            break
                        self.wfile.write(b)
                        left -= len(b)
            except OSError:
                return self.err(404, "not found")
            finally:
                os.close(dfd)
                if fd >= 0:
                    os.close(fd)

        def do_POST(self):
            row = self.row()
            if row is None:
                return self.err(404, "this app is no longer served")
            if not self.host_ok(row):
                return self.err(421, "wrong address")
            if not self.origin_ok(row) or self.headers.get("X-Turtle") != "1" or not self.authed(row):
                self.close_connection = True
                return self.err(401, "open this app from Turtle (its address), not from a file or another page")
            path = urllib.parse.urlsplit(self.path).path
            if row.get("outside") and (path == "/_turtle/v1/jobs" or path.startswith("/_turtle/v1/jobs/")):
                return self.jobs_post(row, path)
            use = {"/_turtle/v1/chat": "text", "/_turtle/v1/images": "images", "/_turtle/v1/web/read": "web"}.get(path)
            if row.get("outside"):         # an outside app: text only, also at the OpenAI path its server calls
                use = "text" if path in ("/_turtle/v1/chat", "/v1/chat/completions") else None
            if use is None:
                return self.err(404, "no such Turtle call")
            try:
                b = self.body()
            except (ValueError, json.JSONDecodeError) as e:
                self.close_connection = True
                return self.err(400, str(e)[:200])
            st = use_status(rt.root, row).get(use)
            if st is None:
                return self.err(403, f"this app did not ask to use {USE_WORD[use]} (organism app add ... --uses {use})")
            if not st["works"]:
                return self.err(403, st["why"])
            if not rt.limits.allow(aid, use):
                return self.err(429, "too many calls; wait a little", {"Retry-After": "20"})
            self.touch()
            t0 = time.time()
            if use == "images":
                try:
                    j = rt.add_job(aid, b)
                except OverflowError as e:
                    if "waiting" in str(e):
                        return self.err(429, str(e))
                    return self.err(400, "a number is out of range")
                except (ValueError, TypeError) as e:
                    return self.err(400, str(e)[:200])
                return self.js(202, {"id": j["id"], "status": j["status"], "why": j["why"]})
            if use == "web":
                return self.web(row, b, t0)
            return self.chat(row, b, t0)

        # -- One's jobs (docs/ONE_JOBS.md v0.2): the paired outside app hands Turtle its AI features
        def jobs_ok(self, row: dict) -> str | None:
            g = (row.get("granted") or {})
            if row.get("revoked") or not g.get("text"):
                return "the person turned Turtle's model off for One"
            return None

        def job_err(self, e) -> None:
            self.js(e.http, {"error": {"code": e.code, "message": e.message}})

        def jobs_get(self, row: dict, path: str):
            import one_jobs
            if path == "/_turtle/v1/jobs":
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                since, feat = (q.get("since") or [""])[0], (q.get("feature") or [""])[0]
                out = [one_jobs.public(j) for j in one_jobs.all_jobs(rt.root) if j.get("app") == aid
                       and (not since or str(j.get("queued_at") or "") >= since)
                       and (not feat or j.get("feature") == feat)]
                return self.js(200, {"jobs": out[-200:]})
            m = re.fullmatch(r"/_turtle/v1/jobs/([0-9a-f]{16})", path)
            j = one_jobs.load(rt.root, m.group(1)) if m else None
            if not j or j.get("app") != aid:
                return self.js(404, {"error": {"code": "not_found", "message": "Turtle does not know this job (was "
                                                                              "Turtle restarted, or is it older than "
                                                                              "7 days?)"}})
            return self.js(200, one_jobs.public(j))

        def jobs_post(self, row: dict, path: str):
            import one_jobs
            m = re.fullmatch(r"/_turtle/v1/jobs/([0-9a-f]{16})/cancel", path)
            if m:
                j = one_jobs.cancel(rt.root, aid, m.group(1))
                if not j:
                    return self.js(404, {"error": {"code": "not_found", "message": "Turtle does not know this job"}})
                return self.js(200, one_jobs.public(j))
            if path != "/_turtle/v1/jobs":
                return self.err(404, "no such Turtle call")
            why = self.jobs_ok(row)
            if why:
                return self.js(403, {"error": {"code": "not_connected", "message": why}})
            if not rt.limits.allow(aid, "jobs"):
                return self.js(429, {"error": {"code": "busy", "message": "too many jobs at once; wait a little"}},
                               {"Retry-After": "20"})
            try:
                if self.headers.get("Transfer-Encoding"):
                    raise ValueError("send the body with a Content-Length")
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > one_jobs.MAX_BODY:
                    self.close_connection = True
                    return self.js(413, {"error": {"code": "too_large", "message": "the job is too large (24 MB at "
                                                                                   "most, pictures included)"}})
                b = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(b, dict):
                    raise ValueError("the body must be a JSON object")
            except (ValueError, json.JSONDecodeError) as e:
                self.close_connection = True
                return self.js(400, {"error": {"code": "refused", "message": str(e)[:200]}})
            self.touch()
            try:
                j, created = one_jobs.submit(rt.root, aid, b)
            except one_jobs.JobError as e:
                return self.job_err(e)
            if created and j.get("kind") == "task":
                one_jobs.kick_loop(rt.root)          # the loop queues it as the person's request
            return self.js(202, {"id": j["id"], "status": j["status"], "position": one_jobs.position(rt.root, j)})

        def touch(self):
            now = time.time()
            if now - rt.touched.get(aid, 0) < 60:
                return
            rt.touched[aid] = now
            try:
                with apps_lock(rt.root):
                    d = rt.apps()
                    r = next((a for a in d["apps"] if a["id"] == aid), None)
                    if r is not None:
                        r["last_used_at"] = oc.utc_now()
                        _wj(apps_path(rt.root), d)
            except OSError:
                pass

        # -- text
        def chat(self, row: dict, b: dict, t0: float):
            be = text_backend(rt.root)
            if be.get("why"):
                log_call(rt.root, aid, "text", False, 0, be["why"])
                return self.err(503, be["why"])
            if not be.get("local"):
                cap = int(row.get("daily_tokens") or 0)
                if not row.get("paid") or rt.daily_used(aid) >= cap:
                    why = "this app's daily allowance on the paid model is used up" if row.get("paid") else \
                        "Turtle's model is a paid one; the owner has not let this app use it"
                    log_call(rt.root, aid, "text", False, 0, why)
                    return self.err(403, why)
            try:
                req = chat_request(b, be)
            except (ValueError, TypeError, OverflowError) as e:
                return self.err(400, str(e)[:200] or "bad request")
            if row.get("outside"):
                req["max_tokens"] = min(req["max_tokens"], model_limits(rt.root)["max_output_tokens"])
                return self.outside_chat(be, req, t0)
            if be.get("engine"):
                why = rt.ensure_engine()
                if why:
                    log_call(rt.root, aid, "text", False, 0, why)
                    return self.err(503, why, {"Retry-After": "10"})
            sem = rt.limits.sem(aid, "text")
            if not sem.acquire(timeout=300):
                return self.err(429, "the app's earlier text calls are still running", {"Retry-After": "10"})
            try:
                self.relay(be, req, t0, paid=not be.get("local"), retry_unthought=bool(row.get("outside")))
            finally:
                sem.release()

        def outside_chat(self, be: dict, req: dict, t0: float):
            """D-T4: an outside program's call (One's teammates) waits for Turtle's current step: one outside call at a
            time, sent only while no turn thinks with the engine or the turn is between two model requests (checked
            again after the lock is held, review T4 M1). The engine has one slot: a call sent in a gap delays the
            turn's next request by one answer (and the turn re-reads its prompt); the turn is never interrupted."""
            if not rt.outside_lock.acquire(timeout=QUEUE_WAIT):
                log_call(rt.root, aid, "text", False, 0, "waiting for another call from this program")
                return self.err(503, "Turtle is busy on this Mac; ask again in a moment", {"Retry-After": str(BUSY_RETRY)})
            try:
                if not rt.turn_gap():
                    log_call(rt.root, aid, "text", False, 0, "waiting for Turtle's task")
                    return self.err(503, "Turtle is busy with a task on this Mac; ask again in a moment",
                                    {"Retry-After": str(BUSY_RETRY)})
                why = rt.ensure_engine()
                if why:
                    log_call(rt.root, aid, "text", False, 0, why)
                    return self.err(503, why, {"Retry-After": str(BUSY_RETRY)})
                self.relay(be, req, t0, paid=False, retry_unthought=True)
            finally:
                rt.outside_lock.release()

        def relay(self, be: dict, req: dict, t0: float, paid: bool, retry_unthought: bool = False):
            u = urllib.parse.urlsplit(be["base"])
            conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            hd = {"Content-Type": "application/json"}
            if be.get("key"):
                hd["Authorization"] = "Bearer " + be["key"]
            body = json.dumps(req).encode()
            try:
                c = conn_cls(u.hostname, u.port, timeout=3600)     # a slow computer can take many minutes to answer
                c.request("POST", u.path.rstrip("/") + "/chat/completions", body=body, headers=hd)
                r = c.getresponse()
            except socket.timeout:
                log_call(rt.root, aid, "text", False, int((time.time() - t0) * 1000), "took too long")
                return self.err(504, "Turtle's model took too long to answer; ask for a shorter answer")
            except OSError:
                log_call(rt.root, aid, "text", False, int((time.time() - t0) * 1000), "model not answering")
                return self.err(503, "Turtle's model is not answering; try again in a moment", {"Retry-After": "10"})
            try:
                if req.get("stream") and r.status == 200:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    while True:
                        chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    log_call(rt.root, aid, "text", True, int((time.time() - t0) * 1000), stream=True)
                    return
                data = r.read(8 << 20)
                ok = r.status == 200
                retried = False
                if ok and retry_unthought and be.get("local") and unthought(data) and \
                        (req.get("chat_template_kwargs") or {}).get("enable_thinking") is not False:
                    # T4 (measured, Qwen3.5-4B in One): a thinking model used the caller's whole answer budget on
                    # its reasoning and wrote nothing. Ask once more without thinking: a slower answer, not an empty one
                    c.close()
                    c2 = conn_cls(u.hostname, u.port, timeout=3600)
                    try:
                        c2.request("POST", u.path.rstrip("/") + "/chat/completions", headers=hd,
                                   body=json.dumps(dict(req, chat_template_kwargs={"enable_thinking": False})).encode())
                        r2 = c2.getresponse()
                        d2 = r2.read(8 << 20)
                        if r2.status == 200:
                            data = d2
                            retried = True
                    except (OSError, http.client.HTTPException):
                        pass              # the first (empty) answer stands
                    finally:
                        c2.close()
                if ok and paid:
                    try:
                        rt.add_daily(aid, int((json.loads(data).get("usage") or {}).get("total_tokens") or 0))
                    except (ValueError, AttributeError):
                        pass
                if not ok:
                    msg = scrub(data.decode("utf-8", "replace"), be)[:300]
                    log_call(rt.root, aid, "text", False, int((time.time() - t0) * 1000), f"model said {r.status}")
                    return self.err(502 if r.status >= 500 else 400, f"Turtle's model answered {r.status}: {msg}")
                log_call(rt.root, aid, "text", True, int((time.time() - t0) * 1000),
                         **({"retried_without_thinking": True} if retried else {}))
                self.send(200, scrub(data.decode("utf-8", "replace"), be).encode(), "application/json")
            finally:
                c.close()

        # -- web
        def web(self, row: dict, b: dict, t0: float):
            url = str(b.get("url") or "").strip()
            u = urllib.parse.urlsplit(url)
            if u.scheme not in ("http", "https") or not u.hostname or len(url) > 4000:
                return self.err(400, "url must be an http:// or https:// address")
            if public_addr(u.hostname, u.port or (443 if u.scheme == "https" else 80)) is None:
                log_call(rt.root, aid, "web", False, 0, "not a public address")
                return self.err(403, "only public internet addresses can be opened")
            sem = rt.limits.sem(aid, "web")
            if not sem.acquire(timeout=120):
                return self.err(429, "the app's earlier page is still loading", {"Retry-After": "10"})
            try:
                shot = None
                if b.get("screenshot"):
                    jid = secrets.token_hex(8)
                    (rt.sd / "files" / aid).mkdir(parents=True, exist_ok=True)
                    shot = rt.sd / "files" / aid / f"{jid}.png"
                env = clean_env(rt.root)
                env["BROWSER_AUTO_SETUP"] = env.get("BROWSER_AUTO_SETUP", "1")
                argv = ["bash", str(KIT / "integrations" / "browser" / "browser"), "read", url,
                        "--proxy", f"http://127.0.0.1:{rt.proxy_port}", "--max-chars", str(TEXT_MAX_CHARS)]
                if shot:
                    argv += ["--shot", str(shot)]
                try:
                    p = subprocess.run(argv, env=env, cwd=str(rt.root), capture_output=True, text=True,
                                       timeout=WEB_TIMEOUT + 240, stdin=subprocess.DEVNULL)
                except subprocess.TimeoutExpired:
                    log_call(rt.root, aid, "web", False, int((time.time() - t0) * 1000), "timed out")
                    return self.err(504, "the page took too long")
                try:
                    out = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
                except ValueError:
                    out = {}
                if p.returncode != 0 or not out.get("ok"):
                    why = out.get("error") or (p.stderr.strip().splitlines() or ["the page could not be read"])[-1]
                    log_call(rt.root, aid, "web", False, int((time.time() - t0) * 1000), str(why)[:200])
                    return self.err(502, str(why)[:300])
                res = {"url": out.get("url"), "title": out.get("title"), "text": out.get("text")}
                if shot and shot.is_file():
                    res["screenshot_url"] = f"/_turtle/files/{shot.stem}.png"
                log_call(rt.root, aid, "web", True, int((time.time() - t0) * 1000))
                return self.js(200, res)
            finally:
                sem.release()
    return H


def cookie_name(aid: str) -> str:
    return "turtle_" + re.sub(r"[^a-z0-9]", "_", aid)


def scrub(text: str, be: dict) -> str:
    k = be.get("key")
    return text.replace(k, "[hidden]") if k and len(k) >= 8 else text


ALLOWED_ROLES = {"system", "user", "assistant"}


def unthought(data: bytes) -> bool:
    """An answer cut off at the output cap with no text: the model spent it all on reasoning."""
    try:
        ch = (json.loads(data).get("choices") or [{}])[0]
        return ch.get("finish_reason") == "length" and not str((ch.get("message") or {}).get("content") or "").strip()
    except (ValueError, AttributeError, IndexError, TypeError):
        return False


def chat_request(b: dict, be: dict) -> dict:
    """The OpenAI-style request Turtle sends for an app: model fixed, only plain chat options kept."""
    msgs = b.get("messages")
    if msgs is None and isinstance(b.get("prompt"), str):
        msgs = ([{"role": "system", "content": str(b["system"])}] if isinstance(b.get("system"), str) else []) + \
               [{"role": "user", "content": b["prompt"]}]
    if not isinstance(msgs, list) or not msgs:
        raise ValueError("send messages: [{role, content}] (or prompt: text)")
    out_msgs, total = [], 0
    for m in msgs[:200]:
        if not isinstance(m, dict) or m.get("role") not in ALLOWED_ROLES:
            raise ValueError("each message needs role system, user or assistant")
        c = m.get("content")
        if isinstance(c, list):
            c = "".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
        if not isinstance(c, str):
            raise ValueError("message content must be text")
        total += len(c)
        out_msgs.append({"role": m["role"], "content": c})
    if total > CHAT_MAX_CHARS:
        raise ValueError(f"the messages are longer than {CHAT_MAX_CHARS} characters")
    req = {"model": be.get("model") or "default", "messages": out_msgs,
           "max_tokens": max(1, min(CHAT_MAX_TOKENS, int(b.get("max_tokens") or CHAT_DEFAULT_TOKENS)))}
    for k, lo, hi in (("temperature", 0.0, 2.0), ("top_p", 0.0, 1.0)):
        if b.get(k) is not None:
            req[k] = min(hi, max(lo, float(b[k])))
    if isinstance(b.get("stop"), (str, list)):
        st = [b["stop"]] if isinstance(b["stop"], str) else [s for s in b["stop"] if isinstance(s, str)][:4]
        req["stop"] = [s[:50] for s in st]
    if b.get("json"):
        req["response_format"] = {"type": "json_object"}
    if b.get("think") is False and be.get("local"):
        req["chat_template_kwargs"] = {"enable_thinking": False}
    if b.get("stream") and be.get("local"):
        req["stream"] = True
    return req


# ------------------------------------------------------------------ server lifecycle
def server_pid(root: Path) -> int | None:
    import fcntl
    p = state_dir(root) / "server.lock"
    try:
        fd = os.open(p, os.O_RDONLY)      # read-only: a task (macOS sandbox) may check too
    except OSError:
        return None                       # never started
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None                       # nobody holds it: not running
    except OSError:
        return int(_rj(state_dir(root) / "server.json", {}).get("pid") or 0) or -1
    finally:
        os.close(fd)


def serve(root: Path) -> int:
    import fcntl
    lockf = state_dir(root) / "server.lock"
    fd = os.open(lockf, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("runtime: already running", flush=True)
        return 0
    rt = Runtime(root)
    rt.start_proxy()

    def stop(*_):
        rt.stop.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=rt.image_worker, daemon=True, name="pictures").start()
    import one_jobs                     # One's answer jobs (docs/ONE_JOBS.md)
    threading.Thread(target=one_jobs.Answerer(rt).loop, daemon=True, name="one-jobs").start()
    print(f"runtime: serving apps for {root} (pid {os.getpid()})", flush=True)
    last = 0.0
    while not rt.stop.is_set():
        try:
            k = kick_mtime(root)
            if k != last or not int(time.time()) % 5:
                last = k
                rt.sync()
        except Exception as e:      # noqa: BLE001  (never die on one bad file)
            print(f"runtime: {type(e).__name__}: {e}", flush=True)
        rt.stop.wait(1.0)
    for s in list(rt.servers.values()):
        s.shutdown()
    return 0


def spawn(root: Path) -> int | None:
    """Start the server detached, outside any task (no session markers; its own process group)."""
    env = clean_env(root)
    (root / "logs").mkdir(exist_ok=True)
    try:
        with oc.open_append(root / "logs" / "app-runtime.log") as lf:
            p = subprocess.Popen([sys.executable, "-B", str(HERE / "runtime.py"), "serve"], cwd=str(root), env=env,
                                 stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
                                 start_new_session=True, close_fds=True)
        return p.pid
    except OSError:
        return None


def needed(root: Path) -> bool:
    try:
        if load_apps(root)["apps"]:
            return True
    except OSError:
        pass
    return pending_requests(root)


def ensure(root: Path, wait: float = 5.0) -> int | None:
    """Start the server if it is not running (and there is something to serve). Returns its pid or None."""
    pid = server_pid(root)
    if pid:
        return pid
    if not needed(root):
        return None
    new = spawn(root)
    t0 = time.time()
    while time.time() - t0 < wait:
        if server_pid(root):
            break
        time.sleep(0.2)
    return new


def kick(root: Path) -> None:
    """Wake the server now (it also looks every few seconds). Written without following a link a task left there."""
    try:
        dfd = open_dir(Path(root).resolve() / ".organism" / "runtime", create=True)
        try:
            write_in(dfd, "kick", (oc.utc_now() + "\n").encode(), 0o644)
        finally:
            os.close(dfd)
    except OSError:
        pass


def kick_mtime(root: Path) -> float:
    try:
        dfd = open_dir(Path(root).resolve() / ".organism" / "runtime")
    except OSError:
        return 0.0
    try:
        return os.stat("kick", dir_fd=dfd, follow_symlinks=False).st_mtime
    except OSError:
        return 0.0
    finally:
        os.close(dfd)


def pending_requests(root: Path) -> bool:
    try:
        dfd = open_dir(Path(root).resolve() / ".organism" / "runtime" / "requests")
    except OSError:
        return False
    try:
        return any(n.endswith(".json") and not n.startswith(".") for n in os.listdir(dfd))
    finally:
        os.close(dfd)


def wait_for_port(url: str, seconds: float = 10.0) -> bool:
    u = urllib.parse.urlsplit(url)
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            socket.create_connection((u.hostname, u.port), timeout=1).close()
            return True
        except OSError:
            time.sleep(0.25)
    return False


# ------------------------------------------------------------------ CLI
def turtle_mode_active(root: Path) -> bool:
    try:
        import image
        return image.turtle_active(root)
    except Exception:      # noqa: BLE001
        return False


def cmd_add(root: Path, a: list[str]) -> int:
    if not a or a[0].startswith("-"):
        raise SystemExit("usage: organism app add <folder> --name NAME [--uses text,images,web]")
    folder = os.path.abspath(a[0])
    name = opt(a, "--name") or Path(folder).name
    uses = [u.strip() for u in (opt(a, "--uses") or "text").split(",") if u.strip() and u.strip() != "none"]
    if not in_task():
        with apps_lock(root):           # the owner adding a folder again lifts an earlier Remove
            d = load_apps(root)
            fr = str(Path(folder).resolve())
            if fr in (d.get("removed_dirs") or []):
                d["removed_dirs"] = [x for x in d["removed_dirs"] if x != fr]
                _wj(apps_path(root), d)
        row = register(root, folder, name, uses, by="owner")
        ensure(root)
        kick(root)
        print(f"app {row['id']}: {public(row)['url']}  (uses: {', '.join(row['uses'])})")
        return 0
    why = folder_problem(root, Path(folder))      # say it now; the server checks again
    if why:
        raise SystemExit(why)
    rid = f"{oc.utc_stamp()}_{secrets.token_hex(4)}"
    rq = inbox_dir(root, "requests")
    try:
        write_in(rq, f"{rid}.json", json.dumps({"dir": folder, "name": name, "uses": uses,
                                                "by": oc.member_session() or "root", "at": oc.utc_now()}).encode(), 0o644)
    finally:
        os.close(rq)
    if turtle_mode_active(root):
        kick(root)
        try:
            (root / ".organism" / "turtle" / "kick").write_text(oc.utc_now() + "\n")
        except OSError:
            pass
    else:
        ensure(root)
        kick(root)
    t0 = time.time()
    while time.time() - t0 < 30:
        an = inbox_dir(root, "answers")
        try:
            raw = read_in(an, f"{rid}.json", 65536)
            if raw is not None:
                os.unlink(f"{rid}.json", dir_fd=an)
        finally:
            os.close(an)
        if raw is not None:
            try:
                ans = json.loads(raw)
            except ValueError:
                ans = {}
            if not ans.get("ok"):
                raise SystemExit(f"organism app add: {ans.get('error') or 'refused'}")
            app = ans["app"]
            wait_for_port(app["url"], 10)
            print(f"app {app['id']}: {app['url']}  (uses: {', '.join(app['uses'])})")
            print(f"Open it at {app['url']} ; in its page: <script src=\"/_turtle/turtle.js\"></script>. "
                  "Check it with organism browser runtime/flow on that address. Docs: "
                  f"{KIT / 'docs' / 'APP_RUNTIME.md'}")
            return 0
        time.sleep(0.3)
    print(f"organism app add: asked Turtle to serve {folder}; it answers when its loop runs next "
          f"(organism app list shows the address)", file=sys.stderr)
    return 3


def opt(a: list[str], name: str) -> str | None:
    for i, x in enumerate(a):
        if x == name and i + 1 < len(a):
            return a[i + 1]
        if x.startswith(name + "="):
            return x.split("=", 1)[1]
    return None


def cmd_list(root: Path, as_json: bool) -> int:
    d = load_apps(root)
    pid = server_pid(root)
    rows = [public(a, root) for a in d["apps"]]
    if as_json:
        print(json.dumps({"apps": rows, "runtime": {"running": bool(pid), "pid": pid if pid and pid > 0 else None}}))
        return 0
    if not rows:
        print("no apps yet (organism app add <folder> --name NAME --uses text,images,web)")
    for r in rows:
        on = [u for u in r["uses"] if r["granted"].get(u)]
        print(f"{r['id']}  {r['name']}  {r['url']}  uses: {', '.join(r['uses'])}  on: {', '.join(on) or 'none'}"
              + ("  REVOKED" if r.get("revoked") else ""))
    print(f"server: {'running' if pid else 'not running'}")
    return 0


def mutate(root: Path, ref: str, fn) -> dict:
    with apps_lock(root):
        d = load_apps(root)
        row = get_app(d, ref)
        fn(row, d)
        _wj(apps_path(root), d)
    kick(root)
    return row


def main(argv: list[str]) -> int:
    a = list(argv)
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0 if a else 2
    cmd, rest = a[0], a[1:]
    root = org_root()
    if cmd == "serve":
        return serve(root)
    if cmd == "ensure":
        pid = ensure(root)
        print(json.dumps({"running": bool(pid), "pid": pid}) if as_json else f"server: {'running' if pid else 'nothing to serve'}")
        return 0
    if cmd == "status":
        pid = server_pid(root)
        print(json.dumps({"running": bool(pid), "pid": pid}) if as_json else f"server: {'running' if pid else 'not running'}")
        return 0
    if cmd == "add":
        return cmd_add(root, rest)
    if cmd == "list":
        return cmd_list(root, as_json)
    if cmd == "open":
        if not rest:
            raise SystemExit("usage: organism app open <id|url>")
        row = get_app(load_apps(root), rest[0])
        if not in_task():
            ensure(root)
            kick(root)
        url = public(row)["url"]
        up = wait_for_port(url, 10)
        print(json.dumps({"url": url, "running": up}) if as_json else url)
        return 0 if up else 1
    if cmd == "calls":
        if not rest:
            raise SystemExit("usage: organism app calls <id>")
        row = get_app(load_apps(root), rest[0])
        c = read_calls(root, row["id"], 50)
        if as_json:
            print(json.dumps({"app": row["id"], "calls": c}))
        else:
            for x in c:
                print(f"{x.get('t')} {x.get('use'):6} {'ok  ' if x.get('ok') else 'FAIL'} {x.get('ms')} ms"
                      + (f"  {x['why']}" if x.get("why") else ""))
            if not c:
                print("no calls yet")
        return 0
    if cmd == "set":
        owner_only("set")
        if len(rest) < 3 or rest[1] not in USES or rest[2] not in ("on", "off"):
            raise SystemExit("usage: organism app set <id> text|images|web on|off")
        use, on = rest[1], rest[2] == "on"

        def f(row, _d):
            if use not in row["uses"]:
                raise SystemExit(f"the app did not ask to use {use}")
            row["granted"][use] = on
            off = set(row.get("owner_off") or [])
            (off.discard if on else off.add)(use)
            row["owner_off"] = sorted(off)
            if on:
                row["revoked"] = False
        row = mutate(root, rest[0], f)
        print(json.dumps({"app": public(row, root)}) if as_json else f"{row['id']}: {use} {'on' if on else 'off'}")
        return 0
    if cmd == "allow":
        owner_only("allow")
        what = rest[1] if len(rest) > 1 else ""
        if what != "paid":
            raise SystemExit("usage: organism app allow <id> paid --daily-tokens N | organism app allow <id> paid off")
        off = len(rest) > 2 and rest[2] == "off"
        if not off and get_app(load_apps(root), rest[0]).get("outside"):
            raise SystemExit("an outside program uses only Turtle's own model on this Mac, never a paid one")
        n = 0 if off else int(opt(rest, "--daily-tokens") or 0)
        if not off and n <= 0:
            raise SystemExit("--daily-tokens N is required (the most tokens a day this app may use on a paid model)")

        def f(row, _d):
            row["paid"], row["daily_tokens"] = (not off), n
        row = mutate(root, rest[0], f)
        print(json.dumps({"app": public(row, root)}) if as_json else
              f"{row['id']}: paid model {'off' if off else f'on, up to {n} tokens a day'}")
        return 0
    if cmd == "revoke":
        owner_only("revoke")
        if not rest:
            raise SystemExit("usage: organism app revoke <id>")

        def f(row, _d):
            row["revoked"] = True
            row["granted"] = {u: False for u in row["uses"]}
            row["owner_off"] = list(row["uses"])
            row["paid"] = False
        row = mutate(root, rest[0], f)
        app_token(root, row["id"], new=True)          # the old code stops working at once
        print(json.dumps({"app": public(row, root)}) if as_json else f"{row['id']}: revoked")
        return 0
    if cmd == "remove":
        owner_only("remove")
        if not rest:
            raise SystemExit("usage: organism app remove <id>")
        with apps_lock(root):
            d = load_apps(root)
            row = get_app(d, rest[0])
            d["apps"] = [x for x in d["apps"] if x["id"] != row["id"]]
            if row.get("dir"):
                d["removed_dirs"] = ((d.get("removed_dirs") or []) + [row["dir"]])[-500:]   # a task cannot add it back
            _wj(apps_path(root), d)
        drop_token(root, row["id"])
        kick(root)
        print(json.dumps({"removed": row["id"]}) if as_json else f"{row['id']}: removed (its folder is unchanged)")
        return 0
    if cmd == "token":
        owner_only("token")
        if not rest:
            raise SystemExit("usage: organism app token <id>")
        print(app_token(root, get_app(load_apps(root), rest[0])["id"]))
        return 0
    if cmd in ("review", "look", "kit", "_after"):      # the design check and the design kit (app_review.py)
        import app_review
        return app_review.main(list(argv))
    raise SystemExit(f"organism app: unknown command '{cmd}' (organism app --help)")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.exit(0)
