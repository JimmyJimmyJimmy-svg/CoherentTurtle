"""Loops: tasks the owner asked the turtle to repeat ("every 30 minutes check BTC price movements").

loops.json in the turtle's private state (owner-only). A due loop becomes an ordinary owner request in the turtle's
one-at-a-time queue, so a loop never runs next to another task. Rules:
  - a loop whose previous run is still queued or running is not queued again (that run is 'skipped_busy');
  - runs missed while the Mac slept or the turtle was off are not replayed: at most one catch-up run, then the
    schedule continues from now;
  - schedules: every N minutes (N >= 5), daily at HH:MM, weekdays at HH:MM (local time).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import secrets
import time
from pathlib import Path

MIN_EVERY = 5
MAX_LOOPS = 50
NAME_MAX = 60
TASK_MAX = 4000


def path(state_dir: Path) -> Path:
    return state_dir / "loops.json"


@contextlib.contextmanager
def locked(state_dir: Path):
    """One writer at a time (the app's commands and the turtle's loop both change loops.json)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(state_dir / ".loops.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def valid(lp) -> bool:
    """A record this module can schedule and show; anything else is set aside, never run."""
    if not isinstance(lp, dict) or not isinstance(lp.get("id"), str) or not isinstance(lp.get("task"), str):
        return False
    n = lp.get("every_min")
    if n is not None:
        return isinstance(n, int) and not isinstance(n, bool) and MIN_EVERY <= n <= 7 * 24 * 60
    d = lp.get("daily")
    return isinstance(d, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", d) is not None \
        and lp.get("days") in ("all", "weekdays")


def load(state_dir: Path) -> list[dict]:
    p = path(state_dir)
    try:
        d = json.loads(p.read_text())
        return [x for x in d.get("loops", []) if valid(x)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError):
        try:          # unreadable: keep a copy before the next save replaces it (the owner's loops are not lost)
            if not any(p.parent.glob("loops.unreadable-*.json")):
                p.replace(p.with_name(f"loops.unreadable-{int(time.time())}.json"))
        except OSError:
            pass
        return []


def save(state_dir: Path, loops: list[dict]) -> None:
    p = path(state_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"v": 1, "loops": loops}, indent=1) + "\n")
    os.replace(tmp, p)


# ------------------------------------------------------------------ schedules
def parse_every(s: str) -> dict:
    """'30m' | '90 minutes' | '1h' | 'hourly' | '2h' | 'daily@08:00' | 'weekdays@8:30' -> schedule dict.
    Raises ValueError with a plain sentence."""
    t = (s or "").strip().lower().replace(" ", "")
    if t in ("hourly", "everyhour"):
        return {"every_min": 60}
    m = re.fullmatch(r"(?:every)?(\d{1,5})(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)", t)
    if m:
        n = int(m[1]) * (60 if m[2].startswith("h") else 1)
        if n < MIN_EVERY:
            raise ValueError(f"a loop runs at most every {MIN_EVERY} minutes")
        if n > 7 * 24 * 60:
            raise ValueError("a loop runs at least once a week; use 'daily@HH:MM' or a shorter interval")
        return {"every_min": n}
    m = re.fullmatch(r"(daily|weekdays|everyday)@(\d{1,2}):(\d{2})", t)
    if m:
        h, mi = int(m[2]), int(m[3])
        if h > 23 or mi > 59:
            raise ValueError("the time must be HH:MM between 00:00 and 23:59")
        return {"daily": f"{h:02d}:{mi:02d}", "days": "weekdays" if m[1] == "weekdays" else "all"}
    raise ValueError("schedule: say 30m, 2h, hourly, daily@08:00 or weekdays@08:00")


def describe(lp: dict) -> str:
    n = lp.get("every_min")
    if n:
        if n % 1440 == 0:
            return "Every day" if n == 1440 else f"Every {n // 1440} days"
        if n % 60 == 0:
            return "Every hour" if n == 60 else f"Every {n // 60} hours"
        return f"Every {n} minutes"
    if lp.get("daily"):
        return ("Weekdays at " if lp.get("days") == "weekdays" else "Every day at ") + lp["daily"]
    return "Not scheduled"


def _ts(s) -> float | None:
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_after(lp: dict, t: float) -> float:
    """The first scheduled time strictly after t (seconds, UTC epoch); daily times are local time."""
    n = lp.get("every_min")
    if n:
        return t + n * 60
    h, mi = (int(x) for x in (lp.get("daily") or "09:00").split(":"))
    d = dt.datetime.fromtimestamp(t).replace(hour=h, minute=mi, second=0, microsecond=0)
    for _ in range(9):
        if d.timestamp() > t and (lp.get("days") != "weekdays" or d.weekday() < 5):
            return d.timestamp()
        d = (d + dt.timedelta(days=1)).replace(hour=h, minute=mi)
    return t + 86400


# ------------------------------------------------------------------ edits (owner-only: the caller checks)
def _clean_name(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").strip())
    if not n or len(n) > NAME_MAX or any(ord(c) < 32 for c in n):
        raise ValueError(f"a loop name is 1-{NAME_MAX} characters")
    return n


def _clean_task(task: str) -> str:
    t = (task or "").strip()
    if not t or len(t) > TASK_MAX:
        raise ValueError(f"a loop's task is 1-{TASK_MAX} characters")
    return t


def add(state_dir: Path, name: str, every: str, task: str, now: float | None = None) -> dict:
    with locked(state_dir):
        return _add(state_dir, name, every, task, now)


def _add(state_dir: Path, name: str, every: str, task: str, now: float | None = None) -> dict:
    now = now or time.time()
    loops = load(state_dir)
    if len(loops) >= MAX_LOOPS:
        raise ValueError(f"at most {MAX_LOOPS} loops; remove one first")
    ids = {x["id"] for x in loops}
    lid = next(i for i in ("l-" + secrets.token_hex(3) for _ in range(100)) if i not in ids)
    lp = {"id": lid, "name": _clean_name(name or task[:40]), "task": _clean_task(task),
          **parse_every(every), "on": True, "notify": True, "created_at": _iso(now), "last_run_at": None,
          "last_request": None}
    lp["next_run_at"] = _iso(next_after(lp, now))
    loops.append(lp)
    save(state_dir, loops)
    return lp


def find(loops: list[dict], lid: str) -> dict:
    for lp in loops:
        if lp["id"] == lid:
            return lp
    raise ValueError(f"no loop '{lid}' (organism turtle loops)")


def edit(state_dir: Path, lid: str, name: str | None = None, every: str | None = None, task: str | None = None,
         on: bool | None = None, notify: bool | None = None, now: float | None = None) -> dict:
    with locked(state_dir):
        return _edit(state_dir, lid, name, every, task, on, notify, now)


def _edit(state_dir: Path, lid: str, name, every, task, on, notify, now) -> dict:
    now = now or time.time()
    loops = load(state_dir)
    lp = find(loops, lid)
    if name is not None:
        lp["name"] = _clean_name(name)
    if task is not None:
        lp["task"] = _clean_task(task)
    if every is not None:
        for k in ("every_min", "daily", "days"):
            lp.pop(k, None)
        lp.update(parse_every(every))
    if notify is not None:
        lp["notify"] = bool(notify)
    if on is not None:
        lp["on"] = bool(on)
    if every is not None or on:
        lp["next_run_at"] = _iso(next_after(lp, now))
    save(state_dir, loops)
    return lp


def remove(state_dir: Path, lid: str) -> dict:
    with locked(state_dir):
        loops = load(state_dir)
        lp = find(loops, lid)
        save(state_dir, [x for x in loops if x["id"] != lid])
        return lp


# ------------------------------------------------------------------ running
def due(state_dir: Path, busy, enqueue, now: float | None = None, force: str | None = None) -> list[dict]:
    """Queue every loop that is due (or `force`, a loop id: Run Now). busy(loop) -> True when the loop's previous run
    is still queued or running; enqueue(loop) -> request file name. Returns the loops queued. One catch-up at most:
    the next run is scheduled from now, never from the missed times. A loop that fails is skipped, the others run."""
    now = now or time.time()
    with locked(state_dir):
        loops = load(state_dir)
        queued, changed, errors = [], False, []
        for lp in loops:
            if force and lp["id"] != force:
                continue
            try:
                nxt = _ts(lp.get("next_run_at"))
                if not force and (not lp.get("on") or (nxt is not None and nxt > now)):
                    continue
                if nxt is None and not force:          # a damaged time: schedule it, do not run it now
                    lp["next_run_at"] = _iso(next_after(lp, now))
                    changed = True
                    continue
                if busy(lp):
                    lp["last_skipped_at"] = _iso(now)
                else:
                    lp["last_request"] = enqueue(lp)
                    lp["last_run_at"] = _iso(now)
                    lp.pop("last_skipped_at", None)
                    queued.append(lp)
                if not force:          # Run Now leaves the schedule as it was
                    t = nxt
                    for _ in range(10000):         # every N minutes stays on its own times (no drift); missed ones
                        t = next_after(lp, t)      # are skipped, so after a sleep there is one run, not many
                        if t > now:
                            break
                    lp["next_run_at"] = _iso(t if t > now else next_after(lp, now))
                changed = True
            except Exception as e:      # noqa: BLE001 -- one bad loop never stops the others
                errors.append(f"{lp.get('id')}: {type(e).__name__}")
        if changed:
            save(state_dir, loops)
    if errors:
        raise LoopErrors("; ".join(errors))
    return queued


class LoopErrors(Exception):
    """Some loops could not be run (the others were)."""


def rows(state_dir: Path, now: float | None = None) -> list[dict]:
    """For the app and `organism turtle loops --json`."""
    now = now or time.time()
    out = []
    for lp in load(state_dir):
        nxt = _ts(lp.get("next_run_at"))
        out.append({**lp, "schedule": describe(lp),
                    "next_in_min": None if (nxt is None or not lp.get("on")) else max(0, round((nxt - now) / 60))})
    return out
