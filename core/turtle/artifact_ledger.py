"""Artifacts (0.2 M1): the finished outputs of the turtle's work, not every file it wrote.

What becomes an artifact (plans/MESH_IMMUNE_PLAN.md M1):
  (a) the task's declared result (the session's own "Main result:" line, turtle_files.declared_main; a ranked
      guess is NOT an artifact), only for a turn that serves a request (a task) and only when its kind is not
      "other" (code and config are work files),
  (b) an app Turtle registered during the turn,
  (c) a picture made by the picture step, a video the video tool rendered (<video>/out/ next to video.json),
  (d) anything the person promotes (owner only; a task cannot promote or demote). What the person removed is not
      put back by a later turn (only by promoting it again).
WIP files stay in the turtle folder and in the file activity record (turtle_files.py, artifacts.jsonl).

Record: <private state>/artifact_ledger.jsonl, append-only events, folded at read time (last event per id wins):
  {"op": "add", "id", "key", "kind", "title", "path"?, "app_id"?, "bytes"?, "sha256"?, "made_at", "turn_id"?,
   "request"?, "from_task"?, "origin": "own"|"shared", "shared_by"?: {"name", "fingerprint"}, "promoted": bool,
   "why": "main_result"|"app"|"picture"|"video"|"promoted"|"migrated", "kind_warning"?,
   "safe_mode"?: {"member", "turn_id", "ts", "why"}}   made by a turn in safe mode (core/turtle/taint.py; review
                                         RC A-B1): HELD until the person clears that member's safe mode after it
  {"op": "demote", "id", "t"}            the person took it off the list (the file stays where it is)
  {"op": "migrated", "t"}                old turns' main results and pictures were imported once
  {"op": "opened"|"saved"|"used", "id", "t"}   a received item was looked at / saved out / given to a task (M2)
Received rows (core/turtle/quarantine.py) also carry "ext", "link", "note"?, "offer_id"?; "why": "received".
One record type serves own and received artifacts (origin "shared" is written by the quarantine in M2/M3).

`organism turtle artifacts --json` (the app's only reader) prints:
  {"v": 2, "total": N, "more": bool, "artifacts": [{"id", "kind", "title", "path"?, "app_id"?, "url"?,
    "app_name"?, "bytes"?, "sha256"?, "made_at", "from_task"?, "turn_id"?, "origin", "shared_by"?, "promoted",
    "why", "exists": true|false|null, "kind_warning"?, "safe_mode"?: true, "safe_mode_why"?}]}   newest first
  A held artifact (safe_mode true) is treated like a received item by the app: never opened with its default app or
  revealed in the Finder, never thumbnailed in-process, never shared; Quick Look, or the jail for an app. The mark is
  kept on every later add of the same file (a promote or a clean turn's re-declare never lifts it); only clearing the
  member's safe mode after the mark was made does (safe_hold reads the taint record: one store).
Kinds (from content, never only from the name): video, image, document, table, app, audio, other.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import zipfile
from pathlib import Path

import turtle_files as tf

# owner decision 2 (2026-12-24): 100 MB per artifact, 1 GB per link per day. One value each, refit here only.
ARTIFACT_MAX_BYTES = 100 * 1024 * 1024
LINK_DAY_MAX_BYTES = 1024 * 1024 * 1024
HASH_MAX_BYTES = ARTIFACT_MAX_BYTES          # own artifacts above the share cap are listed without a hash
KINDS = ("video", "image", "document", "table", "app", "audio", "other")

EXT_KIND = {
    **{e: "video" for e in (".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi")},
    **{e: "image" for e in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp")},
    **{e: "document" for e in (".pdf", ".docx", ".doc", ".odt", ".pages", ".md", ".markdown", ".txt", ".rtf",
                               ".epub", ".pptx", ".key")},
    **{e: "table" for e in (".csv", ".tsv", ".xlsx", ".xls", ".numbers", ".ods")},
    **{e: "audio" for e in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".aiff", ".aif")},
    **{e: "app" for e in (".html", ".htm", ".svg")},     # SVG can carry script: an app (red-team M1 rule)
}
TEXT_FIRST = {".md", ".markdown", ".txt", ".csv", ".tsv", ".json", ".html", ".htm", ".svg"}


def path(state_dir: Path) -> Path:
    return state_dir / "artifact_ledger.jsonl"


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------------------------------------------------ kind sniffing
def _head(p: str, n: int = 4096) -> bytes:
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return b""
    try:
        if not _is_reg(fd):
            return b""
        return os.read(fd, n)
    except OSError:
        return b""
    finally:
        os.close(fd)


def _is_reg(fd: int) -> bool:
    import stat
    try:
        return stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        return False


def _zip_kind(p: str) -> str | None:
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()[:2000]
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError):
        return None
    if "word/document.xml" in names:
        return "document"
    if any(n.startswith("ppt/") for n in names):
        return "document"
    if any(n.startswith("xl/") for n in names):
        return "table"
    if "mimetype" in names and any(n.startswith("META-INF/") for n in names):
        return "document"          # epub / odt
    return None                    # a plain archive: other


def _text(head: bytes) -> str | None:
    if b"\x00" in head:
        return None
    try:
        return head.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start >= len(head) - 4:          # a character cut at the end of the head
            return head[:e.start].decode("utf-8", "replace")
        return None


def sniff(p: str) -> str:
    """The kind of a file from its first bytes (and, for zip and text files, a little of its structure).
    For the person's OWN files only: it opens zip files with zipfile (whole central directory, no entry cap). Bytes
    received from another turtle (M2) need their own capped inspector, never this as is."""
    h = _head(p)
    if not h:
        return "other"
    ext = Path(p).suffix.lower()
    if ext in TEXT_FIRST:                 # a note that happens to start with "BM" or "ID3" is still a note
        t = _text(h)
        if t is not None:
            return _text_kind(t, ext)
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"msf1", b"heim", b"heis", b"avif"):
            return "image"
        if brand in (b"M4A ", b"M4B ", b"M4P "):
            return "audio"
        return "video"
    if h.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio" if ext in (".oga", ".ogg") else "video"         # webm / matroska
    if h.startswith(b"RIFF") and h[8:12] == b"AVI ":
        return "video"
    if h.startswith(b"RIFF") and h[8:12] == b"WEBP":
        return "image"
    if h.startswith(b"RIFF") and h[8:12] == b"WAVE":
        return "audio"
    if h.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM", b"II*\x00", b"MM\x00*")):
        return "image" if not (h.startswith(b"BM") and ext not in (".bmp", ".dib")) else "other"
    if h.startswith((b"ID3", b"fLaC", b"OggS", b"FORM")) or (len(h) > 1 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0
                                                            and ext in (".mp3", ".aac", "")):
        return "audio"
    if h.startswith(b"%PDF-"):
        return "document"
    if h.startswith(b"{\\rtf"):
        return "document"
    if h.startswith(b"PK\x03\x04"):
        return _zip_kind(p) or "other"
    if h.startswith(b"\xd0\xcf\x11\xe0"):            # old Office (doc/xls): kind by name, content is a container
        return EXT_KIND.get(ext, "other") if ext in (".doc", ".xls") else "other"
    t = _text(h)
    if t is None:
        return "other"
    return _text_kind(t, ext)


def _text_kind(t: str, ext: str) -> str:
    low = t.lstrip()[:400].lower()
    if low.startswith("<svg") or (low.startswith("<?xml") and "<svg" in low):
        return "app"                                  # SVG runs script in a browser: treated as an app
    if ext in (".html", ".htm", "") and (low.startswith("<!doctype html") or low.startswith("<html")
                                         or (ext and "<" in low)):
        return "app"
    if ext in (".csv", ".tsv"):
        return "table"
    if ext == ".json":
        return "table" if re.match(r"\s*\[\s*\{", t) else "other"
    if ext in (".md", ".markdown", ".txt", ".rtf", ""):
        return "document"
    return "other"                                    # code, config: work files, never a guess at a document


def kind_warning(p: str, kind: str) -> str | None:
    """A plain warning when the file's name says another kind than its content (shown, never hidden)."""
    named = EXT_KIND.get(Path(p).suffix.lower())
    if named and named != kind:
        if kind == "other":
            return f"its name says {named}, but what is inside is not one"
        return f"its name says {named}, but it is {'an' if kind[0] in 'aeiou' else 'a'} {kind}"
    return None


# ------------------------------------------------------------------------------------------------ ledger
def _id(key: str) -> str:
    return "a_" + hashlib.sha256(key.encode()).hexdigest()[:16]


def _append(state_dir: Path, rows: list[dict]) -> None:
    if not rows:
        return
    t = now()
    for r in rows:                     # never dated in the future (a task can write what dates come from: a row
        if isinstance(r.get("made_at"), str) and r["made_at"] > t:     # dated 9999 would stay on top for good)
            r["made_at"] = t
        elif r.get("op") == "add" and not isinstance(r.get("made_at"), str):
            r["made_at"] = t
    state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(path(state_dir), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "a") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def _events(state_dir: Path) -> list[dict]:
    try:
        raw = path(state_dir).read_text(errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for ln in raw:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("op"), str):
            out.append(r)
    return out


def sha256_of(p: str, limit: int = HASH_MAX_BYTES) -> str | None:
    try:
        if os.path.getsize(p) > limit:
            return None
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        return h.hexdigest()
    except OSError:
        return None


def file_row(p: str, why: str, title: str | None = None, meta: dict | None = None, promoted: bool = False,
             look: bool = True) -> dict | None:
    """An add event for a file of the turtle's own (None when it is not a regular file). look=False (migration): a
    file in Desktop/Documents/Downloads/iCloud/another disk is not opened (macOS would ask the person); its kind comes
    from its name, no size, no hash."""
    p = os.path.normpath(p)
    if not look and tf.exists(p) is None:
        kind = EXT_KIND.get(Path(p).suffix.lower())
        if not kind or Path(p).suffix.lower() in (".html", ".htm", ".svg", ".svgz"):
            return None
        m = meta or {}
        return {"op": "add", "key": "file:" + p, "id": _id("file:" + p), "kind": kind,
                "title": (title or _title_from_name(p))[:120], "path": p, "made_at": m.get("made_at") or now(),
                "turn_id": m.get("turn_id"), "request": m.get("request"),
                "from_task": (m.get("from_task") or "")[:120] or None, "origin": "own", "promoted": promoted, "why": why}
    if not os.path.isfile(p) or os.path.islink(p):
        return None
    kind = sniff(p)
    try:
        size = os.path.getsize(p)
    except OSError:
        return None
    m = meta or {}
    row = {"op": "add", "key": "file:" + p, "id": _id("file:" + p), "kind": kind,
           "title": (title or _title_from_name(p))[:120], "path": p, "bytes": size,
           "sha256": sha256_of(p) if look else None,
           "made_at": m.get("made_at") or now(), "turn_id": m.get("turn_id"), "request": m.get("request"),
           "from_task": (m.get("from_task") or "")[:120] or None, "origin": "own", "promoted": promoted, "why": why}
    _mark(row, m)
    w = kind_warning(p, kind)
    if w:
        row["kind_warning"] = w
    return row


def app_row(app: dict, why: str, meta: dict | None = None) -> dict:
    m = meta or {}
    key = "app:" + str(app.get("id"))
    return _mark({"op": "add", "key": key, "id": _id(key), "kind": "app", "title": str(app.get("name") or "App")[:120],
                  "app_id": app.get("id"), "made_at": m.get("made_at") or now(), "turn_id": m.get("turn_id"),
                  "request": m.get("request"), "from_task": (m.get("from_task") or "")[:120] or None, "origin": "own",
                  "promoted": False, "why": why}, m)


def _mark(row: dict, meta: dict) -> dict:
    """The safe-mode mark (meta["safe_mode"], set by the harness for a turn in safe mode) on an own artifact."""
    sm = meta.get("safe_mode") if isinstance(meta, dict) else None
    if isinstance(sm, dict):
        row["safe_mode"] = {"member": str(sm.get("member") or "root"), "turn_id": sm.get("turn_id"),
                            "ts": float(sm.get("ts") or time.time()), "why": str(sm.get("why") or "")[:200]}
    return row


def _newer_mark(a, b):
    """Of two safe-mode marks the later one (the one a clear must come after); None when neither is a mark."""
    ma = a if isinstance(a, dict) else None
    mb = b if isinstance(b, dict) else None
    if not ma or not mb:
        return ma or mb
    try:
        return ma if float(ma.get("ts") or 0) >= float(mb.get("ts") or 0) else mb
    except (TypeError, ValueError):
        return ma


def _ts_of(utc) -> float:
    try:
        import calendar
        return float(calendar.timegm(time.strptime(str(utc), "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError, OverflowError):
        return 0.0


def safe_hold(row: dict, rec) -> str | None:
    """Why this artifact is still held as made in safe mode (None = it is the person's own like any other). rec is
    the taint record (taint.load) or None when it cannot be read (held: fail closed). Released only by a clear of
    the member that made it (or of all) AFTER the mark: a clear before it, or the member being clean now, is not one."""
    sm = row.get("safe_mode")
    if not isinstance(sm, dict):
        return None
    why = "made in safe mode" + (f": {str(sm.get('why'))[:160]}" if sm.get("why") else "")
    if not isinstance(rec, dict):
        return why
    try:
        ts = float(sm.get("ts") or 0)
    except (TypeError, ValueError):
        return why
    m = sm.get("member")
    last = 0.0
    try:
        last = float((rec.get("cleared_at") or {}).get(m, 0) or 0)
    except (TypeError, ValueError, AttributeError):
        pass
    for c in rec.get("cleared") or []:
        if isinstance(c, dict) and c.get("member") in (m, "*"):
            last = max(last, _ts_of(c.get("at")))
    return None if last > ts else why


def _title_from_name(p: str) -> str:
    stem = Path(p).stem
    stem = re.sub(r"^\d{8}T?\d{0,6}Z?[-_]", "", stem)          # picture files: <utc stamp>-<slug>
    words = re.sub(r"[-_]+", " ", stem).strip()
    return (words[:1].upper() + words[1:]) if words else Path(p).name


def fold(state_dir: Path) -> tuple[dict[str, dict], bool]:
    """{id: current row} (adds and demotes applied in order) and whether old turns were already migrated."""
    cur, migrated, _d = fold3(state_dir)
    return cur, migrated


def fold3(state_dir: Path) -> tuple[dict[str, dict], bool, set[str]]:
    """fold() plus the ids the person removed (a later turn does not put them back; only Add a file does)."""
    cur: dict[str, dict] = {}
    migrated = False
    demoted: set[str] = set()
    for e in _events(state_dir):
        op, i = e.get("op"), e.get("id")
        if op == "migrated":
            migrated = True
        elif op == "add" and isinstance(i, str) and e.get("kind") in KINDS:
            prev = cur.pop(i, None)
            row = {k: v for k, v in e.items() if k != "op"}
            if prev and prev.get("promoted") and not row.get("promoted"):
                row["promoted"] = True
            sm = _newer_mark(prev.get("safe_mode") if prev else None, row.get("safe_mode"))
            if sm and row.get("origin") != "shared":       # a later add never lifts the mark (A-B1)
                row["safe_mode"] = sm
            cur[i] = row                       # re-inserted: newest last
            if row.get("promoted"):
                demoted.discard(i)
        elif op == "demote" and isinstance(i, str):
            cur.pop(i, None)
            demoted.add(i)
        elif op == "opened" and isinstance(i, str) and i in cur:      # a received item was looked at (M2 eviction)
            cur[i]["opened_at"] = e.get("t")
    return cur, migrated, demoted


def count(state_dir: Path) -> int:
    """How many artifacts were ever added, each once, not counting the one-time import of old results (monotone: the
    app's 'new artifacts' badge; never opens a file)."""
    ids: set[str] = set()
    for e in _events(state_dir):
        if e.get("op") == "add" and e.get("why") != "migrated" and isinstance(e.get("id"), str):
            ids.add(e["id"])
    return len(ids)


# ------------------------------------------------------------------------------------------------ from a turn
VIDEO_SKIP = tf.BUILD_PARTS - {"logs"}


def from_turn(state_dir: Path, *, main: str | None, main_kind: str | None, items: list[tuple[str, str]],
              before: set[str] | None, apps: list[dict], roots: list[Path], meta: dict,
              started_at: str | None = None, started_epoch: float | None = None) -> int:
    """Add the artifacts a finished turn made: its main result, apps registered during it, the video tool's final render."""
    rows: list[dict] = []
    _cur, _m, demoted = fold3(state_dir)
    rroots = [Path(os.path.realpath(r)) for r in roots]
    by_url = {str(a.get("url") or "").rstrip("/"): a for a in apps}
    task = bool(meta.get("request"))      # a declared result counts for a task's turn only (not a member's own wall
    if task and main and main_kind == "app":            # work, a checker's verdict, a project's internals)
        base = re.match(r"^(https?://127\.0\.0\.1:\d+)", main)
        a = by_url.get(base.group(1)) if base else None
        if a:
            rows.append(app_row(a, "main_result", meta))
    elif task and main and main_kind == "file" and tf._allowed(main, rroots):
        r = file_row(main, "main_result", None, meta)
        if r and r["kind"] != "other":    # code, config, data dumps: work files (the person can still add one)
            rows.append(r)
    for a in apps:                     # an app registered while this turn ran
        if started_at and str(a.get("created_at") or "") >= started_at and not any(
                x.get("app_id") == a.get("id") for x in rows):
            rows.append(app_row(a, "app", meta))
    seen = {x.get("path") for x in rows}
    for p, act in items:
        p = os.path.normpath(p)
        if p in seen or act != "created" or (before is not None and p in before):
            continue
        parts = Path(p).parts
        if any(x.startswith(".") for x in parts[1:]) or any(x in VIDEO_SKIP for x in parts):
            continue
        if not tf._allowed(p, rroots) or EXT_KIND.get(Path(p).suffix.lower()) != "video":
            continue
        if Path(p).parent.name != "out" or not (Path(p).parent.parent / "video.json").is_file() \
                or Path(p).stem.startswith("draft"):
            continue                   # only the video tool's final render (<video>/out/video.*), not a draft or a
                                       # clip a task downloaded
        r = file_row(p, "video", None, meta)
        if r and r["kind"] == "video":
            rows.append(r)
            seen.add(p)
    if isinstance(meta.get("safe_mode"), dict):     # a turn in safe mode changed a file already listed: held again
        by_path = {r.get("path"): r for r in _cur.values() if r.get("origin") != "shared" and r.get("path")}
        hit = {os.path.normpath(p) for p, _act in items}
        # RC recheck N-B1: also what it changed outside its tool log (a shell write): every listed own artifact changed
        # since the turn started (the exact start when the harness gives it; else the second it started in)
        t0 = float(started_epoch) if isinstance(started_epoch, (int, float)) else _epoch(started_at)
        if t0 is not None:
            hit |= {p for p in by_path if _changed_since(p, t0, slack=0 if started_epoch else 1)}
        for p in sorted(hit):
            old = by_path.get(p)
            if old and old["id"] not in {x["id"] for x in rows}:
                rows.append(_mark({**old, "op": "add"}, meta))
    rows = [r for r in rows if r["id"] not in demoted]
    _append(state_dir, rows)
    return len(rows)


def _epoch(v) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        try:
            import calendar
            return float(calendar.timegm(time.strptime(v[:19], "%Y-%m-%dT%H:%M:%S")))
        except ValueError:
            return None
    return None


def _changed_since(p: str, t0: float, limit: int = 5000, slack: float = 1) -> bool:
    """The file (or anything in the folder, up to limit entries; past it: changed, fail closed) has a ctime at or
    after t0 (one second of slack). Links are not followed."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    if st.st_ctime >= t0 - slack:
        return True
    if not os.path.isdir(p) or os.path.islink(p):
        return False
    n = 0
    for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
        for x in (*dirnames, *filenames):
            n += 1
            if n > limit:
                return True
            try:
                if os.lstat(os.path.join(dirpath, x)).st_ctime >= t0 - slack:
                    return True
            except OSError:
                continue
    return False


def add_picture(state_dir: Path, p: str, title: str, meta: dict) -> int:
    r = file_row(p, "picture", title, meta)
    if not r or r["id"] in fold3(state_dir)[2]:
        return 0
    _append(state_dir, [r])
    return 1


# ------------------------------------------------------------------------------------------------ person's actions
def promote(state_dir: Path, p: str, roots: list[Path] | None = None, title: str | None = None) -> dict:
    """The person adds a file to Artifacts (any regular file they can read; the app's file picker)."""
    p = os.path.realpath(os.path.expanduser(p))
    if not os.path.isfile(p):
        raise ValueError("not a file: " + p)
    if not tf.openable(p):
        raise ValueError("a program or launcher cannot be an artifact (opening it would run it)")
    r = file_row(p, "promoted", title, {"from_task": None}, promoted=True)
    if not r:
        raise ValueError("not a regular file: " + p)
    _append(state_dir, [r])
    return r


def demote(state_dir: Path, ident: str) -> bool:
    cur, _m = fold(state_dir)
    if ident not in cur:
        return False
    _append(state_dir, [{"op": "demote", "id": ident, "t": now()}])
    return True


# ------------------------------------------------------------------------------------------------ migration
PICTURE_RE = re.compile(r"/images/\d{8}T?\d{0,6}Z?-[^/]+\.png$")


def migrate(state_dir: Path, turns: list[dict], apps: list[dict], declared=None) -> int:
    """Once: what older versions made becomes artifacts, dated when it was made: results old task turns DECLARED
    (declared(turn) -> (path or app address, file|app) from the session's own "Main result:" line; older versions
    also stored a ranked guess as `main`, which is never imported), pictures from the picture step, and apps Turtle
    registered. Files are not opened or hashed here (the app is waiting); WIP never comes in."""
    _cur, done = fold(state_dir)
    if done:
        return 0
    titles: dict[str, str] = {}
    pics: list[dict] = []
    try:
        raw = tf.path(state_dir).read_text(errors="replace").splitlines()[-20000:]
    except OSError:
        raw = []
    for ln in raw:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        if r.get("turn_id") and r.get("title"):
            titles[str(r["turn_id"])] = str(r["title"])
        if isinstance(r.get("path"), str) and PICTURE_RE.search(r["path"]) and r.get("action") == "created":
            pics.append(r)
    by_url = {str(a.get("url") or "").rstrip("/"): a for a in apps}
    rows: list[dict] = []
    keys: set[str] = set()

    def add(r: dict | None) -> None:
        if r and r["key"] not in keys:
            keys.add(r["key"])
            r["why"] = "migrated"
            rows.append(r)

    for t in turns:
        if not any(isinstance(x, str) and "requests" in x for x in (t.get("refs") or [])) or not t.get("main"):
            continue                       # same rule as from_turn: only a task's declared result
        main, kind = declared(t) if declared else (None, None)
        meta = {"made_at": t.get("ended_at"), "turn_id": t.get("turn_id"),
                "from_task": titles.get(str(t.get("turn_id"))), "request": None}
        if kind == "app" and isinstance(main, str):
            m = re.match(r"^(https?://127\.0\.0\.1:\d+)", main)
            a = by_url.get(m.group(1)) if m else None
            add(app_row(a, "migrated", meta) if a else None)
        elif kind == "file" and isinstance(main, str) and tf.shown(main):
            r = file_row(main, "migrated", None, meta, look=False)
            add(r if r and r["kind"] != "other" else None)
    for p in pics:
        add(file_row(p["path"], "picture", p.get("title"), {"made_at": p.get("t"), "turn_id": p.get("turn_id"),
                                                             "request": p.get("request"), "from_task": p.get("title")},
                     look=False))
    for a in apps:
        if not a.get("revoked"):
            add(app_row(a, "migrated", {"made_at": a.get("created_at")}))
    rows.sort(key=lambda r: str(r.get("made_at") or ""))
    rows.append({"op": "migrated", "t": now()})
    _append(state_dir, rows)
    return len(rows) - 1


# ------------------------------------------------------------------------------------------------ listing
def listing(state_dir: Path, apps: list[dict], limit: int = 200, which: str = "all", merge=None,
            held=None) -> dict:
    """The app's view: newest first; apps resolved to their current address (a revoked app is not listed).
    merge(row) -> row: the person's view adds a received item's own title and note (quarantine.peer_text); never
    inside a task. held(row) -> why or None: whether a safe-mode mark still holds (safe_hold with the taint record);
    not given: every marked row is held (fail closed)."""
    cur, _m = fold(state_dir)
    if merge:
        cur = {i: merge(dict(r)) for i, r in cur.items()}
    by_id = {a.get("id"): a for a in apps}
    rows = sorted(cur.values(), key=lambda r: str(r.get("made_at") or ""), reverse=True)
    if which == "mine":
        rows = [r for r in rows if r.get("origin") != "shared"]
    elif which == "shared":
        rows = [r for r in rows if r.get("origin") == "shared"]
    out = []
    total = 0
    for r in rows:
        if r.get("kind") == "app" and r.get("app_id") is not None:
            a = by_id.get(r["app_id"])
            if not a or a.get("revoked"):
                continue
        total += 1
        if len(out) > limit:
            continue
        x = {k: r.get(k) for k in ("id", "kind", "title", "path", "app_id", "bytes", "sha256", "made_at", "from_task",
                                   "turn_id", "origin", "shared_by", "promoted", "why", "kind_warning", "ext", "note",
                                   "link", "opened_at")
             if r.get(k) is not None}
        x.setdefault("origin", "own")
        x.setdefault("promoted", False)
        if r.get("safe_mode") and x["origin"] != "shared":
            why = held(r) if held else safe_hold(r, None)
            if why:
                x["safe_mode"], x["safe_mode_why"] = True, why
        if r.get("kind") == "app" and r.get("app_id") is not None:
            a = by_id.get(r["app_id"])
            if not a or a.get("revoked"):
                continue
            x["url"], x["app_name"] = a.get("url"), a.get("name")
            x["exists"] = tf.exists(str(a["dir"])) if a.get("dir") else True
        else:
            x["exists"] = tf.exists(r["path"]) if r.get("path") else False
        out.append(x)
    more = len(out) > limit
    return {"v": 2, "total": total, "more": more, "artifacts": out[:limit]}
