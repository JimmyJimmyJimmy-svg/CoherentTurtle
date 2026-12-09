#!/usr/bin/env python3
"""tokens.py: the gateway's access tokens and the console's browser sessions. Stdlib only.

Tokens: .organism/serve_tokens.json (mode 600), only sha256 hashes kept; a token is shown once, when it is made.
Sessions: .organism/serve_sessions.json (mode 600), so a restart or redeploy does not sign browsers out. A session is
keyed by the sha256 of its random id (the id lives only in the browser's HttpOnly cookie); it records the hash of the
token it came from, so revoking that token ends it; it expires after SESSION_TTL; signing out deletes it. The CSRF
value is derived from the session id (HMAC), so nothing on disk lets anyone act as a browser. Both files are on the
member-session write-deny list of core/hooks/refocus_hook.sh, like the token file always was.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

SCOPES = ("owner", "agent", "read")
SESSION_TTL = 14 * 86400
NAME_RX = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}"
_slock = threading.Lock()


class TokenError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def h(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _write600(f: Path, obj) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(obj, indent=2) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, f)


# ------------------------------------------------------------------ tokens
def tok_file(root: Path) -> Path:
    return root / ".organism" / "serve_tokens.json"


def load_tokens(root: Path) -> list[dict]:
    try:
        d = json.loads(tok_file(root).read_text())
        return d.get("tokens", []) if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def save_tokens(root: Path, toks: list[dict]) -> None:
    _write600(tok_file(root), {"tokens": toks})


def create(root: Path, name: str, scope: str, by: str = "cli") -> str:
    if scope not in SCOPES:
        raise TokenError(f"scope must be one of {', '.join(SCOPES)}")
    if not re.fullmatch(NAME_RX, name or ""):
        raise TokenError("a name is letters, digits, . _ - (up to 48, starting with a letter or digit)")
    with _slock:
        toks = load_tokens(root)
        if any(t["name"] == name and not t.get("revoked_at") for t in toks):
            raise TokenError(f"a key named '{name}' already exists; pick another name or revoke it first", 409)
        tok = f"sdl_{scope[0]}_" + secrets.token_urlsafe(32)
        toks.append({"name": name, "scope": scope, "sha256": h(tok), "created_at": utc_now(), "revoked_at": None,
                     "created_by": by})
        save_tokens(root, toks)
    return tok


def revoke(root: Path, name: str) -> int:
    with _slock:
        toks = load_tokens(root)
        hit = [t for t in toks if t["name"] == name and not t.get("revoked_at")]
        if not hit:
            raise TokenError(f"no active key named '{name}'", 404)
        for t in hit:
            t["revoked_at"] = utc_now()
        save_tokens(root, toks)
    end_sessions_of(root, {t["sha256"] for t in hit})
    return len(hit)


def check(root: Path, tok: str) -> dict | None:
    if not tok:
        return None
    hh = h(tok)
    for t in load_tokens(root):
        if not t.get("revoked_at") and hmac.compare_digest(t.get("sha256", ""), hh):
            return t
    return None


def active(root: Path, rec: dict) -> bool:
    return any(t.get("sha256") == rec.get("sha256") and not t.get("revoked_at") for t in load_tokens(root))


# ------------------------------------------------------------------ browser sessions (persisted)
def sess_file(root: Path) -> Path:
    return root / ".organism" / "serve_sessions.json"


def _load_sessions(root: Path) -> dict:
    try:
        d = json.loads(sess_file(root).read_text())
        s = d.get("sessions") if isinstance(d, dict) else None
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_sessions(root: Path, s: dict) -> None:
    _write600(sess_file(root), {"sessions": s})


def csrf_for(sid: str) -> str:
    return hmac.new(sid.encode(), b"seedling-console-csrf", hashlib.sha256).hexdigest()[:32]


def new_session(root: Path, tok: dict) -> tuple[str, str]:
    sid = secrets.token_urlsafe(32)
    now = time.time()
    with _slock:
        s = {k: v for k, v in _load_sessions(root).items() if v.get("expires_ts", 0) > now}
        s[h(sid)] = {"token_sha256": tok["sha256"], "token_name": tok["name"], "created_at": utc_now(),
                     "expires_ts": now + SESSION_TTL}
        _save_sessions(root, s)
    return sid, csrf_for(sid)


def session(root: Path, sid: str):
    """(token record, session record incl. csrf) for a live session id, else (None, None)."""
    if not sid or len(sid) > 200:
        return None, None
    rec = _load_sessions(root).get(h(sid))
    if not isinstance(rec, dict) or rec.get("expires_ts", 0) <= time.time():
        return None, None
    for t in load_tokens(root):
        if not t.get("revoked_at") and hmac.compare_digest(t.get("sha256", ""), str(rec.get("token_sha256", ""))):
            return t, dict(rec, csrf=csrf_for(sid), id_hash=h(sid))
    return None, None


def end_session(root: Path, sid: str) -> None:
    with _slock:
        s = _load_sessions(root)
        if s.pop(h(sid), None) is not None:
            _save_sessions(root, s)


def end_sessions_of(root: Path, token_hashes: set) -> int:
    with _slock:
        s = _load_sessions(root)
        keep = {k: v for k, v in s.items() if v.get("token_sha256") not in token_hashes}
        n = len(s) - len(keep)
        if n:
            _save_sessions(root, keep)
    return n


def listing(root: Path, current_token_sha: str | None = None) -> list[dict]:
    """Every key, newest first: name, kind, made, revoked, browsers signed in with it. Never a hash or a value."""
    now = time.time()
    sess = [v for v in _load_sessions(root).values() if v.get("expires_ts", 0) > now]
    out = []
    for t in load_tokens(root):
        out.append({"name": t["name"], "scope": t["scope"], "created_at": t.get("created_at"),
                    "revoked_at": t.get("revoked_at"), "active": not t.get("revoked_at"),
                    "browsers": sum(1 for v in sess if v.get("token_sha256") == t.get("sha256")),
                    "this_browser": bool(current_token_sha) and t.get("sha256") == current_token_sha})
    out.sort(key=lambda x: (not x["active"], x.get("created_at") or ""), reverse=False)
    act = sorted([x for x in out if x["active"]], key=lambda x: x.get("created_at") or "", reverse=True)
    rev = sorted([x for x in out if not x["active"]], key=lambda x: x.get("revoked_at") or "", reverse=True)
    return act + rev[:20]
