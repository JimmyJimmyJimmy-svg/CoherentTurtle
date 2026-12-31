"""Save logs for support (owner bug 2026-12-29 test.5): one tap in What happened makes a zip of what is needed to see
why a task went wrong, in the person's Downloads folder, and shows it in Finder. Nothing is sent anywhere: the person
decides whether and how to send it.

What goes in: Turtle's own records (an allowlist: tasks, notices, requests, One jobs, browser and One activity, the
model engine's settings), the last session logs, the tail of Turtle's and OpenCode's logs, and the plain story of the
last tasks. What never goes in: keys and tokens (engine.key, the One and browser tokens, the private seal, the app
runtime's keys), and every value found in those files or the organism's .env is replaced by [redacted] in every file.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.parse
import zipfile
import sys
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


def _secret_values(state: Path, root: Path, extra: list[str] | None = None) -> list[str]:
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
    # a token taken from a key file that is a plain word or path piece would blank whole logs: those are skipped
    vals = {v for v in vals if not re.fullmatch(r"[a-z]+|\d+|[a-z_./-]+", v)}
    try:      # every value of the organism's .env is a secret, whatever it looks like (independent check #2)
        import organism_secrets
        vals.update(v for v in organism_secrets.values(root) if isinstance(v, str) and len(v) >= 6)
    except Exception:      # noqa: BLE001
        pass
    vals.update(_env_values(root / ".env"))
    vals.update(v for v in (extra or []) if isinstance(v, str) and len(v) >= 6)
    out = set()
    for v in vals:      # and the forms a value takes in logs: JSON-escaped, URL-encoded, base64 (re-check #2)
        out.add(v)
        out.add(json.dumps(v)[1:-1])
        out.add(urllib.parse.quote(v, safe=""))
        out.add(urllib.parse.quote_plus(v))
        out.add(base64.b64encode(v.encode()).decode().rstrip("="))
    return sorted((v for v in out if len(v) >= 6), key=len, reverse=True)


def _env_values(f: Path) -> set:
    """KEY=VALUE lines of a .env: the value without quotes or a trailing # comment (and with it), 6+ characters."""
    out = set()
    try:
        if f.is_symlink() or not f.is_file():
            return out
        lines = f.read_text(errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        v = ln.split("=", 1)[1].strip()
        if v[:1] in ("'", '"') and v[-1:] == v[:1] and len(v) >= 2:
            v = v[1:-1]
        for x in (v, v.split(" #", 1)[0].strip(), v.split("#", 1)[0].strip()):
            x = x.strip().strip("'\"")
            if len(x) >= 6:
                out.add(x)
    return out


def _tail(p: Path, n: int = FILE_MAX) -> bytes | None:
    """The file's end; never through a link (opened with O_NOFOLLOW, then checked to be a plain file)."""
    import stat
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        os.lseek(fd, max(0, st.st_size - n), 0)
        out = b""
        while len(out) < n:
            b = os.read(fd, min(1 << 20, n - len(out)))
            if not b:
                break
            out += b
        return out
    except OSError:
        return None
    finally:
        os.close(fd)


def secrets_token() -> str:
    import secrets
    return secrets.token_hex(6)


def _clean(data: bytes, secrets: list[str]) -> bytes:
    t = data.decode("utf-8", "replace")
    for v in secrets:
        if v in t:
            t = t.replace(v, "[redacted]")
    # key-shaped words whatever their source: bearer/key/token/password/secret assignments and provider key formats
    t = re.sub(r"(?i)((?:bearer|basic)\s+|(?:api[_-]?key|token|secret|passw(?:or)?d|pwd|auth(?:orization)?)[\"']?\s*[=:]\s*[\"']?)"
               r"(?:(?:bearer|basic)\s+)?[^\s\"',;]{6,}", r"\1[redacted]", t)
    t = re.sub(r"\b(?:sk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|"
               r"xox[abposr]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})", "[redacted]", t)
    return t.encode()


def bundle(root: Path, state: Path, out_dir: Path, stories: list[dict] | None = None,
           extra_logs: list[Path] | None = None, app_version: str | None = None,
           redact: list[str] | None = None, fallback_dir: Path | None = None) -> dict:
    """Write the zip; {ok, path, files, bytes} or {ok: False, error}. redact: more secret values (the app's Keychain
    keys, given on stdin), replaced like the rest. fallback_dir (0.2.5, owner 2026-12-30: "Save logs for support left
    no zip in Downloads"): when out_dir cannot be written (macOS asks before an app's helper writes to Downloads; a no
    or no answer is EPERM), the zip goes there instead and the answer says why."""
    r = _bundle(root, state, out_dir, stories, extra_logs, app_version, redact)
    if r.get("ok") or fallback_dir is None or not r.get("os_error"):
        r.pop("os_error", None)
        return r
    r2 = _bundle(root, state, Path(fallback_dir), stories, extra_logs, app_version, redact)
    r2.pop("os_error", None)
    if r2.get("ok"):
        r2["note"] = (f"{out_dir} could not be written ({r.get('error')}); saved in {fallback_dir} instead")[:400]
    return r2


def _bundle(root: Path, state: Path, out_dir: Path, stories: list[dict] | None = None,
            extra_logs: list[Path] | None = None, app_version: str | None = None,
            redact: list[str] | None = None) -> dict:
    root, state, out_dir = Path(root), Path(state), Path(out_dir)
    secrets = _secret_values(state, root, redact)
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
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return {"ok": False, "os_error": True, "error": f"the logs could not be saved ({e.strerror or e})"}
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    dest = out_dir / f"Coherent-Turtle-logs-{stamp}.zip"
    i = 1
    while dest.exists():
        i += 1
        dest = out_dir / f"Coherent-Turtle-logs-{stamp}-{i}.zip"
    total, count = 0, 0
    tmp = dest.with_name("." + dest.name + "." + secrets_token() + ".part")
    try:
        # created new, private, never through a link planted at its name (independent check #11)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as z:
            readme = ["Coherent Turtle logs for support", f"made {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
                      f"app {app_version or '?'}",
                      "Key files are not in this file. Keys Turtle knows (its own keys and tokens, your AI provider",
                      "keys from the " + ("Credential Manager" if sys.platform == "win32" else "Keychain") + ", the organism's .env) and anything shaped like a key or password are",
                      "shown as [redacted]. Your recent tasks' text and the pages they read can be in the session",
                      "logs: look before you send it."]
            z.writestr("README.txt", "\n".join(readme) + "\n")
            if stories:
                z.writestr("what_happened.txt", _clean("\n\n".join(str(s.get("text") or "") for s in stories
                                                                 if s.get("ok")).encode(), secrets))
            for name, p in picked:
                data = _tail(p)
                if data is None:
                    continue
                data = _clean(data, secrets)
                room = ZIP_MAX - total
                if room <= 0:
                    continue
                if len(data) > room:
                    data = data[-room:]          # the end of the file that no longer fits whole
                z.writestr(name, data)
                total += len(data)
                count += 1
        os.replace(tmp, dest)
    except BaseException as e:      # noqa: BLE001 -- never a half-written zip left in Downloads (re-check #3)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        if not isinstance(e, Exception):
            raise
        return {"ok": False, "os_error": isinstance(e, OSError),
                "error": f"the logs could not be saved ({getattr(e, 'strerror', None) or e})"}
    return {"ok": True, "path": str(dest), "files": count, "bytes": dest.stat().st_size}


def opencode_log() -> Path | None:
    d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "opencode" / "log"
    try:
        fs = sorted((p for p in d.glob("*.log") if p.is_file()), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    return fs[-1] if fs else None


def _known_folder(guid_text: str) -> Path | None:
    """A Windows known folder (SHGetKnownFolderPath), or None."""
    import ctypes
    import uuid
    guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(guid_text).bytes_le)
    out = ctypes.c_wchar_p()
    if ctypes.WinDLL("shell32").SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0:
        return None
    try:
        return Path(out.value) if out.value else None
    finally:
        ctypes.WinDLL("ole32").CoTaskMemFree(out)


def default_out() -> Path:
    """The person's Downloads folder. On Windows the Downloads known folder, which may have been moved (e.g. to D:\\;
    check W025 m8); a home other than the account's own profile (USERPROFILE set by a test) keeps ~/Downloads."""
    if sys.platform == "win32":
        try:
            prof = _known_folder("5E6C858F-0E22-4760-9AFE-EA3317B67173")          # FOLDERID_Profile
            dl = _known_folder("374DE290-123F-4565-9164-39C4925E467B")            # FOLDERID_Downloads
            if dl and prof and os.path.normcase(str(prof)) == os.path.normcase(str(Path.home())):
                return dl
        except (OSError, AttributeError, ValueError):
            pass
    return Path.home() / "Downloads"
