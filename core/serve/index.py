"""index.py — the gateway's read model: a disposable SQLite index of the organism's files.

The files stay the only truth. The index lives at .organism/run/index.sqlite; deleting it loses nothing (it is
rebuilt from the files on the next start). A watcher thread polls the watched paths every ORGANISM_SERVE_POLL_SEC
seconds (default 1; stdlib has no portable file-notification API) and re-reads only files whose size or mtime
changed: walls/**, surprises/**, patches/**, .organism/registry.json, .organism/run/active.json,
.organism/run/heartbeats/*, members' .swarms/{state.json,HANDOFF.md} and CANON.md, logs/water_audit.jsonl,
archive/index.jsonl.

Changes made outside the kit's commands (a wall written by hand, a status edited in place) have no journal event;
the watcher appends one with via="watcher" one poll later, if the kit has not journaled the same change by then.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
import organism_events as events  # noqa: E402
import snapshot  # noqa: E402

SCHEMA = """
CREATE TABLE IF NOT EXISTS walls (path TEXT PRIMARY KEY, channel TEXT, source TEXT, target TEXT, type TEXT,
  status TEXT, created_at TEXT, updated_at TEXT, urgency TEXT, summary TEXT, valid_adjudication INTEGER,
  input_type TEXT, mtime REAL, size INTEGER);
CREATE INDEX IF NOT EXISTS walls_target ON walls(target, status);
CREATE INDEX IF NOT EXISTS walls_source ON walls(source, status);
CREATE TABLE IF NOT EXISTS surprises (path TEXT PRIMARY KEY, row TEXT, mtime REAL, size INTEGER);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime REAL, size INTEGER);
"""
INDEX_VERSION = 2   # 2: wall summaries read nested answers and more text fields
WALL_COLS = ("path", "channel", "source", "target", "type", "status", "created_at", "updated_at", "urgency", "summary",
             "valid_adjudication", "input_type", "mtime", "size")


class Index:
    def __init__(self, root: Path, db_path: Path | None = None):
        self.root = Path(root)
        self.db_path = db_path or self.root / ".organism" / "run" / "index.sqlite"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = self._open()
        self.version = 0                 # bumps on every observed change
        self._snap = None
        self._snap_v = -1
        self._patches = None             # None = not scanned yet ([] is a normal, scanned state)
        self._pending_derived: list = []  # (event kwargs, key) waiting one poll for the kit's own journal entry
        self._journal_keys: set = set()
        self._journal_off = -1
        self.change = threading.Condition()
        self.refresh(emit=False)

    def _open(self) -> sqlite3.Connection:
        """Open the index; on any error or an older schema, delete it and start empty (it is disposable)."""
        for attempt in (1, 2):
            try:
                db = sqlite3.connect(str(self.db_path), check_same_thread=False)
                if db.execute("PRAGMA user_version").fetchone()[0] != INDEX_VERSION:
                    db.close()
                    raise sqlite3.DatabaseError("index schema version changed")
                db.executescript(SCHEMA)
                return db
            except sqlite3.DatabaseError:
                if attempt == 2:
                    raise
                for suffix in ("", "-journal", "-wal", "-shm"):
                    try:
                        Path(str(self.db_path) + suffix).unlink()
                    except OSError:
                        pass
                fresh = sqlite3.connect(str(self.db_path))
                fresh.execute(f"PRAGMA user_version = {INDEX_VERSION}")
                fresh.commit()
                fresh.close()
        raise RuntimeError("unreachable")

    # -------------------------------------------------------------- scanning
    def _stat(self, p: Path):
        try:
            st = p.stat()
            return st.st_mtime, st.st_size
        except OSError:
            return None

    def _files_changed(self, paths: list) -> bool:
        changed = False
        cur = self.db.execute("SELECT path, mtime, size FROM files").fetchall()
        known = {r[0]: (r[1], r[2]) for r in cur}
        for p in paths:
            rel = str(p.relative_to(self.root)) if p.is_absolute() else str(p)
            s = self._stat(self.root / rel)
            if s != known.get(rel):
                changed = True
                if s is None:
                    self.db.execute("DELETE FROM files WHERE path=?", (rel,))
                else:
                    self.db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (rel, s[0], s[1]))
        return changed

    def _member_files(self) -> list:
        out = [self.root / ".organism" / "registry.json", self.root / ".organism" / "run" / "active.json",
               self.root / "logs" / "water_audit.jsonl", self.root / "archive" / "index.jsonl",
               self.root / ".organism" / "console.json"]
        try:
            reg = json.loads((self.root / ".organism" / "registry.json").read_text())
            for m in reg.get("members", []):
                d = self.root / m.get("dir", ".")
                out += [d / ".swarms" / "state.json", d / ".swarms" / "HANDOFF.md", d / "CANON.md"]
        except (OSError, ValueError):
            pass
        hb = self.root / ".organism" / "run" / "heartbeats"
        if hb.is_dir():
            out += sorted(hb.glob("*.json"))
        out += sorted((self.root / "walls").glob("URGENT_*.json"))
        out += sorted((self.root / ".organism" / "run" / "actions").glob("*.json"))
        return out

    def refresh(self, emit: bool = True) -> bool:
        """One poll. Returns True if anything changed."""
        with self.lock:
            changed = False
            derived = []
            # walls
            seen = set()
            known = {r[0]: (r[1], r[2], r[3]) for r in self.db.execute("SELECT path, mtime, size, status FROM walls")}
            for d in sorted((self.root / "walls").glob("*-to-*")):
                if not d.is_dir():
                    continue
                for f in d.glob("*.json"):
                    rel = str(f.relative_to(self.root))
                    seen.add(rel)
                    s = self._stat(f)
                    if s is None:
                        continue
                    k = known.get(rel)
                    if k and (k[0], k[1]) == s:
                        continue
                    try:
                        w = json.loads(f.read_text())
                    except (OSError, ValueError):
                        w = None
                    row = snapshot.wall_row(self.root, f, w)
                    row["size"] = s[1]
                    row["mtime"] = s[0]
                    self.db.execute(f"INSERT OR REPLACE INTO walls ({','.join(WALL_COLS)}) VALUES "
                                    f"({','.join('?' * len(WALL_COLS))})",
                                    tuple(int(row[c]) if c == "valid_adjudication" else row.get(c) for c in WALL_COLS))
                    changed = True
                    if k is None:
                        derived.append(({"kind": "wall_written", "path": rel, "source": row["source"],
                                         "target": row["target"], "type": row["type"], "status": row["status"]},
                                        ("wall_written", rel)))
                    elif k[2] != row["status"]:
                        derived.append(({"kind": "wall_status", "path": rel, "status": row["status"],
                                         "previous": k[2], "type": row["type"]}, ("wall_status", rel, row["status"])))
            gone = set(known) - seen
            for rel in gone:
                self.db.execute("DELETE FROM walls WHERE path=?", (rel,))
                changed = True
            # surprises
            sk = {r[0]: (r[1], r[2]) for r in self.db.execute("SELECT path, mtime, size FROM surprises")}
            sseen = set()
            for f in (self.root / "surprises").glob("*/*.json"):
                rel = str(f.relative_to(self.root))
                sseen.add(rel)
                s = self._stat(f)
                if s is None or sk.get(rel) == s:
                    continue
                rows = [r for r in snapshot.scan_surprises_files(self.root, [f])]
                if rows:
                    self.db.execute("INSERT OR REPLACE INTO surprises VALUES (?,?,?,?)",
                                    (rel, json.dumps(rows[0]), s[0], s[1]))
                    changed = True
            for rel in set(sk) - sseen:
                self.db.execute("DELETE FROM surprises WHERE path=?", (rel,))
                changed = True
            # patches (few; rescan when the patches tree changes)
            pdirs = [self.root / "patches"] + sorted(p for p in (self.root / "patches").glob("*") if p.is_dir())
            pfiles = sorted((self.root / "patches").glob("*/*/manifest.json")) + \
                sorted((self.root / "patches").glob("*/manifest.json"))
            if self._files_changed(pdirs + pfiles) or self._patches is None:
                self._patches = snapshot.scan_patches(self.root)
                changed = True
            if self._files_changed(self._member_files()):
                changed = True
            self.db.commit()
            if emit:
                self._emit_derived(derived)
            if changed:
                self.version += 1
        if changed:
            with self.change:
                self.change.notify_all()
        return changed

    def _emit_derived(self, new: list) -> None:
        """Journal changes nobody journaled: wait one poll for the kit's own event, then write a watcher event."""
        evs, end = events.read(self.root, since=self._journal_off, limit=100000)
        for e in evs:
            if e.get("kind") == "wall_written":
                self._journal_keys.add(("wall_written", e.get("path")))
            elif e.get("kind") == "wall_status":
                self._journal_keys.add(("wall_status", e.get("path"), e.get("status")))
        if evs:
            self._journal_off = evs[-1]["id"]
        due, self._pending_derived = self._pending_derived, new
        for ev, key in due:
            if key not in self._journal_keys:
                kw = dict(ev)
                kind = kw.pop("kind")
                events.emit(self.root, kind, by="unknown", via="watcher", **kw)
                self._journal_keys.add(key)
        if len(self._journal_keys) > 200000:
            self._journal_keys.clear()

    # -------------------------------------------------------------- queries
    def walls(self) -> list:
        with self.lock:
            rows = self.db.execute(f"SELECT {','.join(WALL_COLS)} FROM walls").fetchall()
        out = []
        for r in rows:
            d = dict(zip(WALL_COLS, r))
            d["valid_adjudication"] = bool(d["valid_adjudication"])
            d.pop("size", None)
            out.append(d)
        return out

    def surprises(self) -> list:
        with self.lock:
            return [json.loads(r[0]) for r in self.db.execute("SELECT row FROM surprises")]

    def patches(self) -> list:
        return list(self._patches or [])

    def snapshot(self) -> dict:
        with self.lock:
            if self._snap is not None and self._snap_v == self.version:
                return self._snap
            v = self.version
        last = events.tail(self.root, 1)
        snap = snapshot.organism_snapshot(self.root, self.walls(), self.surprises(), self.patches(),
                                          last_event_id=last[-1]["id"] if last else None)
        with self.lock:
            self._snap, self._snap_v = snap, v
        return snap

    def run_watcher(self, stop: threading.Event) -> None:
        period = max(0.2, float(os.environ.get("ORGANISM_SERVE_POLL_SEC", "1") or 1))
        while not stop.wait(period):
            try:
                self.refresh()
            except Exception as e:          # a bad file must not kill the watcher; report and keep polling
                print(f"[organism serve] index refresh error: {e!r}", file=sys.stderr)
