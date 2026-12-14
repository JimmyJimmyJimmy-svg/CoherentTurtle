"""sense.py — what could run next and what each candidate is worth (TURTLE_DESIGN v0.2 §5). Stdlib only.

candidates(root, cfg, stats) -> (list of candidates best first, list of stuck wall paths)
A candidate is one member with the set of its reasons (owner, inbox, reports, request, recover, loop_due, notice,
root_plan). score = (max base + unblock + urgency + age) / (1 + cost) * 0.5^streak; owner reasons ignore the streak.
age counts from when a reason was last offered to a turn (its creation if never), capped. A wall offered max_gives
times without changing is stuck: dropped from the reasons and reported, so it cannot capture turns (review F10).
A candidate whose only reasons are plain reports is marked only_if_idle unless reports_batch are waiting or the oldest
is older than reports_max_age_h: reports are read in batches (review F9).
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
import reg  # noqa: E402
import pil  # noqa: E402

BASE = {"owner": 100, "notice": 45, "inbox": 40, "scheduled": 38, "recover": 35, "request": 30, "loop_due": 25,
        "reports": 20, "root_plan": 50}       # scheduled: a run of the owner's loop (below your own tasks and inbox)
URG = {"critical": 60, "elevated": 25}
REPORT_TYPES = ("REPORT", "ACK", "INFO", "HANDSHAKE", "STATUS", "PROGRESS", "HEARTBEAT")
WORD = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Antigravity", "open": "OpenCode"}


def _ts(s) -> float | None:
    if isinstance(s, (int, float)):
        return float(s)
    t = pil.parse_ts(s) if s else None
    return t.timestamp() if t else None


def requests_dir(root: Path) -> Path:
    return root / ".organism" / "turtle" / "requests"


def open_requests(root: Path) -> list[tuple[Path, dict]]:
    out = []
    d = requests_dir(root)
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        o = pil.read_json(f)
        if isinstance(o, dict) and o.get("member"):
            out.append((f, o))
    return out


def open_decisions(root: Path) -> dict[str, list[dict]]:
    """member -> its open OWNER_ADJUDICATION walls (PENDING / ACCEPTED / DEFERRED: that branch waits)."""
    out: dict[str, list[dict]] = {}
    for ch, f, w in pil.iter_walls(root):
        if ch.endswith("-to-owner") and isinstance(w, dict) and w.get("type") == "OWNER_ADJUDICATION" \
                and w.get("status") in ("PENDING", "DEFERRED", "ACCEPTED"):
            out.setdefault(ch[: -len("-to-owner")], []).append(w)
    return out


def wall_key(rel: str, w: dict) -> str:
    return f"{rel}|{w.get('status')}|{len(w.get('history') or [])}"


def _by_owner(w: dict) -> bool:
    """An owner reason only when the kit wrote the wall as the owner (first history entry by owner, not from inside a
    member session). Same-user agents could still forge a file; this stops the casual path (review F17)."""
    h = w.get("history") or []
    return bool(h) and isinstance(h[0], dict) and h[0].get("by") == "owner"


def _loops_due(root: Path, m: dict, fired: dict) -> list[dict]:
    st = pil.read_json(reg.member_dir(root, m) / ".swarms" / "state.json") or {}
    out = []
    now = time.time()
    loops = st.get("active_loops") if isinstance(st, dict) else None
    for lp in loops if isinstance(loops, list) else []:
        if not isinstance(lp, dict):
            continue
        dl = lp.get("deadline") or lp.get("expected_completion")
        t = _ts(dl) if isinstance(dl, str) else None
        key = f"{m['id']}:{lp.get('id')}:{dl}"
        if t and t <= now and key not in fired:
            out.append({"key": key, "id": lp.get("id"), "since": t})
    return out


def candidates(root: Path, cfg: dict, stats: dict) -> tuple[list[dict], list[str]]:
    r = reg.load(root)
    members = {m["id"]: m for m in r.get("members", []) if m.get("status", "ACTIVE") == "ACTIVE"}
    now = time.time()
    offered = stats.get("offered") or {}
    given = stats.get("given") or {}
    max_gives = int(cfg.get("max_gives", 2))
    age_cap_h = float(cfg.get("age_cap_hours", 4))
    c: dict[str, dict] = {}
    stuck: list[str] = []

    def add(mid, kind, since, text, urgency=None, ref=None, pin=False):
        if mid not in members:
            return
        e = c.setdefault(mid, {"member": mid, "reasons": [], "kinds": set(), "oldest": now, "never_offered_since": None,
                               "urgency": None, "senders": set(), "refs": [], "pin": False, "reports": 0,
                               "oldest_report": now})
        e["reasons"].append(text)
        e["kinds"].add(kind)
        last = offered.get(ref) if ref else None
        t = max(since or now, last or 0) if last else (since or now)
        e["oldest"] = min(e["oldest"], t)
        if ref and not last and since:
            e["never_offered_since"] = min(e["never_offered_since"] or now, since)
        if urgency in URG and (e["urgency"] is None or URG[urgency] > URG.get(e["urgency"], 0)):
            e["urgency"] = urgency
        if ref:
            e["refs"].append(ref)
        e["pin"] = e["pin"] or pin

    for ch, f, w in pil.iter_walls(root):
        if not isinstance(w, dict) or w.get("status") not in ("PENDING", "RETRY"):
            continue
        src, _, dst = ch.partition("-to-")
        if dst not in members:
            continue
        rel = str(f.relative_to(root))
        if given.get(wall_key(rel, w), 0) >= max_gives:
            stuck.append(rel)
            continue
        pl = w.get("payload") if isinstance(w.get("payload"), dict) else {}
        urg = w.get("urgency") or pl.get("urgency")
        since = _ts(w.get("created_at"))
        typ = str(w.get("type", "")).upper()
        if src == "owner" and _by_owner(w):
            what = "your answer" if "RESPONSE" in typ else "your message"
            add(dst, "owner", since, f"{what} is waiting", urg, rel, pin=bool(pl.get("now") or pl.get("pin")))
        elif any(t in typ for t in REPORT_TYPES):
            add(dst, "reports", since, f"a report from {src}", urg, rel)
            e = c[dst]
            e["reports"] += 1
            e["oldest_report"] = min(e["oldest_report"], since or now)
        else:
            add(dst, "inbox", since, f"a message from {src}", urg, rel)
            c[dst]["senders"].add(src)

    waiting = open_decisions(root)
    for f, q in open_requests(root):
        mid, kind = q.get("member"), q.get("kind", "request")
        rel = str(f.relative_to(root))
        if kind == "again" and waiting.get(mid):
            ids = {x for w in waiting[mid] for x in ((w.get("payload") or {}).get("blocked_requests") or [])}
            if not ids or f.stem in ids or rel in ids:
                continue      # this branch waits for the owner; the member's other reasons still run
        k = {"notice": "notice", "owner_input": "owner", "owner_loop": "scheduled"}.get(kind, "request")
        add(mid, k, _ts(q.get("created_at")), q.get("why") or ("asked to run" if kind == "water" else "asked for another turn"),
            q.get("urgency"), rel, pin=bool(q.get("pin")))

    for mid, s in (stats.get("members") or {}).items():
        if s.get("needs_recovery") and mid in members:
            add(mid, "recover", _ts(s.get("last_ended_at")), "its last session ended before it finished")

    fired = stats.get("loops_fired") or {}
    for mid, m in members.items():
        for lp in _loops_due(root, m, fired):
            add(mid, "loop_due", lp["since"], f"its open loop '{lp['id']}' is due", ref="loop:" + lp["key"])

    cad = str(cfg.get("root_cadence", "needed"))
    last = stats.get("last_member")
    if "root" in members and last and last != "root" and cad != "needed":
        since_root = int(stats.get("member_turns_since_root", 0))
        n = 1 if cad == "every" else int(cad.split(":")[1]) if cad.startswith("batch:") else 0
        if n and since_root >= n:
            add("root", "root_plan", _ts(stats.get("last_ended_at")), f"read the last {since_root} result(s) and plan")

    out = []
    for mid, e in c.items():
        m = members[mid]
        pipe = reg.effective_pipe(r, m)
        ms = (stats.get("members") or {}).get(mid, {})
        base = max(BASE[k] for k in e["kinds"])
        unblock = min(45, 15 * len(e["senders"]))
        urg = URG.get(e["urgency"] or "", 0)
        age_h = max(0.0, (now - e["oldest"]) / 3600)
        age = 10 * min(age_h, age_cap_h)
        mins = float(ms.get("median_minutes") or cfg.get("default_turn_minutes", 10))
        price = float((cfg.get("pipe_price") or {}).get(pipe.split(":")[0], 1.0))
        cost = mins / 30 * price
        streak = 0 if "owner" in e["kinds"] else int(ms.get("no_progress_streak", 0))
        score = (base + unblock + urg + age) / (1 + cost) * (0.5 ** streak)
        only_reports = e["kinds"] <= {"reports"}
        idle_only = only_reports and e["reports"] < int(cfg.get("reports_batch", 3)) \
            and (now - e["oldest_report"]) / 3600 < float(cfg.get("reports_max_age_h", 2))
        never = e["never_offered_since"]
        cand = {"member": mid, "pipe": pipe, "kinds": sorted(e["kinds"]), "refs": e["refs"], "pin": e["pin"],
                "score": round(score, 2), "parts": {"base": base, "unblock": unblock, "urgency": urg,
                                                    "age": round(age, 1), "cost": round(cost, 2), "streak": streak},
                "oldest_age_h": round(age_h, 2), "never_offered_age_h": round((now - never) / 3600, 2) if never else 0,
                "reasons": e["reasons"], "only_if_idle": idle_only, "minutes": mins}
        cand["why"] = explain(cand)
        out.append(cand)
    out.sort(key=lambda x: (-x["score"], -x["oldest_age_h"]))
    return out, stuck


def explain(c: dict) -> str:
    """One line for the owner: what is waiting, who waits on it, what it costs."""
    rs = c["reasons"]
    head = rs[0] if len(rs) == 1 else f"{rs[0]} (+{len(rs) - 1} more)"
    bits = [head]
    if c["oldest_age_h"] >= 1:
        bits.append(f"waiting {c['oldest_age_h']:.0f} h")
    elif c["oldest_age_h"] * 60 >= 1:
        bits.append(f"waiting {c['oldest_age_h'] * 60:.0f} min")
    if c["parts"]["unblock"]:
        n = c["parts"]["unblock"] // 15
        bits.append(f"{n} swarm{'s wait' if n > 1 else ' waits'} on it")
    if c["parts"]["urgency"]:
        bits.append("marked urgent")
    if c["parts"]["streak"]:
        bits.append(f"last {c['parts']['streak']} turn(s) changed nothing")
    mins = c["minutes"]
    took = "under a minute" if mins < 1 else f"~{mins:.0f} min"
    bits.append(f"usually {took} on {WORD.get(c['pipe'].split(':')[0], c['pipe'])}")
    return f"{c['member']} — " + "; ".join(bits)
