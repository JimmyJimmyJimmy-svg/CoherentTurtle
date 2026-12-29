"""Save logs for support (owner bug 2026-12-29 test.5): one tap in What happened makes a zip of what is needed to see
why a task went wrong, in the person's Downloads folder, and shows it in Finder. Nothing is sent anywhere: the person
decides whether and how to send it.

What goes in: Turtle's own records (an allowlist: tasks, notices, requests, One jobs, browser and One activity, the
model engine's settings), the last session logs, the tail of Turtle's and OpenCode's logs, and the plain story of the
last tasks. What never goes in: keys and tokens (engine.key, the One and browser tokens, the private seal, the app
runtime's keys), and every value found in those files or the organism's .env is replaced by [redacted] in every file.
"""
from __future__ import annotations

import io
import json
import os
import re
import time
import zipfile
from pathlib import Path

# Turtle's private state: only these (a new state file stays out until it is named here)
STATE_FILES = ("turns.jsonl", "notices.jsonl", "heartbeat.json", "current.json", "stats.json", "engine.json",
               "engine_run.json", "capabilities.json", "loops.json", "own_browser_activity.jsonl",
               "one_activity.jsonl", "taint.json", "folders.json", "abandoned.json", "roster.json", "control.json",
               "artifacts.jsonl", "own_browser.json", "one.json")
STATE_GLOBS = ("requests/*.json", "requests/done/*.json", "runtime/one_jobs/*/job.json")
SECRET_FILES = ("engine.key", "one_tokens.json", "own_browser_tokens.json", "owner_private_v1.json")
SECRET_DIRS = ("runtime/keys",)
PER_GLOB = 40                  # newest files per glob
SESSION_LOGS = 8               # newest session logs
FILE_MAX = 3_000_000           # bytes kept per file (its end)
ZIP_MAX = 60_000_000


def _secret_values(state: Path, root: Path) -> list[str]:
    vals: set[str] = set()

    def walk(v):
        if isinstance(v, str):
            if len(v) >= 12:
                vals.add(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    files = [state / n for n in SECRET_FILES]
    for d in SECRET_DIRS:
        try:
            files += [p for p in (state / d).rglob("*") if p.is_file()]
        except OSError:
            pass
    for f in files:
        try:
            if f.is_symlink() or not f.is_file():
                continue
            raw = f.read_text(errors="replace")
        except OSError:
            continue
        try:
            walk(json.loads(raw))
        except ValueError:
            for tok in re.findall(r"[A-Za-z0-9_\-+/=.]{12,}", raw):
                vals.add(tok)
    try:
        import organism_secrets
        vals.update(v for v in organism_secrets.values(root) if isinstance(v, str) and len(v) >= 8)
    except Exception:      # noqa: BLE001 -- the .env values are also redacted below when readable
        pass
    # never redact ordinary words (a value that is a plain word or path piece would blank whole logs)
    return sorted((v for v in vals if not re.fullmatch(r"[a-z]+|\d+|[a-z_./-]+", v)), key=len, reverse=True)


def _tail(p: Path, n: int = FILE_MAX) -> bytes | None:
    try:
        if p.is_symlink() or not p.is_file():
            return None
        size = p.stat().st_size
        with open(p, "rb") as fh:
            fh.seek(max(0, size - n))
            return fh.read(n)
    except OSError:
        return None


def _clean(data: bytes, secrets: list[str]) -> bytes:
    t = data.decode("utf-8", "replace")
    for v in secrets:
        if v in t:
            t = t.replace(v, "[redacted]")
    # bearer tokens and key-shaped words whatever their source
    t = re.sub(r"(?i)(bearer\s+|api[_-]?key[\"'=:\s]+|token[\"'=:\s]+)[A-Za-z0-9_\-+/=.]{16,}", r"\1[redacted]", t)
    return t.encode()


def bundle(root: Path, state: Path, out_dir: Path, stories: list[dict] | None = None,
           extra_logs: list[Path] | None = None, app_version: str | None = None) -> dict:
    """Write the zip; {ok, path, files, bytes} or {ok: False, error}."""
    root, state, out_dir = Path(root), Path(state), Path(out_dir)
    secrets = _secret_values(state, root)
    picked: list[tuple[str, Path]] = []
    for n in STATE_FILES:
        picked.append(("turtle/" + n, state / n))
    for g in STATE_GLOBS:
        try:
            fs = sorted((p for p in state.glob(g) if p.is_file() and not p.is_symlink()),
                        key=lambda p: p.stat().st_mtime)[-PER_GLOB:]
        except OSError:
            fs = []
        picked += [("turtle/" + str(p.relative_to(state)), p) for p in fs]
    logs = root / "logs"
    try:
        sess = sorted((p for p in logs.glob("*-*.jsonl") if p.is_file() and not p.is_symlink()
                       and p.name not in ("turns.jsonl", "usage.jsonl")), key=lambda p: p.stat().st_mtime)
    except OSError:
        sess = []
    picked += [("sessions/" + p.name, p) for p in sess[-SESSION_LOGS:]]
    for n in ("turtle.log", "usage.jsonl", "turns.jsonl", "console.log"):
        picked.append(("logs/" + n, logs / n))
    for p in extra_logs or []:
        picked.append(("other/" + Path(p).name, Path(p)))
    names = [x for x, _ in picked]
    bad = [x for x in names if any(s in x for s in SECRET_FILES) or any(("/" + d + "/") in "/" + x for d in SECRET_DIRS)]
    if bad:      # the allowlist never names a key file (a test checks this too)
        return {"ok": False, "error": "a key file was about to be saved: " + ", ".join(bad)}
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    dest = out_dir / f"Coherent-Turtle-logs-{stamp}.zip"
    i = 1
    while dest.exists():
        i += 1
        dest = out_dir / f"Coherent-Turtle-logs-{stamp}-{i}.zip"
    total, count = 0, 0
    tmp = dest.with_name("." + dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            readme = ["Coherent Turtle logs for support", f"made {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
                      f"app {app_version or '?'}",
                      "Keys and tokens are not in this file; values found in them are shown as [redacted].",
                      "Your recent tasks' text and the pages they read can be in the session logs."]
            z.writestr("README.txt", "\n".join(readme) + "\n")
            if stories:
                z.writestr("what_happened.txt", "\n\n".join(str(s.get("text") or "") for s in stories if s.get("ok")))
            for name, p in picked:
                data = _tail(p)
                if data is None:
                    continue
                data = _clean(data, secrets)
                if total + len(data) > ZIP_MAX:
                    break
                z.writestr(name, data)
                total += len(data)
                count += 1
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        return {"ok": False, "error": f"the logs could not be saved ({e.strerror or e})"}
    return {"ok": True, "path": str(dest), "files": count, "bytes": dest.stat().st_size}


def opencode_log() -> Path | None:
    d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "opencode" / "log"
    try:
        fs = sorted((p for p in d.glob("*.log") if p.is_file()), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    return fs[-1] if fs else None


def default_out() -> Path:
    return Path.home() / "Downloads"
