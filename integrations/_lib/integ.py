"""integ.py — shared helpers for integrations/<name>/ clients and smokes. Python 3 stdlib only.

Import from integrations/<name>/<script>:
sys.dont_write_bytecode = True  # never write __pycache__ into the kit
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_lib"))
    import integ
Every API base is overridable by an env var (<NAME>_API_BASE) so tests can point at a local fake server.
Never prints secret values.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
import model_probe  # noqa: E402
try:
    import organism_common as oc  # type: ignore
except Exception:  # pragma: no cover - kit layout broken
    oc = None

PASS, FAIL, SKIP = 0, 1, 3
USER_AGENT = "seedling-organism/1"


def find_root() -> Path | None:
    """ORGANISM_ROOT if set and valid, else nearest ancestor with .organism/organism.json, else None (no exit)."""
    env = os.environ.get("ORGANISM_ROOT")
    if env:
        p = Path(env)
        return p if (p / ".organism" / "organism.json").is_file() else None
    d = Path.cwd().resolve()
    for cand in [d, *d.parents]:
        if (cand / ".organism" / "organism.json").is_file():
            return cand
    return None


def setup() -> Path | None:
    """Load ORGANISM_ROOT/.env into os.environ (existing vars win) when inside an organism. Returns the root."""
    root = find_root()
    if root is not None and oc is not None:
        os.environ["ORGANISM_ROOT"] = str(root)
        oc.load_env()
    return root


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def missing(*names: str) -> list[str]:
    return [n for n in names if not env(n)]


class Response:
    def __init__(self, status: int, headers: dict, body: bytes):
        self.status, self.headers, self.body = status, headers, body

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self):
        try:
            return json.loads(self.body.decode() or "null")
        except ValueError:
            return None

    def text(self) -> str:
        return self.body.decode(errors="replace")


def request(method: str, url: str, *, headers: dict | None = None, params: dict | None = None,
            json_body=None, form: dict | list | None = None, data: bytes | None = None, timeout: float = 30) -> Response:
    """HTTP call that never raises on HTTP status. Network errors -> status 0 with the reason in body."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    h = {"User-Agent": USER_AGENT, **(headers or {})}
    if json_body is not None:
        data = json.dumps(json_body).encode()
        h.setdefault("Content-Type", "application/json")
    elif form is not None:
        data = urllib.parse.urlencode(form, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=h)
    try:
        with model_probe.safe_urlopen(req, timeout=timeout) as r:
            return Response(r.status, dict(r.headers), r.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, dict(e.headers or {}), e.read() or b"")
    except (urllib.error.URLError, OSError) as e:
        return Response(0, {}, f"network error: {getattr(e, 'reason', e)}".encode())


def err_summary(r: Response, limit: int = 160) -> str:
    """Short, value-free description of a failed response."""
    j = r.json()
    msg = ""
    if isinstance(j, dict):
        e = j.get("error")
        if isinstance(e, dict):
            msg = str(e.get("message") or e.get("code") or "")
        elif e:
            msg = str(e)
        msg = msg or str(j.get("message") or j.get("description") or j.get("msg") or "")
    if not msg:
        msg = r.text()
    return f"http {r.status}: {' '.join(msg.split())[:limit]}"


def smoke_exit(name: str, code: int, why: str) -> None:
    word = {PASS: "PASS", FAIL: "FAIL", SKIP: "SKIP"}[code]
    print(f"SMOKE {name} {word} {why}")
    sys.exit(code)


def skip_if_missing(name: str, *keys: str) -> None:
    m = missing(*keys)
    if m:
        smoke_exit(name, SKIP, "missing " + ",".join(m))


def organism_dir(*parts: str) -> Path:
    """A runtime path inside the organism (.organism/...). Falls back to a per-user dir outside an organism."""
    root = find_root()
    base = (root / ".organism") if root else Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "seedling"
    p = base.joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p
