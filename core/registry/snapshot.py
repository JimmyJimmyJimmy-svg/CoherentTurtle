"""snapshot.py — the organism snapshot and member views, computed from the organism's own files (F-CT-12).

One source for `organism status --json`, `organism snapshot` and the gateway (`organism serve`). The gateway passes
wall rows from its disposable index; the CLI scans the files. Every path in the output is relative to the organism
(no absolute paths, no secrets). Stdlib only.

Member `signals` (the console's colour code; each has exactly one meaning):
  live           a session is running (blue)
  owner_waiting  walls from this member wait on the owner (gold)
  pressure       failed/escalated walls, an undelivered URGENT, open critical/elevated surprises, a stale session (red)
  dormant        DORMANT or RETIRED (grey)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE), str(KIT / "core" / "pillars")]
import organism_common as oc  # noqa: E402
import organism_secrets as secrets_  # noqa: E402
import reg  # noqa: E402
import sessions  # noqa: E402

OPEN_WALL = ("PENDING", "RETRY", "ACCEPTED", "IN_PROGRESS", "DEFERRED")
BAD_WALL = ("FAILED", "ESCALATED")
OPEN_SURPRISE = ("REPORTED", "ACKNOWLEDGED", "DEFERRED")
URGENT_UNDELIVERED_MIN = 15


def _iso(ts: float | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s) -> float | None:
    if not isinstance(s, str):
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H-%M-%SZ"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
    return None


def stale_minutes() -> float:
    try:
        return float(os.environ.get("ORGANISM_STALE_MIN", "30"))
    except ValueError:
        return 30.0


# ------------------------------------------------------------------ file scans (the CLI path; the gateway indexes)
def wall_row(root: Path, f: Path, w) -> dict:
    ch = f.parent.name
    src, _, dst = ch.partition("-to-")
    ok = isinstance(w, dict)
    pl = w.get("payload") if ok and isinstance(w.get("payload"), dict) else {}
    try:
        mt = f.stat().st_mtime
    except OSError:
        mt = None
    return {"path": str(f.relative_to(root)), "channel": ch, "source": (w.get("source") if ok else None) or src,
            "target": (w.get("target") if ok else None) or dst, "type": w.get("type") if ok else None,
            "status": (w.get("status") if ok else None) or "MALFORMED",
            "created_at": w.get("created_at") if ok else None, "updated_at": w.get("updated_at") if ok else None,
            "urgency": pl.get("urgency") if ok and w.get("type") == "OWNER_ADJUDICATION" else None,
            "summary": _wall_summary(w) if ok else None, "mtime": mt,
            "valid_adjudication": bool(ok and w.get("type") == "OWNER_ADJUDICATION" and not _adj().request_problems(w)),
            "input_type": pl.get("input_type") if ok and w.get("type") == "OWNER_ADJUDICATION" else None}


def _adj():
    import adjudication
    return adjudication


SUMMARY_KEYS = ("question", "message", "summary", "task", "first_task", "result", "text", "note", "answer", "decision",
                "description", "title", "direction", "reason")


def _wall_summary(w: dict) -> str | None:
    """One readable line for a wall: a text field of its payload (one level deep for nested answers), else its
    top-level message. Never keys, ids or JSON."""
    pl = w.get("payload") if isinstance(w.get("payload"), dict) else {}

    def cut(v: str) -> str:
        s = " ".join(v.split())
        return s[:240] + ("..." if len(s) > 240 else "")
    for k in SUMMARY_KEYS:
        if isinstance(pl.get(k), str) and pl[k].strip():
            return cut(pl[k])
    for v in pl.values():
        if isinstance(v, dict):
            for k in SUMMARY_KEYS:
                if isinstance(v.get(k), str) and v[k].strip():
                    return cut(("decided: " if k == "decision" else "") + v[k])
    for k in ("message", "summary", "result"):
        if isinstance(w.get(k), str) and w[k].strip():
            return cut(w[k])
    return None


def scan_walls(root: Path) -> list[dict]:
    import pil
    return [wall_row(root, f, w) for _, f, w in pil.iter_walls(root)]


def scan_surprises(root: Path) -> list[dict]:
    return scan_surprises_files(root, sorted((root / "surprises").glob("*/*.json")))


def scan_surprises_files(root: Path, files: list) -> list[dict]:
    out = []
    for f in files:
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(s, dict):
            continue
        pl = s.get("payload") if isinstance(s.get("payload"), dict) else {}
        out.append({"path": str(f.relative_to(root)), "originator": s.get("originator"), "status": s.get("status"),
                    "urgency": s.get("urgency"), "created_at": s.get("created_at"), "last_seen": s.get("last_seen"),
                    "count": s.get("count", 1), "affects": pl.get("affects"),
                    "direction": (pl.get("disturbance_direction") or "")[:300]})
    return out


def scan_patches(root: Path) -> list[dict]:
    out = []
    for sub, pat in (("live", "*-to-*/*/manifest.json"), ("applied", "applied/*/manifest.json"),
                     ("rejected", "rejected/*/manifest.json")):
        for m in sorted((root / "patches").glob(pat)):
            try:
                man = json.loads(m.read_text())
            except (OSError, ValueError):
                man = {}
            pl = man.get("payload") if isinstance(man.get("payload"), dict) else {}
            out.append({"path": str(m.parent.relative_to(root)), "source": man.get("source"),
                        "target": man.get("target"), "status": man.get("status") or sub.upper(),
                        "created_at": man.get("created_at"),
                        "gates": [g.get("cmd") if isinstance(g, dict) else g for g in pl.get("verification_gates", [])]})
    return out


# ------------------------------------------------------------------ member view
def _read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _mtime(p: Path) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def handoff_focus(text: str, limit: int = 700) -> str:
    """The first meaningful part of HANDOFF.md (headings kept), for the member panel."""
    lines = [l.rstrip() for l in text.splitlines()]
    keep, n = [], 0
    for l in lines:
        if not l.strip():
            continue
        keep.append(l)
        n += len(l)
        if n > limit:
            break
    s = "\n".join(keep)
    return s[:limit] + ("..." if len(s) > limit else "")


def last_usage(root: Path) -> dict:
    out = {}
    try:
        for l in (root / "logs" / "usage.jsonl").read_text().splitlines()[-2000:]:
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("member"):
                out[r["member"]] = r
    except OSError:
        pass
    return out


_OUTCOME_CACHE: dict = {}


def _outcome(root: Path, u: dict) -> dict | None:
    """The session's outcome in plain words: recorded at exit by run_session.py, else read from its log (older
    sessions), cached by log path + size. Agent text is redacted before it leaves."""
    o = u.get("outcome")
    if not isinstance(o, dict):
        log = root / str(u.get("log") or "")
        if not u.get("log") or ".." in str(u.get("log")):
            return None
        try:
            key = (str(log), log.stat().st_size, u.get("rc"))
        except OSError:
            key = (str(log), -1, u.get("rc"))
        if key not in _OUTCOME_CACHE:
            import session_outcome
            c = session_outcome.classify(log, u.get("rc"), u.get("pipe"))
            _OUTCOME_CACHE[key] = {k: c[k] for k in ("kind", "text", "next", "detail")}
            if len(_OUTCOME_CACHE) > 500:
                _OUTCOME_CACHE.pop(next(iter(_OUTCOME_CACHE)))
        o = _OUTCOME_CACHE[key]
    out = {k: str(o.get(k) or "")[:400] for k in ("kind", "text", "next", "detail")}
    out["detail"] = secrets_.redact(root, out["detail"])
    return out


def member_view(root: Path, m: dict, r: dict, live: list, walls: list, surprises: list, usage: dict,
                detail: bool = False) -> dict:
    mid = m["id"]
    d = reg.member_dir(root, m)
    st = _read_json(d / ".swarms" / "state.json") or {}
    pulse = _read_json(root / ".organism" / "run" / "heartbeats" / f"{mid}.json") or {}
    hb = st.get("heartbeat") if isinstance(st.get("heartbeat"), dict) else {}
    mine = [e for e in live if e.get("member") == mid]
    now = time.time()
    last_out = _parse(pulse.get("last_output_at")) if pulse.get("running") else None
    stale = bool(mine) and last_out is not None and (now - last_out) / 60 > stale_minutes()
    w_in = [w for w in walls if w["target"] == mid]
    w_out = [w for w in walls if w["source"] == mid]
    owner_items = [w for w in w_out if w["target"] == "owner" and w["status"] in ("PENDING", "DEFERRED")]
    pressure = []
    bad = [w["path"] for w in w_in + w_out if w["status"] in BAD_WALL]
    if bad:
        pressure.append({"kind": "failed_or_escalated_walls", "count": len(bad), "paths": bad[:10]})
    up = root / "walls" / f"URGENT_{mid}.json"
    ut = _mtime(up)
    if ut is not None and (now - ut) / 60 > URGENT_UNDELIVERED_MIN:
        pressure.append({"kind": "urgent_undelivered", "since": _iso(ut)})
    sp = [s for s in surprises if s["status"] in OPEN_SURPRISE and s.get("urgency") in ("critical", "elevated")
          and (s.get("originator") == mid or (s.get("affects") and re.search(rf"(^|[^a-z0-9-]){re.escape(mid)}($|[^a-z0-9-])",
                                                                              str(s.get("affects")))))]
    if sp:
        pressure.append({"kind": "open_surprises", "count": len(sp), "paths": [s["path"] for s in sp[:10]]})
    if stale:
        pressure.append({"kind": "stale_session", "last_output_at": pulse.get("last_output_at")})
    times = [t for t in [*(w.get("mtime") for w in w_in + w_out), _mtime(d / ".swarms" / "state.json"),
                         _parse(pulse.get("last_pulse"))] if t]
    u = usage.get(mid) or {}
    v = {
        "id": mid, "kind": m.get("kind"), "level": m.get("level"), "parent": m.get("parent"),
        "dir": m.get("dir"), "pipe": reg.effective_pipe(r, m), "pipe_choice": m.get("pipe") or reg.FOLLOW,
        "pipe_locked": bool(m.get("pipe_locked")), "model": m.get("model"), "status": m.get("status", "ACTIVE"),
        "binder": m.get("binder"), "owns": m.get("owns", []), "certified": bool(m.get("certification")) or m.get("kind") == "root",
        "children": [c["id"] for c in reg.children(r, mid, active_only=False)],
        "phase": st.get("phase"),
        "session": {"live": bool(mine), "pids": [e.get("pid") for e in mine],
                    "pipe": mine[0].get("pipe") if mine else None,
                    "started_at": mine[0].get("started_at") if mine else None,
                    "last_pulse": pulse.get("last_pulse") if mine else None,
                    "last_output_at": pulse.get("last_output_at") if mine else None, "stale": stale,
                    "task": (secrets_.redact(root, str(pulse.get("task") or ""))[:300] or None) if mine else None},
        "last_session": ({"started_at": u.get("started_at"), "ended_at": u.get("ended_at"), "rc": u.get("rc"),
                          "seconds": u.get("seconds"), "pipe": u.get("pipe"), "outcome": _outcome(root, u),
                          "task": secrets_.redact(root, str(u.get("task") or ""))[:300] or None} if u else
                         # the heartbeat only counts once that session has ended (a running one is not "last")
                         ({"started_at": hb.get("started_at"), "ended_at": hb.get("ended_at"), "rc": hb.get("rc"),
                           "seconds": None, "pipe": hb.get("pipe"), "outcome": None, "task": None}
                          if hb.get("started_at") and hb.get("ended_at") else None)),
        "walls": {"pending_in": sum(w["status"] in ("PENDING", "RETRY") for w in w_in),
                  "open_out": sum(w["status"] in OPEN_WALL for w in w_out),
                  "owner_waiting": len(owner_items), "failed_or_escalated": len(bad)},
        "pressure": pressure,
        "signals": {"live": bool(mine), "owner_waiting": bool(owner_items), "pressure": bool(pressure),
                    "dormant": m.get("status") in ("DORMANT", "RETIRED")},
        "last_activity_at": _iso(max(times)) if times else None,
    }
    if detail:
        hp = d / ".swarms" / "HANDOFF.md"
        try:
            v["handoff_focus"] = secrets_.redact(root, handoff_focus(hp.read_text(errors="replace")))
        except OSError:
            v["handoff_focus"] = None
        cp = d / "CANON.md"
        try:
            v["canon_summary"] = secrets_.redact(root, handoff_focus(cp.read_text(errors="replace"), 900))
        except OSError:
            v["canon_summary"] = None
        key = lambda w: w.get("created_at") or ""
        v["recent_walls_in"] = sorted(w_in, key=key, reverse=True)[:15]
        v["recent_walls_out"] = sorted(w_out, key=key, reverse=True)[:15]
        v["decision_log_tail"] = [x for x in (st.get("decision_log") or [])[-5:]] if isinstance(st.get("decision_log"), list) else []
    return v


def organism_snapshot(root: Path, walls: list | None = None, surprises: list | None = None,
                      patches: list | None = None, last_event_id: int | None = None) -> dict:
    walls = scan_walls(root) if walls is None else walls
    surprises = scan_surprises(root) if surprises is None else surprises
    patches = scan_patches(root) if patches is None else patches
    r = reg.load(root)
    live = sessions.alive_readonly(root)
    usage = last_usage(root)
    org = _read_json(root / ".organism" / "organism.json") or {}
    members = [member_view(root, m, r, live, walls, surprises, usage) for m in r.get("members", [])]
    now = time.time()
    traffic: dict = {}
    for w in walls:
        a, b = w["source"], w["target"]
        k = (a, b)
        t = traffic.setdefault(k, {"from": a, "to": b, "walls_total": 0, "walls_24h": 0, "open": 0})
        t["walls_total"] += 1
        ct = _parse(w.get("created_at"))
        if ct and now - ct < 86400:
            t["walls_24h"] += 1
        if w["status"] in OPEN_WALL:
            t["open"] += 1
    pend = _pending_from_rows(walls)
    open_s = [s for s in surprises if s["status"] in OPEN_SURPRISE]
    rootm = reg.get(r, "root") or {}
    return {
        "schema": 1,
        "generated_at": oc.utc_now(),
        "organism": {"name": org.get("name"), "created_at": org.get("created_at"), "binder": rootm.get("binder"),
                     "default_pipe": reg.default_pipe(r)},
        "members": members,
        "tree": [{"parent": m["parent"], "child": m["id"]} for m in members if m.get("parent")],
        "traffic": sorted(traffic.values(), key=lambda t: (-t["walls_24h"], -t["walls_total"])),
        "owner": {"decisions": sum(p["lane"] == "decision" for p in pend), "fyi": sum(p["lane"] == "fyi" for p in pend),
                  "top": [p for p in pend if p["lane"] == "decision"][:3]},
        "live_sessions": [{"member": e.get("member"), "pid": e.get("pid"), "pipe": e.get("pipe"),
                           "started_at": e.get("started_at")} for e in live],
        "surprises": {"open": len(open_s), "critical": sum(s.get("urgency") == "critical" for s in open_s),
                      "elevated": sum(s.get("urgency") == "elevated" for s in open_s)},
        "patches": {"pending": sum(p["status"] in ("PENDING", "REVIEWED") for p in patches)},
        "walls": {"total": len(walls), "open": sum(w["status"] in OPEN_WALL for w in walls),
                  "malformed": sum(w["status"] == "MALFORMED" for w in walls)},
        "last_event_id": last_event_id,
    }


def _pending_from_rows(walls: list) -> list[dict]:
    """Owner inbox from wall rows: same ordering as adjudication.pending()."""
    import adjudication
    rows = []
    for w in walls:
        if not w["channel"].endswith("-to-owner") or w["status"] not in ("PENDING", "DEFERRED"):
            continue
        is_adj = bool(w.get("valid_adjudication"))
        rows.append({"path": w["path"], "source": w["source"], "type": w["type"], "status": w["status"],
                     "created_at": w["created_at"], "lane": "decision" if is_adj else "fyi",
                     "urgency": w.get("urgency") if is_adj else None, "input_type": w.get("input_type") if is_adj else None,
                     "summary": w.get("summary")})
    rows.sort(key=lambda r: (r["lane"] != "decision", r["status"] == "DEFERRED",
                             adjudication.URGENCY_ORDER.get(r["urgency"] or "routine", 2), r["created_at"] or ""))
    return rows


# ------------------------------------------------------------------ logs (summarised, never the raw stream)
def _log_result(root: Path, rel: str) -> str | None:
    """the result line of one session log (read from its tail), capped and redacted; None when it has none"""
    p = (root / rel).resolve()
    logs = (root / "logs").resolve()
    if logs not in p.parents or not p.is_file():
        return None
    size = p.stat().st_size
    with open(p, "rb") as fh:
        fh.seek(max(0, size - 200_000))
        text = fh.read().decode("utf-8", "replace")
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") and '"result"' in s:
            try:
                o = json.loads(s)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("type") == "result":
                return secrets_.redact(root, str(o.get("result", ""))[:8000])
    return None


def member_sessions(root: Path, member: str, limit: int = 10) -> dict:
    """a member's recent sessions, newest first, from logs/usage.jsonl (one line per ended session): when, how long,
    what it was asked, how it ended, and its own summary from its log. Never the raw stream."""
    rows = []
    try:
        lines = (root / "logs" / "usage.jsonl").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("member") == member:
            rows.append(o)
    out = []
    for o in rows[-limit:][::-1]:
        oc_ = o.get("outcome") if isinstance(o.get("outcome"), dict) else {}
        log = o.get("log") if isinstance(o.get("log"), str) else ""
        out.append({"started_at": o.get("started_at"), "ended_at": o.get("ended_at"), "seconds": o.get("seconds"),
                    "rc": o.get("rc"), "pipe": o.get("pipe"),
                    "task": secrets_.redact(root, str(o.get("task") or ""))[:2000] or None,
                    "outcome": {k: secrets_.redact(root, str(oc_.get(k) or "")) for k in ("kind", "text", "next", "detail")},
                    "result": _log_result(root, log) if log else None})
    return {"member": member, "sessions": out}


def log_summary(root: Path, member: str, max_items: int = 12) -> dict:
    logs = sorted((root / "logs").glob(f"{member}-*.jsonl"), key=lambda p: p.stat().st_mtime)
    logs = [p for p in logs if re.fullmatch(re.escape(member) + r"-\d{4}-\d\d-\d\dT[\d-]+Z\.jsonl", p.name)]
    if not logs:
        return {"member": member, "log": None, "items": [], "result": None}
    p = logs[-1]
    size = p.stat().st_size
    with open(p, "rb") as fh:
        fh.seek(max(0, size - 400_000))
        text = fh.read().decode("utf-8", "replace")
    items, tools, result = [], {}, None
    for line in text.splitlines()[-3000:]:
        s = line.strip()
        o = None
        if s.startswith("{"):
            try:
                o = json.loads(s)
            except ValueError:
                o = None
        if isinstance(o, dict):
            if o.get("type") == "assistant" and isinstance(o.get("message"), dict):
                for c in o["message"].get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "text" and c.get("text", "").strip():
                        items.append(c["text"].strip()[:300])
                    elif isinstance(c, dict) and c.get("type") == "tool_use":
                        tools[c.get("name", "?")] = tools.get(c.get("name", "?"), 0) + 1
            elif o.get("type") == "result":
                # the session's own summary, whole (the console renders it as rich text); a cap keeps a runaway
                # result from bloating the response
                full = str(o.get("result", ""))
                result = {"result": full[:8000], "truncated": len(full) > 8000, "is_error": o.get("is_error"),
                          "num_turns": o.get("num_turns")}
        elif s:
            items.append(s[:300])
    items = [secrets_.redact(root, x) for x in items[-max_items:]]
    if result:
        result["result"] = secrets_.redact(root, result["result"])
    return {"member": member, "log": str(p.relative_to(root)), "size": size,
            "modified_at": _iso(p.stat().st_mtime), "items": items, "tool_calls": tools, "result": result}
