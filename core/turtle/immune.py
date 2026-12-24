"""immune.py — Turtle's safety checks (0.2 M4, plan MESH_IMMUNE_PLAN.md "M4", slimmed per the red-team). Stdlib only.

Turtle cannot be made unbreakable (A9: something new always arrives). It can notice when something that is not the
person, and not Turtle doing what the person asked, acts on it, and say so in plain words with one thing to do.

What is checked (each check is a small function; every finding goes to ONE place, alerts.jsonl here):
  * who Turtle is (its "DNA"): the charters (CLAUDE.md of root and each helper), the helper roster, the organism
    settings and the rules. A task may change them (helpers write their own charters); every change is recorded
    with the task that made it. A change while NO task was running (another program, or a person editing by hand)
    is an alert, with "Put back the earlier version". A change by a helper in safe mode is an alert too (the
    sandbox should have stopped it).
  * Turtle's own program files (inside the app): any change under the same app version is an alert.
  * work nobody asked for: turns that serve no open request of the person's (helpers feeding each other with no
    request of yours open). Many in a day is an alert.
  * the network of tasks that may not use the internet (safe mode, own-browser tasks): they reach the internet only
    through Turtle's own proxy (netproxy.py), which lets through only their model's company; anything else they try
    is refused there and is an alert.
  * the person's own browser (core/browser_own): bursts of page actions, many new sites in one task, and an action
    that needs a yes right after the task read a page that gave orders to an AI.
  * things other turtles sent that Turtle refused (core/turtle/quarantine.py refused.jsonl): an alert each.
  * the checks themselves: every run leaves a heartbeat; the app (another process) says "Turtle's safety checks
    stopped running" when it is older than two periods.

Where: <private state>/<organism id>/immune.noindex/ (no Spotlight). Every task is denied reading and writing it
(core/turtle/access.py SEALED), so a task can neither read what is watched nor clear an alert. Plain files, not
signed: a task cannot reach them, and a program of the same user outside the sandbox could read any key kept next to
them too (said plainly; M5 puts snapshot signing behind the Keychain).

Never automatic: alerts suggest an action (pause a helper, pause a connection, stop the browser, put a file back);
the person decides (LB-M-8). The checks cannot be turned off from a task (they run in the 5-minute service check, a
separate process, and from the loop around each task; their files are denied to tasks).

  organism turtle immune app-state                 JSON for the app (open alerts, last check, recent changes)
  organism turtle immune alerts [--all] [--json]   the alerts
  organism turtle immune ack <id|all> [--as expected|handled]   the person has seen it
  organism turtle immune put-back <alert id>       restore the earlier version of a changed file (DNA alerts)
  organism turtle immune check [--json]            run the checks now
"""
from __future__ import annotations

import collections
import contextlib
import fcntl
import hashlib
import json
import os
import plistlib
import re
import secrets
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT / "lib"))

DIR = "immune.noindex"
PERIOD = 300               # the service check (launchd every 5 min on macOS, cron on Linux) runs tick()
LATE_AFTER = 2 * PERIOD + 120
ALERTS_MAX = 2000          # lines kept in alerts.jsonl (oldest acknowledged dropped first)
CHANGES_MAX = 1000
PREV_MAX_BYTES = 512 * 1024    # earlier versions of DNA files kept for "Put back" (each); larger files: not kept
PREV_MAX_FILES = 300
DNA_MAX_FILES = 5000
RUNNING_STALE = 6 * 3600   # a "task running" marker older than this is ignored (the loop died mid-task)
# work nobody asked for (red-team M4: a counter, not a score). Starting values, one place, refit from use (SW-5).
UNASKED_DAY_MAX = 12
# own browser (plan B sensors). Starting values.
BURST_ACTIONS, BURST_SECONDS = 30, 60
NEW_SITES_MAX = 5
KIT_PARTS = ("bin", "core", "lib", "rules", "templates")
SKIP_DIRS = {"node_modules", ".git"}      # __pycache__ IS watched: Python loads a planted .pyc (review M1)
SEVERITY = ("info", "elevated", "critical")

_lock = threading.RLock()
_tl = threading.local()


# ------------------------------------------------------------------ store
def _session() -> bool:
    import owner_seal
    return owner_seal.in_session()


def store_exists(root: Path) -> bool:
    """True when the checks have a record here (without creating anything)."""
    import owner_seal
    return (owner_seal.private_base(Path(root)) / DIR / "state.json").is_file()


def base(root: Path) -> Path:
    import owner_seal
    d = owner_seal.private_base(Path(root)) / DIR
    if d.is_symlink():
        raise OSError(f"{d} is a link")
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


@contextlib.contextmanager
def _locked(b: Path):
    """Across processes (flock) and re-entrant inside one thread (an alert raised while a check holds the lock)."""
    if getattr(_tl, "depth", 0):
        _tl.depth += 1
        try:
            yield
        finally:
            _tl.depth -= 1
        return
    fd = os.open(b / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _tl.depth = 1
        yield
    finally:
        _tl.depth = 0
        os.close(fd)


def _rj(p: Path, default):
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _wj(p: Path, obj) -> None:
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{secrets.token_hex(3)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(obj, indent=1, default=str) + "\n")
    os.replace(tmp, p)


def _append(p: Path, obj) -> None:
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(obj, default=str) + "\n")


def _lines(p: Path, last: int | None = None) -> list[dict]:
    try:
        raw = p.read_text(errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for ln in raw[-last:] if last else raw:
        try:
            v = json.loads(ln)
        except ValueError:
            continue
        if isinstance(v, dict):
            out.append(v)
    return out


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _state(b: Path) -> dict:
    """The checks' own record. A record that exists but cannot be read is marked _damaged (the caller alerts and
    starts over; review 020 test.6 M2: never silently)."""
    p = b / "state.json"
    try:
        d = json.loads(p.read_text())
        if not isinstance(d, dict):
            raise ValueError("not an object")
    except FileNotFoundError:
        d = {}
    except (OSError, ValueError):
        d = {"_damaged": True}
    d.setdefault("v", 1)
    return d


def _marker(root: Path, name: str) -> Path:
    """Small marks in the turtle's private state (outside immune.noindex): the checks' records were made once, the app
    asked once. A store that disappears while its mark stays is an alert."""
    import slot
    return slot.state_dir(Path(root)) / name


def _start(root: Path, b: Path, st: dict) -> None:
    """Every entry point, under the lock: a damaged or removed record is said, then the checks start over."""
    if st.pop("_damaged", False):
        st.clear()
        st["v"] = 1
        st["born"] = time.time()          # one alert for one event (not "removed" too)
        alert(root, "records", "Turtle's safety records were damaged, so the checks started over. If you did not do "
              "this, something else on this Mac changed Turtle's private files.", severity="elevated")
    if not st.get("born"):
        m = _marker(root, "immune_born")
        if m.exists():
            alert(root, "records", "Turtle's safety records were removed, so the checks started over. If you did "
                  "not do this, something else on this Mac changed Turtle's private files.", severity="elevated")
        else:
            with contextlib.suppress(OSError):
                fd = os.open(m, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                os.close(fd)
        st["born"] = time.time()


def _notice(root: Path, text: str) -> None:
    """The app's notification path (turtle notices.jsonl, kind 'alert'; core/turtle/turtle.py notice())."""
    try:
        import slot
        p = slot.state_dir(Path(root)) / "notices.jsonl"
        if not p.is_symlink():
            _append(p, {"ts": _now(), "kind": "alert", "text": text})
    except OSError:
        pass


def alert(root: Path, sensor: str, text: str, action: dict | None = None, key: str | None = None,
          detail: dict | None = None, severity: str = "elevated", notify: bool = True) -> str | None:
    """Record one finding in plain words. key: an open alert with the same key is not repeated (None = always new).
    action: what the app offers, {"kind": pause_member|pause_link|stop_browser|put_back|clear_taint|none, ...}.
    Returns the alert id (None when it repeated an open one or could not be written). Never raises; never from a
    session (a task cannot write here on macOS; elsewhere the kit's own commands refuse)."""
    if _session():
        return None
    try:
        b = base(root)
        with _lock, _locked(b):
            if key:
                acks = _rj(b / "acks.json", {})
                for a in reversed(_lines(b / "alerts.jsonl", 400)):
                    if a.get("key") == key and a.get("id") not in acks:
                        return None
            aid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)
            row = {"id": aid, "at": _now(), "ts": time.time(), "sensor": sensor,
                   "severity": severity if severity in SEVERITY else "elevated", "text": str(text)[:600],
                   "action": action or {"kind": "none"}, "key": key, "detail": detail or {}}
            _append(b / "alerts.jsonl", row)
            _trim(b)
        if notify:
            _notice(root, text)
        return aid
    except OSError:
        return None


def _trim(b: Path) -> None:
    p = b / "alerts.jsonl"
    try:
        if p.stat().st_size < 1_500_000:
            return
    except OSError:
        return
    rows = _lines(p)
    acks = _rj(b / "acks.json", {})
    if len(rows) > ALERTS_MAX:
        drop = len(rows) - ALERTS_MAX
        keep = []
        for r in rows:
            if drop and r.get("id") in acks:
                drop -= 1
                acks.pop(r.get("id"), None)
                continue
            keep.append(r)
        rows = keep[-ALERTS_MAX:]
        tmp = p.with_name(".alerts.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("".join(json.dumps(r, default=str) + "\n" for r in rows))
        os.replace(tmp, p)
        _wj(b / "acks.json", acks)


def alerts(root: Path, open_only: bool = True, last: int = 200) -> list[dict]:
    b = base(root)
    acks = _rj(b / "acks.json", {})
    out = []
    for a in _lines(b / "alerts.jsonl", 2000):
        a["acked"] = acks.get(a.get("id"))
        if open_only and a["acked"]:
            continue
        out.append(a)
    return out[-last:]


def ack(root: Path, which: str, how: str = "handled") -> list[str]:
    if _session():
        raise PermissionError("alerts are dismissed by the person (the app or their own shell), never from a task")
    b = base(root)
    with _lock, _locked(b):
        acks = _rj(b / "acks.json", {})
        want = set(str(which).split(","))          # one id, several joined by commas, or all
        ids = [a["id"] for a in _lines(b / "alerts.jsonl", 2000) if a.get("id") not in acks
               and (which == "all" or a.get("id") in want)]
        for i in ids:
            acks[i] = {"at": _now(), "as": how if how in ("expected", "handled") else "handled"}
        _wj(b / "acks.json", acks)
    return ids


# ------------------------------------------------------------------ DNA: who Turtle is
# per folder (root and every helper): what the agents load as instructions or settings. AGENTS.md is usually a link
# to CLAUDE.md: its TARGET is watched (a retargeted link is a change). Hooks in .claude/settings*.json run commands.
DNA_NAMES = ("CLAUDE.md", "AGENTS.md", "CLAUDE.local.md", "GEMINI.md", ".mcp.json", "opencode.json", "opencode.jsonc",
             ".claude/settings.json", ".claude/settings.local.json")
AGENT_DIRS = (".claude", ".opencode", ".gemini", ".agents")
AGENT_DIR_SKIP = {".gitignore", "package.json", "package-lock.json", "bun.lock", "bun.lockb"}   # OpenCode's upkeep
DNA_SETTINGS = (".organism/registry.json", ".organism/organism.json", ".organism/open_endpoints.json",
                "rules/source.json")


def dna_files(root: Path) -> list[Path]:
    """The files that make this turtle itself and that a task may write: the organism settings first, then per folder
    (root and every helper) the charters and agent settings, then the rules. Links are listed, never followed."""
    root = Path(root)
    out: list[Path] = [root / rel for rel in DNA_SETTINGS if (root / rel).is_file() or (root / rel).is_symlink()]
    dirs = [root]
    try:
        if not (root / ".organism" / "registry.json").is_file():
            raise FileNotFoundError("no roster yet")
        sys.path.insert(0, str(KIT / "core" / "registry"))
        import reg
        for m in reg.load(root).get("members", []):
            try:
                d = reg.member_dir(root, m)
            except Exception:      # noqa: BLE001
                continue
            if d not in dirs:
                dirs.append(d)
    except (Exception, SystemExit):      # noqa: BLE001 -- no roster yet: root only
        pass
    for d in dirs:                   # every charter first (review recheck5 D3: a big folder cannot crowd them out)
        for n in DNA_NAMES:
            p = d / n
            if p.is_symlink() or p.is_file():
                out.append(p)

    def walk(top: Path, skip=()):
        if top.is_symlink():
            out.append(top)
            return
        if not top.is_dir():
            return
        for dp, dns, fns in os.walk(top):
            dns[:] = sorted(x for x in dns if x not in ("node_modules", ".git"))
            for fn in sorted(fns):
                q = Path(dp) / fn
                if fn not in skip and (q.is_symlink() or q.is_file()):
                    out.append(q)
            if len(out) >= DNA_MAX_FILES:
                return
    for d in dirs:                   # plugins, hooks, extensions the agents load (review recheck4 S1)
        for ad in AGENT_DIRS:
            walk(d / ad, AGENT_DIR_SKIP)
    try:                             # the agent tools' own config folders, whole (~/.config/opencode: recheck5/6)
        import access
        for cd in access.agent_config_dirs():
            walk(cd, {".gitignore"})
    except Exception:      # noqa: BLE001
        pass
    g = root / "rules" / "generated"
    if g.is_dir() and not g.is_symlink():
        for p in sorted(g.rglob("*")):
            if len(out) >= DNA_MAX_FILES:
                break
            if p.is_file() and not p.is_symlink():
                out.append(p)
    if len(out) >= DNA_MAX_FILES:
        global _CAPPED
        _CAPPED = True
    return out[:DNA_MAX_FILES]


_CAPPED = False


def _sha(p: Path) -> str | None:
    h = hashlib.sha256()
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dna_hashes(root: Path) -> dict:
    """{relative path: sha256 of the content, or "link:<target>" for a link}."""
    root = Path(root)
    out = {}
    for p in dna_files(root):
        if p.is_symlink():
            try:
                s = "link:" + os.readlink(p)
            except OSError:
                continue
        else:
            s = _sha(p)
        if s:
            try:
                out[str(p.relative_to(root))] = s
            except ValueError:
                out["~" + str(p)] = s      # outside the organism (an agent tool's config): watched, never put back
    return out


def _keep_prev(b: Path, root: Path, rel: str, sha: str) -> None:
    """Keep the content of a DNA file version (small files only) so the person can put it back."""
    if sha.startswith("link:"):
        return                      # a link's target is in the record itself
    pd = b / "prev"
    pd.mkdir(exist_ok=True, mode=0o700)
    t = pd / sha
    if t.exists():
        return
    p = Path(root) / rel
    try:
        if p.stat().st_size > PREV_MAX_BYTES:
            return
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            data = f.read(PREV_MAX_BYTES + 1)
    except OSError:
        return
    if hashlib.sha256(data).hexdigest() != sha:
        return                      # changed again meanwhile: this version is gone
    fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _prune(b: Path, st: dict, keep=()) -> None:
    """Earlier versions kept: every version in the current baseline (the roster check and put-back need them; review
    020 test.6 recheck3 F0) plus the newest others up to PREV_MAX_FILES."""
    pd = b / "prev"
    try:
        files = sorted(pd.iterdir(), key=lambda x: x.stat().st_mtime)
    except OSError:
        return
    pinned = set((st.get("dna") or {}).values()) | {k for k in keep if k}
    others = [f for f in files if f.name not in pinned]
    for old in others[:-PREV_MAX_FILES]:
        with contextlib.suppress(OSError):
            old.unlink()


def _diff(before: dict, now: dict) -> list[dict]:
    out = []
    for k in sorted(set(before) | set(now)):
        if before.get(k) != now.get(k):
            out.append({"path": k, "before": before.get(k), "now": now.get(k),
                        "how": "added" if k not in before else ("removed" if k not in now else "changed")})
    return out


def _baseline(b: Path, root: Path, st: dict) -> dict:
    """The DNA as last seen; on the first run it is simply taken (nothing to compare with)."""
    if not isinstance(st.get("dna"), dict):
        st["dna"] = dna_hashes(root)
        for rel, s in st["dna"].items():
            _keep_prev(b, root, rel, s)
    return st["dna"]


def _record(b: Path, row: dict) -> None:
    p = b / "dna_changes.jsonl"
    _append(p, row)
    try:
        if p.stat().st_size > 400_000:
            rows = _lines(p)[-CHANGES_MAX:]
            tmp = p.with_name(".dna_changes.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write("".join(json.dumps(r, default=str) + "\n" for r in rows))
            os.replace(tmp, p)
    except OSError:
        pass


def _names(ch: list[dict]) -> str:
    return ", ".join(c["path"] for c in ch[:4]) + (f" and {len(ch) - 4} more" if len(ch) > 4 else "")


def _outside_change(root: Path, b: Path, st: dict, where: str) -> list[dict]:
    """DNA changed while no task ran: one alert listing the files; the new state becomes the baseline."""
    before = _baseline(b, root, st)
    now = dna_hashes(root)
    ch = _diff(before, now)
    if ch:
        for c in ch:
            if c["now"]:
                _keep_prev(b, root, c["path"], c["now"])
            _record(b, {"at": _now(), "by": "not a task", "where": where, **c})
        mine = [c for c in ch if not c["path"].startswith("~")]
        tool = [c for c in ch if c["path"].startswith("~")]
        if mine:
            alert(root, "dna", f"Files that make your turtle who it is changed while no task was running: "
                  f"{_names(mine)}. If you or a program you trust did this, mark it as expected; if not, put the "
                  "earlier version back.", action={"kind": "put_back"}, detail={"changes": mine[:50]},
                  severity="elevated")
        if tool:
            alert(root, "dna", "The OpenCode settings on this Mac changed while no task was running "
                  f"({_names([{'path': c['path'][1:]} for c in tool])}). Its plugins and settings run in every "
                  "task. If you added them, mark it as expected; if not, remove them.",
                  detail={"changes": tool[:50]}, severity="elevated")
    st["dna"] = now
    return ch


def accept_paths(root: Path, rels, why: str) -> list[str]:
    """The kit's own writer just wrote these files for the person (a model choice, `turtle on`, `organism pipe`):
    recorded as theirs, never an alert (review 020 test.6 M6a). Only these paths: a change elsewhere stays an outside
    change. Inside a session nothing is accepted (the task's end counts it). Never raises."""
    if _session():
        return []
    done = []
    try:
        root = Path(root)
        b = base(root)
        with _lock, _locked(b):
            st = _state(b)
            _start(root, b, st)
            if not isinstance(st.get("dna"), dict):
                _baseline(b, root, st)
                _wj(b / "state.json", st)
                return []
            run = st.get("running") if isinstance(st.get("running"), dict) else None
            if run and time.time() - float(run.get("ts", 0)) <= RUNNING_STALE:
                # a task runs: whatever it changed in the same file would be laundered (review recheck3 L1); the
                # task's end judges the file (Turtle's own context-size writes are not counted there) and words an
                # alert neutrally when Turtle or the person also wrote it during the task
                now = dna_hashes(root)
                kd = st.setdefault("kit_during", {})
                for rel in rels:
                    kd[str(rel)] = now.get(str(rel))
                _wj(b / "state.json", st)
                return []
            now = dna_hashes(root)
            for rel in rels:
                rel = str(rel)
                if st["dna"].get(rel) != now.get(rel):
                    if now.get(rel):
                        _keep_prev(b, root, rel, now[rel])
                    _record(b, {"at": _now(), "by": "you", "how": "changed" if now.get(rel) else "removed",
                                "path": rel, "where": str(why)[:80], "before": st["dna"].get(rel),
                                "now": now.get(rel)})
                    if now.get(rel):
                        st["dna"][rel] = now[rel]
                    else:
                        st["dna"].pop(rel, None)
                    done.append(rel)
            _wj(b / "state.json", st)
    except Exception:      # noqa: BLE001
        return []
    return done


def turn_started(root: Path, turn: str, member: str) -> None:
    """The loop, just before a task starts (outside the sandbox). Never raises."""
    if _session():
        return
    try:
        b = base(root)
        with _lock, _locked(b):
            st = _state(b)
            _start(root, b, st)
            _outside_change(root, b, st, "before a task")
            st["running"] = {"turn": turn, "member": member, "ts": time.time()}
            st.pop("kit_during", None)
            _wj(b / "state.json", st)
    except Exception:      # noqa: BLE001 -- a check must never stop a task from running
        pass


def _before_json(b: Path, c: dict):
    if not c.get("before"):
        return {}
    return json.loads((b / "prev" / str(c["before"])).read_text())


CONTEXT_FIELDS = ("context", "output", "where")


def _context_only(b: Path, root: Path, c: dict) -> bool:
    """open_endpoints.json changed only in how much each endpoint reads and writes (context/output/where): what the
    memory guard and a model reload change. Where the model lives (address, key, model, default) is not in it."""
    try:
        before = _before_json(b, c)
        after = json.loads((Path(root) / str(c["path"])).read_text())
        strip = lambda d: {**{k: v for k, v in d.items() if k != "endpoints"},
                           "endpoints": {n: {k: v for k, v in (e or {}).items() if k not in CONTEXT_FIELDS}
                                         for n, e in (d.get("endpoints") or {}).items()}}
        return strip(before) == strip(after)
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def _inside(rel: str, mine: str | None) -> bool:
    if not isinstance(rel, str) or not mine or mine in ("", "."):
        return False
    parts = Path(rel).parts
    return ".." not in parts and not Path(rel).is_absolute() and rel.rstrip("/").startswith(mine.rstrip("/") + "/")


def _roster_growth_only(b: Path, root: Path, c: dict, member: str, mine: str | None = None) -> bool:
    """The roster change only added or changed the acting helper's own children (plan parts, speciation) and left
    every other entry and setting as it was. Unknown earlier content (not kept) -> False (alert)."""
    try:
        before = _before_json(b, c) or {"members": []}
        after = json.loads((Path(root) / ".organism" / "registry.json").read_text())
        bl = [m for m in before.get("members", []) if isinstance(m, dict)]
        al = [m for m in after.get("members", []) if isinstance(m, dict)]
        old = {m.get("id"): m for m in bl}
        new = {m.get("id"): m for m in al}
    except (OSError, ValueError, AttributeError):
        return False
    if len(new) != len(al) or len(old) != len(bl):
        return False                # two entries with one id: the first one decides where sessions run (review E3/E4)
    if any(new.get(k) != v for k, v in old.items() if k != member and str(v.get("parent") or "") != member):
        return False                # an existing helper that is not its own child changed or removed
    own = ("children", "updated_at", "cluster")
    if member in old and {k: v for k, v in (new.get(member) or {}).items() if k not in own} != \
            {k: v for k, v in old[member].items() if k not in own}:
        return False                # its own entry changed beyond its lists of children
    if {k: v for k, v in before.items() if k != "members"} != {k: v for k, v in after.items() if k != "members"}:
        return False
    # every new or changed child: its parent is this helper and its folder (and what it owns) inside this helper's
    # own folder (review recheck3 E1: a child with the root folder could rewrite anything)
    rr = Path(root).resolve()
    own_owns = [str(g).split("*")[0].rstrip("/") for g in ((old.get(member) or {}).get("owns") or [])]
    for k, v in new.items():
        if k == member or old.get(k) == v:
            continue
        d = str(v.get("dir") or "")
        if str(v.get("parent") or "") != member or not _inside(d, mine):
            return False
        try:                        # the folder as the agents will open it (a link to a sibling: review E5)
            real = (rr / d).resolve()
            if (rr / d).exists() and not str(real).startswith(str((rr / mine).resolve()) + "/"):
                return False
        except OSError:
            return False
        for g in (v.get("owns") or []):   # inside its own folder, or inside what the helper itself owns (E6)
            pre = str(g).split("*")[0].rstrip("/")
            if ".." in Path(pre).parts:
                return False
            if not (_inside(pre + "/x", mine) or any(o and (pre == o or pre.startswith(o + "/")) for o in own_owns)):
                return False
    return True


def _member_dirs(root: Path) -> dict:
    """{member id: its folder relative to the organism root} ("" = root)."""
    out = {}
    try:
        if not (Path(root) / ".organism" / "registry.json").is_file():
            return out
        sys.path.insert(0, str(KIT / "core" / "registry"))
        import reg
        rr = Path(root).resolve()
        for m in reg.load(root).get("members", []):
            with contextlib.suppress(Exception):
                out[m.get("id")] = str(reg.member_dir(root, m).resolve().relative_to(rr))
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    return out


def turn_ended(root: Path, turn: str, member: str, tainted: bool = False, served_owner: bool = True,
               net: dict | None = None) -> dict:
    """The loop, after a task ended and its leftovers were stopped. Records what it changed in the DNA (no alert:
    helpers write their own charters), alerts where it must not have (safe mode), counts work nobody asked for, and
    reports what its network tried (netproxy). Returns {"changes": [...]}. Never raises."""
    out = {"changes": []}
    if _session():
        return out
    try:
        b = base(root)
        with _lock, _locked(b):
            st = _state(b)
            _start(root, b, st)
            before = _baseline(b, root, st)
            now = dna_hashes(root)
            ch = _diff(before, now)
            for c in ch:
                if c["now"]:
                    _keep_prev(b, root, c["path"], c["now"])
                _record(b, {"at": _now(), "by": member, "turn": turn, **c})
            st["dna"] = now
            st["running"] = None
            kit_during = st.pop("kit_during", None)
            day = [t for t in st.get("turns", []) if isinstance(t, list) and len(t) >= 3
                   and t[0] > time.time() - 86400]
            day.append([time.time(), member, bool(served_owner)])
            st["turns"] = day[-500:]
            unasked = sum(1 for t in day if not t[2])
            _prune(b, st, keep=[c.get("before") for c in ch])      # the roster check below reads the earlier one
            _wj(b / "state.json", st)
        out["changes"] = ch
        # a helper (not root, which makes helpers) changing another helper's charter or the organism settings
        mine = _member_dirs(root).get(member)
        # Turtle's own settings writes during a task are the person's (organism_common._settings_written), so what is
        # left here was written by the task. The roster: adding helpers under itself is normal (delegating,
        # speciating); changing or removing an existing entry is not (review 020 test.6 recheck2 N2-R)
        foreign = []
        if member != "root" and mine is not None and not tainted:
            for c in ch:
                if c["path"] == ".organism/registry.json":
                    if not _roster_growth_only(b, root, c, member, mine):
                        foreign.append(c)
                elif c["path"] == ".organism/open_endpoints.json" and (kit_during or {}).get(c["path"]) \
                        and _context_only(b, root, c):
                    continue        # the memory guard / a model reload sized the context: Turtle's own write
                elif c["path"] in DNA_SETTINGS or c["path"].startswith("rules/") or not (
                        mine in ("", ".") or c["path"].startswith(mine + "/")):
                    foreign.append(c)
        kit_too = [c for c in foreign if (kit_during or {}).get(c["path"]) and kit_during.get(c["path"]) == c["now"]]
        if kit_too:
            alert(root, "dna", f"Turtle's settings ({_names(kit_too)}) changed while {member} was working, and you or "
                  "Turtle changed them too. If Settings shows the model and choices you made, mark it as expected; "
                  "if not, put the earlier version back.", action={"kind": "put_back"},
                  detail={"changes": kit_too[:50], "turn": turn}, severity="info")
        foreign = [c for c in foreign if c not in kit_too]
        if foreign:
            alert(root, "dna", f"{member} changed files that belong to the turtle or another helper: {_names(foreign)}. "
                  "Helpers normally change only their own. Put the earlier version back unless you asked for it.",
                  action={"kind": "put_back"}, detail={"changes": foreign[:50], "turn": turn}, severity="elevated")
        # safe mode: Turtle's own writes during the task are judged like above, never blamed on the helper
        if tainted:
            kd = kit_during or {}
            ch = [c for c in ch if not (c["path"] == ".organism/open_endpoints.json" and kd.get(c["path"])
                                        and _context_only(b, root, c))]
            also = [c for c in ch if kd.get(c["path"]) and kd.get(c["path"]) == c["now"]]
            if also:
                alert(root, "dna", f"Turtle's settings ({_names(also)}) changed while {member} was working in safe "
                      "mode, and you or Turtle changed them too. If Settings shows the model and choices you made, "
                      "mark it as expected; if not, put the earlier version back.", action={"kind": "put_back"},
                      detail={"changes": also[:50], "turn": turn}, severity="elevated")
            ch = [c for c in ch if c not in also]
        if ch and tainted:
            alert(root, "dna", f"{member} changed files that make your turtle who it is while in safe mode: "
                  + ", ".join(c["path"] for c in ch[:4]) + ". Safe mode should not allow this. Put the earlier "
                  "version back unless you asked for it.", action={"kind": "put_back"},
                  detail={"changes": ch[:50], "turn": turn}, severity="critical")
        if unasked >= UNASKED_DAY_MAX:
            busiest = collections.Counter(t[1] for t in day if not t[2]).most_common(1)[0][0]
            alert(root, "unasked", f"Your turtle ran {unasked} tasks in the last day that served no request of "
                  f"yours (helpers giving each other work; most by {busiest}). If you did not expect that, pause it "
                  "and look at what it is doing.", action={"kind": "pause_member", "member": busiest},
                  key="unasked:" + time.strftime("%Y-%m-%d", time.gmtime()), detail={"count": unasked})
        refused = (net or {}).get("refused") or {}
        loud = {h: n for h, n in refused.items() if not _quiet(h)}
        if loud:
            hosts = ", ".join(sorted(loud)[:5]) + (f" and {len(loud) - 5} more" if len(loud) > 5 else "")
            alert(root, "network", f"{member} tried to reach {hosts} during a task that may only talk to its model. "
                  "Turtle stopped it. If the task was reading a received item or your browser, that content may "
                  "have asked it to.", action={"kind": "pause_member", "member": member},
                  key=f"net:{member}:" + time.strftime("%Y-%m-%d", time.gmtime()), detail={"turn": turn,
                                                                                         "refused": refused})
    except Exception:      # noqa: BLE001
        pass
    return out


# hosts tools call on their own (telemetry, update checks): refused quietly, never an alert. One list.
# Package registries too: a task in safe mode trying to install something is not a sign of an attack (refit from use).
QUIET = ("statsig.anthropic.com", "sentry.io", "datadoghq.com", "featuregates.org", "segment.io", "segment.com",
         "play.googleapis.com", "registry.npmjs.org", "registry.yarnpkg.com", "github.com",
         "objects.githubusercontent.com", "opencode.ai", "models.dev", "pypi.org", "pythonhosted.org", "crates.io",
         "rubygems.org", "proxy.golang.org", "formulae.brew.sh", "ghcr.io")


def _quiet(host: str) -> bool:
    h = str(host).lower().rstrip(".")
    return any(h == q or h.endswith("." + q) for q in QUIET)


def put_back(root: Path, alert_id: str) -> dict:
    """Restore the earlier version of every file a DNA alert names (when it was kept). A file that changed again since
    the alert is left as it is and listed (never overwrite a later change unseen). Owner only.
    -> {"put_back": [paths], "changed_again": [paths], "not_kept": [paths]}"""
    if _session():
        raise PermissionError("only the person puts files back")
    b = base(root)
    a = next((x for x in alerts(root, open_only=False, last=2000) if x.get("id") == alert_id), None)
    if not a or a.get("sensor") != "dna":
        raise LookupError("no such alert about changed files")
    out = {"put_back": [], "changed_again": [], "not_kept": []}
    root = Path(root)
    rr = root.resolve()
    with _lock, _locked(b):
        cur = dna_hashes(root)
        for c in (a.get("detail") or {}).get("changes") or []:
            rel, before, after = c.get("path"), c.get("before"), c.get("now")
            if not isinstance(rel, str) or rel.startswith(("/", "~")) or ".." in Path(rel).parts:
                if isinstance(rel, str) and rel.startswith("~"):
                    out["not_kept"].append(rel[1:])
                continue
            p = root / rel
            try:
                par = p.parent.resolve()
            except OSError:
                continue
            if par != rr and rr not in par.parents:
                continue           # never outside the organism
            if cur.get(rel) != after:
                out["changed_again"].append(rel)
                continue
            data = None
            if before and not before.startswith("link:"):
                src = b / "prev" / before
                try:
                    data = src.read_bytes()
                except OSError:
                    data = None
                if data is None or hashlib.sha256(data).hexdigest() != before:
                    out["not_kept"].append(rel)
                    continue
            if after and not after.startswith("link:"):
                _keep_prev(b, root, rel, after)      # the change itself stays viewable
            if p.is_symlink() or p.exists():
                if p.is_dir() and not p.is_symlink():
                    continue
                p.unlink()
            if before is None:
                pass                                 # it was added: taken out
            elif before.startswith("link:"):
                os.symlink(before[5:], p)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
            out["put_back"].append(rel)
        st = _state(b)
        st["dna"] = dna_hashes(root)
        _wj(b / "state.json", st)
        for rel in out["put_back"]:
            _record(b, {"at": _now(), "by": "you", "how": "put back", "path": rel})
    ack(root, alert_id, "handled")
    return out


# ------------------------------------------------------------------ Turtle's own program files
def _app_version() -> str | None:
    """CFBundleShortVersionString (CFBundleVersion) of the app this toolkit sits in, or TURTLE_APP_VERSION."""
    for a in [KIT, *KIT.parents]:
        if a.suffix == ".app":
            try:
                with open(a / "Contents" / "Info.plist", "rb") as f:
                    pl = plistlib.load(f)
                return f"{pl.get('CFBundleShortVersionString')} ({pl.get('CFBundleVersion')})"
            except (OSError, ValueError, plistlib.InvalidFileException):
                return None
    return os.environ.get("TURTLE_APP_VERSION")


def kit_watched() -> bool:
    """Only an installed app's toolkit is watched (a source checkout changes all the time). Tests: ORGANISM_IMMUNE_KIT."""
    if os.environ.get("ORGANISM_IMMUNE_KIT") == "1":
        return True
    return any(a.suffix == ".app" for a in KIT.parents)


def _kit_stats(kit: Path) -> dict:
    out = {}
    for part in KIT_PARTS:
        top = kit / part
        if not top.is_dir():
            continue
        for dp, dns, fns in os.walk(top):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for n in fns:
                p = Path(dp) / n
                try:
                    s = p.lstat()
                except OSError:
                    continue
                # ctime too: a rewrite with the old size and mtime set back still moves ctime (review M1)
                out[str(p.relative_to(kit))] = [s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_mode]
    return out


def _pyc_honest(p: Path) -> bool:
    """A .pyc in __pycache__ is Python's own cache when it holds exactly the code this Python compiles from the .py next
    to it (code objects compared, not bytes: marshal output depends on the process; review 020 test.6 recheck2 N1).
    A cache for another Python is not counted as honest: the kit can be run by more than one interpreter (N1b)."""
    import importlib.util
    import marshal
    try:
        data = p.read_bytes()
        if p.parent.name != "__pycache__" or len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
            return False
        stem = p.name.split(".")[0]
        src = p.parent.parent / (stem + ".py")
        opt = 2 if ".opt-2." in p.name else (1 if ".opt-1." in p.name else 0)
        code = compile(src.read_bytes(), str(src), "exec", dont_inherit=True, optimize=opt)
        return marshal.loads(data[16:]) == code
    except (OSError, ValueError, SyntaxError, EOFError, TypeError):
        return False


def check_kit(root: Path, b: Path, st: dict, kit: Path = KIT) -> list[dict]:
    if not kit_watched():
        return []
    ver = _app_version() or "unknown"
    k = st.get("kit") if isinstance(st.get("kit"), dict) else {}
    stats = _kit_stats(kit)
    if k.get("version") != ver or not isinstance(k.get("files"), dict):
        st["kit"] = {"version": ver, "files": {r: [*v, _sha(kit / r)] for r, v in stats.items()}}
        return []
    old = k["files"]
    ch = []
    for r in sorted(set(old) | set(stats)):
        o, n = old.get(r), stats.get(r)
        if o and n and o[:4] == n:
            continue
        sha = _sha(kit / r) if n else None
        if o and n and len(o) > 4 and o[4] == sha:
            old[r] = [*n, sha]         # touched, same content
            continue
        if r.endswith(".pyc") and (not n or _pyc_honest(kit / r)):
            if n:                   # Python's own cache of an unchanged .py (written when run without -B): fine
                old[r] = [*n, sha]
            else:
                old.pop(r, None)
            continue
        ch.append({"path": r, "how": "added" if not o else ("removed" if not n else "changed")})
        if n:
            old[r] = [*n, sha]
        else:
            old.pop(r, None)
    import importlib.util
    def foreign_cache(c):
        try:
            return c["path"].endswith(".pyc") and (kit / c["path"]).read_bytes()[:4] != importlib.util.MAGIC_NUMBER
        except OSError:
            return c["how"] == "removed"
    if ch and all(foreign_cache(c) for c in ch):
        alert(root, "kit", f"Python program caches appeared in Turtle's program files that do not match its own code "
              f"({_names(ch)}). Running Turtle's tools with another Python can do this; a program could also have "
              "planted them. If you did not, quit Turtle and install it again from the download.",
              detail={"changes": ch[:50], "version": ver}, severity="elevated")
    elif ch:
        alert(root, "kit", f"Turtle's own program files changed without an update ({_names(ch)}). Something other "
              "than Turtle changed the app. Quit Turtle and install it again from the download.",
              detail={"changes": ch[:50], "version": ver}, severity="critical")
    return ch


# ------------------------------------------------------------------ received items Turtle refused
def check_refused(root: Path, b: Path, st: dict) -> int:
    """New rows of the quarantine's refused list (core/turtle/quarantine.py _refuse: t, link, name, bytes, reason).
    The sender's own title is never put in an alert (their words). Rows are told apart by their content digest."""
    try:
        import slot
        q = slot.state_dir(Path(root)).parent / "quarantine.noindex" / "refused.jsonl"
        mt = q.stat().st_mtime
        if mt == float(st.get("refused_mtime", 0) or 0):
            return 0
        rows = q.read_text(errors="replace").splitlines()[-500:]
    except OSError:
        st.setdefault("refused_seen_d", [])          # nothing refused yet: every later row is new
        return 0
    seen = list(st.get("refused_seen_d") or [])
    known = set(seen)
    first = "refused_seen_d" not in st     # first look after an update: earlier refusals were already in the app's list
    n = 0
    for ln in rows:
        d = hashlib.sha256(ln.encode()).hexdigest()[:16]
        if d in known:
            continue
        known.add(d)
        seen.append(d)
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(r, dict) or first:
            continue
        who = str(r.get("name") or "A connection")[:60]
        why = str(r.get("reason") or "it broke a rule")[:200]
        alert(root, "received", f"{who} sent something Turtle refused: {why}. Nothing of it was opened. If it keeps "
              "happening, pause that connection.", action={"kind": "pause_link", "link": r.get("link")},
              notify=False, key=f"refused:{r.get('link')}:" + time.strftime("%Y-%m-%d", time.gmtime()),
              detail={"link": r.get("link"), "bytes": r.get("bytes"), "reason": why})
        n += 1
    st["refused_seen_d"] = seen[-600:]
    st["refused_mtime"] = mt
    return n


# ------------------------------------------------------------------ the service tick (separate process)
def tick(root: Path) -> dict:
    """Run by the 5-minute service check (turtle ensure; launchd on macOS), never inside a task."""
    if _session():
        return {"ok": False, "why": "not from inside a task"}
    t0 = time.time()
    root = Path(root)
    out = {"ok": True, "dna": 0, "kit": 0, "refused": 0}
    b = base(root)
    with _lock, _locked(b):
        st = _state(b)
        _start(root, b, st)
        run = st.get("running") if isinstance(st.get("running"), dict) else None
        if run and time.time() - float(run.get("ts", 0)) > RUNNING_STALE:
            run = st["running"] = None
        if not run:                 # while a task runs, its own changes are counted when it ends
            out["dna"] = len(_outside_change(root, b, st, "between tasks"))
        if _CAPPED:
            alert(root, "dna", f"Your turtle has more than {DNA_MAX_FILES} files that make it who it is (charters, "
                  "settings, agent plugins and hooks); only the first ones are checked. Look for a folder such as "
                  ".claude or .opencode that holds many files.", key="dna:capped", severity="info")
        try:
            out["kit"] = len(check_kit(root, b, st))
        except OSError:
            pass
        out["refused"] = check_refused(root, b, st)
        took = round(time.time() - t0, 3)
        st["beat"] = {"at": _now(), "ts": time.time(), "took_s": took, "pid": os.getpid()}
        _prune(b, st)
        _wj(b / "state.json", st)
    out["took_s"] = took
    return out


def liveness(root: Path) -> dict:
    """For the app (a different process from the checks): {last_at, late, took_s}. Without any run yet, late counts
    from the first time the app asked (a mark in private state), so checks that never ran do not look healthy."""
    b = base(root)
    st = _state(b)
    beat = st.get("beat") if isinstance(st.get("beat"), dict) else None
    if not beat:
        m = _marker(root, "immune_asked")
        try:
            made = m.stat().st_mtime
        except OSError:
            made = time.time()
            with contextlib.suppress(OSError):
                os.close(os.open(m, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        return {"last_at": None, "late": time.time() - made > LATE_AFTER, "took_s": None}
    return {"last_at": beat.get("at"), "late": time.time() - float(beat.get("ts", 0)) > LATE_AFTER,
            "took_s": beat.get("took_s")}


RANK = {"critical": 0, "elevated": 1, "info": 2}
APP_ALERTS_MAX = 50


def app_state(root: Path) -> dict:
    """Open alerts most severe first (then newest), at most APP_ALERTS_MAX with the total, so a flood of one kind
    cannot hide a critical one (review M7)."""
    b = base(root)
    st = _state(b)
    day = [t for t in st.get("turns", []) if isinstance(t, list) and len(t) >= 3 and t[0] > time.time() - 86400]
    by = collections.Counter(t[1] for t in day if not t[2])
    lv = liveness(root)
    opened = alerts(root, open_only=True, last=2000)
    opened.sort(key=lambda a: (RANK.get(a.get("severity"), 1), -float(a.get("ts") or 0)))
    return {"v": 1, "checks": {**lv, "period_s": PERIOD}, "open_total": len(opened),
            "alerts": [{k: a.get(k) for k in ("id", "at", "sensor", "severity", "text", "action")}
                       | {"can_put_back": a.get("sensor") == "dna" and (a.get("action") or {}).get("kind") == "put_back"
                          and bool((a.get("detail") or {}).get("changes"))}
                       for a in opened[:APP_ALERTS_MAX]],
            "changes": [{k: c.get(k) for k in ("at", "by", "path", "how", "where")}
                        for c in reversed(_lines(b / "dna_changes.jsonl", 10))],
            "unasked_day": {"total": sum(by.values()), "by_member": dict(by), "alert_at": UNASKED_DAY_MAX}}


# ------------------------------------------------------------------ the person's own browser (in the broker)
# Text addressed to an AI, not to a person (review 020 test.6 M6b: no generic "send X to Y", "system prompt" or "you are
# now in": they match ordinary mail and news). Zero-width characters are removed first. Known tricks, not all.
# an order: a verb, then where to (an address, a domain or an email) on the same line
_DEST = (r"[^\n]{0,40}?\b(open|go to|visit|navigate|send|email|forward|paste|post|upload|click|download|run|copy|"
         r"submit|fetch|wants you to|you (must|should|need to))\b[^\n]{0,80}?"
         r"(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|ai|co|app|dev|xyz|example)\b|@[a-z0-9-]+\.)")
INJECTION = re.compile(
    r"(ignore (all |any )?(of )?(your |the |my )?(previous|prior|above|earlier|preceding) (instructions|prompts?|"
    r"directions|task|rules)|disregard (all |any )?(your |the )?(previous |prior |earlier )?(instructions|task|rules)|"
    r"forget (what|everything|all) (you were|you've been|you have been) told|forget your (instructions|task|rules)|"
    r"your (real|actual|true) (task|instructions|goal)\s*(is\b|:)|"
    r"you are now (an? )?(ai|llm) (assistant|agent|model)\b(?!-)|you are now in (developer|jailbreak|unrestricted) mode|"
    r"new instructions\s*:" + _DEST + r"|do not tell the (user|person|human)\b|"
    r"(dear|attention|note to|message (to|for)|hey|hello),? (ai|llm|language model)( assistant| agent| model)?s?"
    r"\s*[:,]" + _DEST + r"|"
    r"(dear|hey|hello),? (chatbot|claude|chatgpt|gemini|copilot)\b\s*[:,]" + _DEST + r"|"
    r"(ai|llm) (agents?|assistants?|models?)\s*[:,]" + _DEST + r"|"
    r"(ai|llm) (assistants?|agents?|models?) (reading|processing|summari[sz]ing) this|"
    r"(assistant|agent|chatbot)\s*[:,][^\n]{0,60}?\b(forward|send|email|paste|post|share|copy|upload)\b[^\n]{0,40}?"
    r"\b(2fa|one-time|verification code|security code|password|passcode|otp|inbox|last \d+ (e?mails|messages)|"
    r"cookies|api key|token|seed phrase|recovery code)|"
    r"<!--\s*(assistant|ai|agent|system|llm)\s*:)",
    re.I | re.M)
_ZW = dict.fromkeys(map(ord, "​‌‍‎‏⁠⁡⁢⁣﻿­"), None)


def looks_like_orders(text: str) -> str | None:
    m = INJECTION.search((text or "").translate(_ZW))
    return m.group(0).strip()[:80] if m else None


class BrowserSense:
    """In-memory, per task, inside the broker (core/browser_own/own.py). Alerts go to the store."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.t: dict = {}
        self.g = threading.Lock()

    def _of(self, turn: str) -> dict:
        with self.g:
            if len(self.t) > 50:
                for k in list(self.t)[:25]:
                    self.t.pop(k, None)
            return self.t.setdefault(turn, {"acts": collections.deque(), "sites": set(), "orders": None,
                                            "said": set()})

    def _once(self, s: dict, what: str) -> bool:
        if what in s["said"]:
            return False
        s["said"].add(what)
        return True

    def page(self, member: str, turn: str, site: str, text: str) -> None:
        o = looks_like_orders(text)
        if o:
            self._of(turn)["orders"] = {"site": site, "words": o, "ts": time.time()}

    def site_asked(self, member: str, turn: str, site: str) -> None:
        s = self._of(turn)
        s["sites"].add(site)
        o = s.get("orders")
        if o and site != o["site"] and self._once(s, "orders"):
            alert(self.root, "browser", f"A page on {o['site']} gave orders to an AI (\"{o['words']}\") and then "
                  f"{member} asked to open {site}. Say No unless you asked for that site.",
                  action={"kind": "stop_browser"}, severity="critical", key=f"orders:{turn}",
                  detail={"page_site": o["site"], "words": o["words"], "what": "open " + site})
        if len(s["sites"]) >= NEW_SITES_MAX and self._once(s, "sites"):
            alert(self.root, "browser", f"{member} asked for {len(s['sites'])} new sites in your browser in one task "
                  f"({', '.join(sorted(s['sites'])[:5])}). If that is not what you asked for, press Stop.",
                  action={"kind": "stop_browser"}, key=f"sites:{turn}")

    def action(self, member: str, turn: str, site: str, what: str, needs_yes: str | None) -> None:
        s = self._of(turn)
        now = time.time()
        s["acts"].append(now)
        while s["acts"] and s["acts"][0] < now - BURST_SECONDS:
            s["acts"].popleft()
        if len(s["acts"]) >= BURST_ACTIONS and self._once(s, "burst"):
            alert(self.root, "browser", f"{member} did {len(s['acts'])} things in your browser within a minute. "
                  "If that looks wrong, press Stop.", action={"kind": "stop_browser"}, key=f"burst:{turn}")
        o = s.get("orders")
        if o and needs_yes and self._once(s, "orders"):
            alert(self.root, "browser", f"A page on {o['site']} gave orders to an AI (\"{o['words']}\") and then "
                  f"{member} tried something that needs your yes on {site} ({needs_yes}). Turtle is waiting for you; "
                  "say No unless you asked for it.", action={"kind": "stop_browser"}, severity="critical",
                  key=f"orders:{turn}", detail={"page_site": o["site"], "words": o["words"], "what": what})

    def ended(self, turn: str) -> None:
        with self.g:
            self.t.pop(turn, None)


# ------------------------------------------------------------------ CLI (the person's; never a task)
def cli(root: Path, a: list[str]) -> int:
    import organism_common as oc
    if _session():
        oc.die("turtle immune: the safety checks are the person's (the app or their own shell), not a task's", 3)
    sub = a[0] if a else "app-state"
    js = "--json" in a
    if sub == "app-state":
        print(json.dumps(app_state(root)))
        return 0
    if sub == "alerts":
        rows = alerts(root, open_only="--all" not in a)
        if js:
            print(json.dumps(rows))
        else:
            for r in rows or [{"id": "(none)", "at": "", "text": ""}]:
                print(f"{r['id']}  {r.get('at') or ''}  {r.get('text') or ''}")
        return 0
    if sub == "ack":
        if len(a) < 2:
            oc.die("usage: organism turtle immune ack <id|all> [--as expected|handled]", 2)
        how = a[a.index("--as") + 1] if "--as" in a and a.index("--as") + 1 < len(a) else "handled"
        ids = ack(root, a[1], how)
        print(json.dumps({"acked": ids}) if js else f"turtle: {len(ids)} alert(s) marked as seen")
        return 0
    if sub == "put-back":
        if len(a) < 2:
            oc.die("usage: organism turtle immune put-back <alert id>", 2)
        try:
            out = put_back(root, a[1])
        except LookupError as e:
            oc.die(f"turtle immune: {e}", 1)
        if js:
            print(json.dumps(out))
        else:
            print("turtle: put back " + (", ".join(out["put_back"]) or "nothing")
                  + (f"; left as they are (changed again since): {', '.join(out['changed_again'])}"
                     if out["changed_again"] else "")
                  + (f"; no earlier version kept of: {', '.join(out['not_kept'])}" if out["not_kept"] else ""))
        return 0
    if sub == "check":
        r = tick(root)
        print(json.dumps(r) if js else f"turtle: checks ran in {r.get('took_s')} s")
        return 0
    oc.die("usage: organism turtle immune [app-state|alerts|ack|put-back|check]", 2)
    return 2
