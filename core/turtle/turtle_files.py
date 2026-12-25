"""Artifacts: every file the turtle created or edited, from its own records (the tool calls in each turn's log and the
pictures it made), never from a guess over folders. artifacts.jsonl in the turtle's private state, append-only.

One line: {"t", "path", "action": created|edited, "turn_id", "member", "request", "title", "kind", "bytes"}.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

WRITE_TOOLS = {"write", "create"}
EDIT_TOOLS = {"edit", "multiedit", "patch", "str_replace", "apply_patch", "notebookedit"}
TEXT_EXT = {".md", ".txt", ".csv", ".json", ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".sh", ".yaml",
            ".yml", ".toml", ".swift", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".sql", ".xml", ".log", ".rtf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tiff", ".bmp", ".svg"}
SKIP_PARTS = {".git", "node_modules", "__pycache__", ".organism", ".swarms", "logs", ".venv", ".cache"}
SNAP_MAX_FILES = 20000
SNAP_MAX_DEPTH = 6
MAX_LOG_BYTES = 20 << 20


def path(state_dir: Path) -> Path:
    return state_dir / "artifacts.jsonl"


def kind_of(p: str) -> str:
    ext = Path(p).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext == ".pdf":
        return "pdf"
    if ext in TEXT_EXT:
        return "text"
    return "other"


def _paths(inp: dict) -> list[str]:
    out = [inp.get(k) for k in ("filePath", "file_path", "path", "notebook_path")]
    for e in inp.get("edits") or []:                 # multiedit-style inputs
        if isinstance(e, dict):
            out.append(e.get("filePath") or e.get("file_path"))
    pt = inp.get("patchText") or inp.get("patch")    # apply_patch (GPT-family models): "*** Update File: <path>"
    if isinstance(pt, str):
        out += re.findall(r"^\*\*\* (?:Add|Update) File: (.+?)\s*$", pt, re.M)
    return [x for x in out if isinstance(x, str) and x]


def from_log(log: Path, base: Path) -> list[tuple[str, str]]:
    """[(absolute path, created|edited)] from a turn's log (OpenCode --format json, or Claude stream-json), in order;
    only tool calls that finished. Relative paths are taken from `base` (the member's working folder)."""
    out: list[tuple[str, str]] = []
    try:
        if log.stat().st_size > MAX_LOG_BYTES:
            return out
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        calls = []
        part = o.get("part") if isinstance(o.get("part"), dict) else {}
        if part.get("type") == "tool":                                 # OpenCode
            st = part.get("state") if isinstance(part.get("state"), dict) else {}
            if st.get("status") == "completed" and isinstance(st.get("input"), dict):
                calls.append((str(part.get("tool") or ""), st["input"]))
        msg = o.get("message") if isinstance(o.get("message"), dict) else None
        if o.get("type") == "assistant" and msg and isinstance(msg.get("content"), list):    # Claude
            for c in msg["content"]:
                if isinstance(c, dict) and c.get("type") == "tool_use" and isinstance(c.get("input"), dict):
                    calls.append((str(c.get("name") or ""), c["input"]))
        for name, inp in calls:
            n = name.lower()
            if n not in WRITE_TOOLS | EDIT_TOOLS:
                continue
            for p in _paths(inp):
                ap = Path(p) if os.path.isabs(p) else base / p
                out.append((os.path.normpath(str(ap)), "created" if n in WRITE_TOOLS else "edited"))
    return out


def snapshot(roots: list[Path]) -> dict:
    """{path: (mtime_ns, size)} of the files under these folders (not .git, logs, node_modules, ...; at most
    SNAP_MAX_FILES, SNAP_MAX_DEPTH levels): compared after a turn to find what its commands wrote."""
    out: dict = {}
    for r in roots:            # a cap per folder: a big organism folder must not hide the folders the person gave
        n0 = len(out)
        base = len(Path(r).parts)
        for d, dirs, files in os.walk(r):
            if len(Path(d).parts) - base >= SNAP_MAX_DEPTH:
                dirs[:] = []
            dirs[:] = [x for x in dirs if x not in SKIP_PARTS]
            for f in files:
                p = os.path.join(d, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[p] = (st.st_mtime_ns, st.st_size)
                if len(out) - n0 >= SNAP_MAX_FILES:
                    break
            if len(out) - n0 >= SNAP_MAX_FILES:
                break
    return out


def changed_since(before: dict, roots: list[Path]) -> list[tuple[str, str]]:
    """[(path, created|edited)] for files new or changed since `before` (a snapshot of the same folders)."""
    after = snapshot(roots)
    return [(p, "created" if p not in before else "edited") for p, v in after.items() if before.get(p) != v]


def _allowed_lexical(p: str, roots: list[Path]) -> bool:
    """_allowed without resolving links (no file system access)."""
    if any(part in SKIP_PARTS for part in Path(p).parts) or ".." in Path(p).parts:
        return False
    return any(p == str(r) or p.startswith(str(r).rstrip("/") + "/") for r in roots)


def _allowed(p: str, roots: list[Path]) -> bool:
    if any(part in SKIP_PARTS for part in Path(p).parts):
        return False
    p = os.path.realpath(p)           # /tmp vs /private/tmp, a granted folder reached through a link
    for r in roots:
        try:
            Path(p).relative_to(r)
            return True
        except ValueError:
            continue
    return False


def record(state_dir: Path, items: list[tuple[str, str]], roots: list[Path], meta: dict,
           before: set[str] | None = None) -> int:
    """Append each file (once per turn: the strongest action wins; 'created' only if it did not exist before the
    turn, when `before` is known). roots: folders whose files are listed (the organism + folders granted)."""
    seen: dict[str, str] = {}
    roots = [Path(os.path.realpath(r)) for r in roots]
    for p, act in items:
        if not _allowed(p, roots):
            continue
        if act == "created" and before is not None and p in before:
            act = "edited"
        if seen.get(p) != "created":
            seen[p] = act if p not in seen else ("created" if "created" in (seen[p], act) else "edited")
    if not seen:
        return 0
    lines = []
    for p, act in seen.items():
        try:
            size = os.path.getsize(p)
        except OSError:
            continue           # written and then removed in the same turn: nothing to show
        lines.append(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "path": p, "action": act,
                                 "kind": kind_of(p), "bytes": size, **meta}) + "\n")
    if lines:
        state_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(path(state_dir), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write("".join(lines))
    return len(lines)


def count(state_dir: Path) -> int:
    """How many files were recorded (lines in the record), without opening or checking any of them (the app polls
    this: no access to the person's folders)."""
    try:
        with open(path(state_dir), "rb") as f:
            return sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 20), b""))
    except OSError:
        return 0


def listing(state_dir: Path, limit: int = 200, max_files: int | None = None) -> list[dict]:
    """Newest first, grouped by task: [{title, turn_id, request, t, files: [{path, name, action, kind, bytes,
    exists, t}]}]. A file written by several tasks shows under each. max_files stops after that many files in all,
    so a page of the Files tab only looks at (stats) the files it shows (owner 2026-12-17: hundreds of screenshots
    made the tab slow)."""
    try:
        raw = path(state_dir).read_text(errors="replace").splitlines()
    except OSError:
        return []
    recs = []
    for ln in raw[-5000:]:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("path"), str):
            recs.append(r)
    groups: dict[str, dict] = {}
    order: list[str] = []
    nfiles = 0
    for r in reversed(recs):
        if nfiles >= limit * 5 or (max_files is not None and nfiles >= max_files):
            break
        key = r.get("request") or r.get("turn_id") or r.get("t", "")
        g = groups.get(key)
        if g is None:
            if len(order) >= limit:
                continue
            g = groups[key] = {"title": r.get("title") or "A task", "turn_id": r.get("turn_id"),
                               "request": r.get("request"), "t": r.get("t"), "files": []}
            order.append(key)
        if any(f["path"] == r["path"] for f in g["files"]):
            continue
        nfiles += 1
        g["files"].append({"path": r["path"], "name": Path(r["path"]).name, "action": r.get("action"),
                           "kind": r.get("kind") or kind_of(r["path"]), "bytes": r.get("bytes"),
                           "exists": exists(r["path"]), "t": r.get("t")})
    return [groups[k] for k in order]


PROTECTED = ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")     # macOS privacy-protected folders


def exists(p: str) -> bool | None:
    """True / False, or None when it was not checked: on a Mac, files in Desktop, Documents, Downloads, iCloud Drive
    or on another disk are not looked at (the app lists Files often; looking would make macOS ask the person, from
    the app, every time), and a refused look is not 'gone'."""
    if sys.platform == "darwin":
        home = os.path.expanduser("~")
        if p.startswith("/Volumes/") or any(p == f"{home}/{d}" or p.startswith(f"{home}/{d}/") for d in PROTECTED):
            return None
    try:
        os.stat(p)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return None


# ------------------------------------------------------------------ the turn's main result ("Open" in the feed)
# Owner 2026-12-15: Open on a finished task went to .DS_Store (the first changed file in name order) instead of the app's
# page. A turn's files are now ranked; hidden files and build output never become the thing to open.
BUILD_PARTS = {"node_modules", "__pycache__", ".next", ".nuxt", ".cache", "coverage", ".venv", "venv", "target",
               ".turbo", ".parcel-cache", ".svelte-kit", "logs",
               "browser-runtime", "browser-check", "browser-capture", "browser-flow", "browser-review"}   # check output
SOFT_BUILD_PARTS = {"dist", "build", "out"}        # a built copy: only when nothing else is there
JUNK_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "poetry.lock", "Gemfile.lock",
              "Thumbs.db", "desktop.ini", "HANDOFF.md", "CANON.md", "state.json"}
JUNK_EXT = {".map", ".log", ".lock", ".pyc", ".pyo", ".tmp", ".swp", ".o", ".class", ".jsonl", ".bak"}
DOC_EXT = {".pdf", ".docx", ".doc", ".odt", ".pages", ".md", ".txt", ".rtf", ".csv", ".xlsx", ".xls", ".pptx",
           ".key", ".numbers", ".epub"}
MEDIA_EXT = IMAGE_EXT | {".mp4", ".mov", ".webm", ".mp3", ".wav", ".m4a", ".gif"}
MAIN_LINE = re.compile(r"^\s*[*_]*\s*main result\s*[*_]*\s*:\s*[*_]*\s*(.+?)\s*$", re.I | re.M)
# (review M1) never offered to open: a click would run it (Terminal, an installer, a script) outside the task's sandbox
LAUNCH_EXT = {".command", ".tool", ".terminal", ".app", ".webloc", ".inetloc", ".fileloc", ".workflow", ".scpt",
              ".scptd", ".applescript", ".pkg", ".mpkg", ".dmg", ".sh", ".bash", ".zsh", ".csh", ".jar", ".url",
              ".desktop", ".action", ".prefPane", ".py", ".pyw", ".pl", ".rb", ".saver", ".kext", ".shortcut", ".terminal", ".exe", ".bat", ".ps1"}


def openable(p: str) -> bool:
    """Safe to hand to the system's Open: not a launcher type and not an executable file."""
    if Path(p).suffix.lower() in {e.lower() for e in LAUNCH_EXT}:
        return False
    try:
        return not (os.stat(p).st_mode & 0o111)
    except OSError:
        return False


def shown(p: str) -> bool:
    """A file a person would want to open: not hidden (a dot-file or inside a dot-folder: .DS_Store, .git, .organism),
    not build or tool output (node_modules, caches, lock files, source maps, logs)."""
    parts = Path(p).parts
    name = parts[-1] if parts else ""
    if not name or name.endswith("~") or ".tmp." in name:
        return False
    if any(x.startswith(".") for x in parts[1:]) or any(x in BUILD_PARTS for x in parts):
        return False
    return name not in JUNK_NAMES and Path(name).suffix.lower() not in JUNK_EXT


def score(p: str, action: str = "edited", from_tool: bool = False) -> float:
    ext = Path(p).suffix.lower()
    name = Path(p).name.lower()
    s = 0.0
    if name in ("index.html", "index.htm"):
        s += 100
    elif ext in (".html", ".htm"):
        s += 60
    elif ext in DOC_EXT:
        s += 30 if name in ("readme.md", "notes.md", "todo.md") else 50
    elif ext in MEDIA_EXT:
        s += 40
    elif ext in (".js", ".ts", ".tsx", ".jsx", ".css", ".py", ".swift", ".go", ".rs", ".sh"):
        s += 10
    elif ext in (".json", ".yaml", ".yml", ".toml"):
        s += 3
    if action == "created":
        s += 15
    if from_tool:
        s += 5
    if any(x in SOFT_BUILD_PARTS for x in Path(p).parts):
        s -= 80
    return s - 2 * len(Path(p).parts)


def ranked(items: list[tuple[str, str]], roots: list[Path], tool_paths: set[str] | None = None) -> list[str]:
    """The turn's files a person would open, best first: existing, inside the allowed folders, shown()."""
    best: dict[str, str] = {}
    for p, act in items:
        p = os.path.normpath(p)
        if best.get(p) != "created":
            best[p] = act
    roots = [Path(os.path.realpath(r)) for r in roots]
    out = []
    for p, act in best.items():
        if not shown(p) or not _allowed(p, roots) or not os.path.isfile(p) or os.path.islink(p) or not openable(p):
            continue
        out.append((score(p, act, p in (tool_paths or set())), p))
    out.sort(key=lambda x: (-x[0], x[1]))
    return [p for _s, p in out]


def declared_main(final: str | None, apps: list[dict], roots: list[Path], look: bool = True) -> tuple[str | None, str | None]:
    """The session's own 'Main result: <path or app address>' (last of its last three such lines), when it names a
    file inside the allowed folders or an app Turtle serves: (what to open, app|file), else (None, None). Only this
    is a DECLARED result (an artifact); main_result's fallbacks are guesses for the feed's Open."""
    by_url = {a["url"].rstrip("/"): a for a in apps if isinstance(a.get("url"), str)}
    rroots = [Path(os.path.realpath(r)) for r in roots]
    for m in reversed(MAIN_LINE.findall(final or "")[-3:]):
        cand = m.strip().strip("`'\"<>*_").strip()
        um = re.match(r"^(https?://(?:127\.0\.0\.1|localhost):\d+)(/\S*)?$", cand)
        if um and um.group(1).replace("localhost", "127.0.0.1") in by_url:
            return um.group(1).replace("localhost", "127.0.0.1") + (um.group(2) or "/"), "app"
        if not look and cand.startswith("/") and exists(cand) is None:      # upgrade import: never stat a file
            p = os.path.normpath(cand)                                    # macOS would ask about (Documents...)
            if _allowed_lexical(p, rroots) and shown(p) and Path(p).suffix.lower() not in {e.lower() for e in LAUNCH_EXT}:
                return p, "file"
            continue
        if cand.startswith("/") and os.path.isfile(cand) and not os.path.islink(cand) and _allowed(cand, rroots) \
                and shown(cand) and openable(cand):
            p = os.path.normpath(cand)
            for a in apps:
                d = str(a.get("dir") or "")
                if d and p.startswith(d.rstrip("/") + "/") and Path(p).suffix.lower() in (".html", ".htm"):
                    rel = os.path.relpath(p, d)
                    return a["url"].rstrip("/") + "/" + ("" if rel == "index.html" else rel), "app"
            return p, "file"
    return None, None


def main_result(final: str | None, files: list[str], apps: list[dict], roots: list[Path]) -> tuple[str | None, str | None]:
    """(what Open opens, its kind: app|file) for a finished turn, or (None, None).
    1. 'Main result: <path or app address>' in the session's last message (declared_main); 2. an app whose folder
    this turn wrote; 3. the best ranked file."""
    got = declared_main(final, apps, roots)
    if got[0]:
        return got
    for a in apps:
        d = str(a.get("dir") or "").rstrip("/")
        if d and any(f.startswith(d + "/") for f in files):
            return a["url"], "app"
    if files:
        return files[0], "file"
    return None, None
