"""organism_secrets — know the organism's secret values so no read path can return them. Stdlib only.

Secret values = every non-empty value in ORGANISM_ROOT/.env that is at least 8 characters long, plus the URGENT
signing key. They are read into memory only to compare/redact; they are never printed or logged.
"""
from __future__ import annotations

import re
from pathlib import Path

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
MIN_LEN = 8
_cache: dict = {}


def values(root: Path) -> list[str]:
    root = Path(root)
    files = [root / ".env", root / ".organism" / "urgent_hmac.key"]
    stamp = []
    for f in files:
        try:
            st = f.stat()
            stamp.append((st.st_mtime_ns, st.st_size))
        except OSError:
            stamp.append(None)
    key = (str(root), tuple(stamp))
    if _cache.get("key") == key:
        return _cache["vals"]
    vals = set()
    try:
        for line in (root / ".env").read_text(errors="replace").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = _ENV_LINE.match(line)
            if not m:
                continue
            v = m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if len(v) >= MIN_LEN:
                vals.add(v)
    except OSError:
        pass
    try:
        k = (root / ".organism" / "urgent_hmac.key").read_text().strip()
        if len(k) >= MIN_LEN:
            vals.add(k)
    except OSError:
        pass
    out = sorted(vals, key=len, reverse=True)
    _cache.update(key=key, vals=out)
    return out


def env_paths(root: Path) -> list[str]:
    """Values in .env that look like file paths (any length)."""
    out = []
    try:
        for line in (Path(root) / ".env").read_text(errors="replace").splitlines():
            m = _ENV_LINE.match(line)
            if not m or line.lstrip().startswith("#"):
                continue
            v = m.group(2).strip().strip("\"'")
            if v and ("/" in v or v.startswith("~")) and "://" not in v:
                out.append(v)
    except OSError:
        pass
    return out


def contains_secret(root: Path, text: str) -> bool:
    return any(v in text for v in values(root))


def redact(root: Path, text: str) -> str:
    for v in values(root):
        if v in text:
            text = text.replace(v, "[redacted]")
    return text
