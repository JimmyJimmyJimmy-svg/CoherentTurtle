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
sys.path.insert(0, str(Path(__file__).resolve().parent))
import owner_seal  # noqa: E402

BASE = {"owner": 100, "notice": 45, "inbox": 40, "scheduled": 38, "recover": 35, "request": 30, "loop_due": 25,
        "reports": 20, "root_plan": 50, "background": 28}
# scheduled: a run of the owner's loop (below your own tasks and inbox); background: One's bulk work (Research all /
# Find prospects): asked for by the person's one click, below everything else they ask for (ONE_JOBS v0.4 B3)
URG = {"critical": 60, "elevated": 25}
REPORT_TYPES = ("REPORT", "ACK", "INFO", "HANDSHAKE", "STATUS", "PROGRESS", "HEARTBEAT")
WORD = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Antigravity", "open": "OpenCode"}


def _ts(s) -> float | None:
    if isinstance(s, (int, float)):
        return float(s)
    t = pil.parse_ts(s) if s else None
    return t.timestamp() if t else None


def requests_dir(root: Path) -> Path:
    """Requests from members and the turtle itself (the organism tree: a turn can write here)."""
    return root / ".organism" / "turtle" / "requests"


def owner_requests_dir(root: Path) -> Path:
    """The owner's own requests (the task box, urgent messages, loop runs) live in the turtle's private state, where a
    turn cannot write (macOS: the turn sandbox denies it; review M10). Refs to them are OWNER_REF + file name."""
    return owner_seal.private_base(root) / "turtle" / "requests"


OWNER_REF = "owner-requests/"
REQ_REF = ".organism/turtle/requests/"
OWNER_KINDS = ("owner_input", "owner_loop")


def is_request_ref(r) -> bool:
    return isinstance(r, str) and (r.startswith(REQ_REF) or r.startswith(OWNER_REF)) and ".." not in r


def ref_file(root: Path, r: str) -> Path:
    """The file behind a request ref (organism queue or the owner's private queue)."""
    if r.startswith(OWNER_REF):
        return owner_requests_dir(root) / Path(r).name
    return root / r


def as_trusted(q: dict, owner: bool) -> dict:
    """A request as the turtle may believe it. Only the owner's private queue speaks for the owner: anything in the
    organism tree that claims to (by "owner", an owner kind, pinned or critical) is read as a plain request from an
    unverified sender, so a prompt-injected turn cannot queue work as the owner (review M10)."""
    if owner or not isinstance(q, dict):
        return q
    claims = q.get("by") == "owner" or q.get("kind") in OWNER_KINDS
    if not claims:
        return q
    return {**q, "by": "unverified", "kind": "request" if q.get("kind") in OWNER_KINDS else q.get("kind"),
            "urgency": None, "pin": False, "loop_id": None, "loop_name": None}


def open_requests(root: Path) -> list[tuple[Path, dict]]:
    """Every open request, the owner's private ones marked owner=True; ref(root, f) gives the ref for a file."""
    out = []
    for d, owner in ((requests_dir(root), False), (owner_requests_dir(root), True)):
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            o = pil.read_json(f)
            if isinstance(o, dict) and o.get("member"):
                if owner and o.get("by") != "owner":
                    continue
                out.append((f, as_trusted(o, owner)))
    return out


def ref(root: Path, f: Path) -> str:
    if f.parent == owner_requests_dir(root):
        return OWNER_REF + f.name
    return str(f.relative_to(root))


JOB_MEMBER = "root"      # One's jobs are the person's requests to the turtle's root (one_jobs.JOB_MEMBER)


def _resume_reqs(root: Path) -> set:
    """File names of the requests the loop queued to carry out the person's yes (private record, never a task's)."""
    try:
        import slot
        p = slot.state_dir(root) / "own_browser.json"
        d = pil.read_json(p) if not p.is_symlink() else None
        rs = (d or {}).get("resume") if isinstance(d, dict) else None
        return {(str(r.get("req")), str(r.get("member"))) for r in (rs or {}).values() if isinstance(r, dict)
                and r.get("state") == "queued" and r.get("req")}
    except Exception:      # noqa: BLE001
        return set()


def is_background(root: Path, f: Path, q: dict) -> bool:
    """A request that serves one of One's background jobs (ONE_JOBS v0.4 B3): only in the person's private queue."""
    return bool(isinstance(q, dict) and q.get("one_job") and q.get("one_priority") == "background"
                and f.parent == owner_requests_dir(root))


def open_decisions(root: Path) -> dict[str, list[dict]]:
    """member -> its open OWNER_ADJUDICATION walls (PENDING / ACCEPTED / DEFERRED: that branch waits)."""
    out: dict[str, list[dict]] = {}
    for ch, f, w in pil.iter_walls(root):
        if ch.endswith("-to-owner") and isinstance(w, dict) and w.get("type") == "OWNER_ADJUDICATION" \
                and w.get("status") in ("PENDING", "DEFERRED", "ACCEPTED"):
            out.setdefault(ch[: -len("-to-owner")], []).append(w)
    return out


def wall_key(rel: str, w: dict) -> str:
    if rel.startswith("walls/owner-to-"):    # the owner's walls: counted per wall, so a turn that reopens one (new
        return rel                           # status or history) gets it at most max_gives times (M10 recheck 2)
    return f"{rel}|{w.get('status')}|{len(w.get('history') or [])}"


def _by_owner(root: Path, rel: str, w: dict) -> bool:
    """An owner reason only when the kit wrote the wall as the owner from outside any session, which leaves its seal in
    the private ledger (owner_seal.py). A wall a turn wrote, or an owner wall a turn edited, is a plain message
    (review F17, M10)."""
    h = w.get("history") or []
    return bool(h) and isinstance(h[0], dict) and h[0].get("by") == "owner" and owner_seal.is_owner_wall(root, rel, w)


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


def _plan_waits(root: Path, mid: str | None) -> bool:
    """lib/plan_gate.py: the member's plan has parts still open (its join is held)."""
    try:
        lib = str(Path(__file__).resolve().parents[2] / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import plan_gate
        return bool(mid) and plan_gate.waiting(root, mid)
    except Exception:      # noqa: BLE001
        return False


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
    import abandon        # the owner's Abandon Task: a hard gate on every path that could resume it (0.1.8-test.7)
    gone = abandon.gate(root)

    def add(mid, kind, since, text, urgency=None, ref=None, pin=False, src=None, group=None):
        if mid not in members:
            return
        e = c.setdefault(group or mid, {"member": mid, "reasons": [], "items": [], "kinds": set(), "oldest": now, "never_offered_since": None,
                               "urgency": None, "senders": set(), "refs": [], "pin": False, "reports": 0,
                               "oldest_report": now})
        e["reasons"].append(text)
        e["items"].append({"kind": kind, "text": text, "ref": ref, "src": src})    # activity.py words them (0.1.8)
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
        if isinstance(w, dict) and ch.startswith("owner-to-") and w.get("status") in owner_seal.DONE_STATUSES:
            owner_seal.note_closed(root, str(f.relative_to(root)), w)     # a finished owner wall is never replayed
        if not isinstance(w, dict) or w.get("status") not in ("PENDING", "RETRY"):
            continue
        src, _, dst = ch.partition("-to-")
        if dst not in members or gone.wall(w):
            continue
        rel = str(f.relative_to(root))
        if given.get(wall_key(rel, w), 0) >= max_gives:
            stuck.append(rel)
            continue
        pl = w.get("payload") if isinstance(w.get("payload"), dict) else {}
        urg = w.get("urgency") or pl.get("urgency")
        since = _ts(w.get("created_at"))
        typ = str(w.get("type", "")).upper()
        if src == "owner" and _by_owner(root, rel, w):
            what = "your answer" if "RESPONSE" in typ else "your message"
            add(dst, "owner", since, f"{what} is waiting", urg, rel, pin=bool(pl.get("now") or pl.get("pin")), src="owner")
        elif any(t in typ for t in REPORT_TYPES):
            add(dst, "reports", since, f"a report from {src}", urg, rel, src=src)
            e = c[dst]
            e["reports"] += 1
            e["oldest_report"] = min(e["oldest_report"], since or now)
        else:
            who = "someone who says they are the owner (not verified)" if src == "owner" else src
            add(dst, "inbox", since, f"a message from {who}", urg, rel, src=src)
            c[dst]["senders"].add(src)

    waiting = open_decisions(root)
    opened = open_requests(root)
    # ONE_JOBS v0.4 B3: One's background jobs (a Research all run, Find prospects) run in a session of their own, one
    # job at a time, and only while none of the person's own requests is open; a person's request waits at most for
    # the background session running now. Only the private queue can mark a job background (the loop writes it).
    bg_turns = {str(q.get("turn_id")) for f, q in opened if is_background(root, f, q) and q.get("turn_id")}
    bg: list = []
    person_groups: set = set()
    resumes = _resume_reqs(root)
    for f, q in opened:
        mid, kind = q.get("member"), q.get("kind", "request")
        rel = ref(root, f)
        if gone.request(rel, q):
            continue      # abandoned by the owner (or queued by a turn of an abandoned task): never runs again
        if q.get("waiting_on") == "approval" and q.get("by") == "owner" and f.parent == owner_requests_dir(root):
            continue      # waits for the person's answer to its card; the loop reopens it after a yes
        if kind == "again" and waiting.get(mid):
            ids = {x for w in waiting[mid] for x in ((w.get("payload") or {}).get("blocked_requests") or [])}
            if not ids or f.stem in ids or rel in ids:
                continue      # this branch waits for the owner; the member's other reasons still run
        if kind == "again" and q.get("plan_join") and _plan_waits(root, mid):
            continue      # 0.1.7 A2: the planner's join waits until every part of its plan has ended
        if is_background(root, f, q):
            bg.append((f, q, rel))      # never merged with anything else (below)
            continue
        if kind == "again" and q.get("continuation") and str(q.get("turn") or "") in bg_turns:
            continue      # a background job's continuation note: its next session restarts from the job (closed with it)
        k = {"notice": "notice", "owner_input": "owner", "owner_loop": "scheduled"}.get(kind, "request")
        if q.get("resume_after_yes") and kind == "again" and (f.name, str(mid)) in resumes and \
                f.parent == requests_dir(root) and q.get("by") == "turtle":
            person_groups.add(mid)      # the person's own work going on after their yes (private record says so)
        add(mid, k, _ts(q.get("created_at")), q.get("why") or ("asked to run" if kind == "water" else "asked for another turn"),
            q.get("urgency"), rel, pin=bool(q.get("pin")))

    for mid, s in (stats.get("members") or {}).items():
        if s.get("needs_recovery") and mid in members and not gone.turn(s.get("last_turn_id")):
            add(mid, "recover", _ts(s.get("last_ended_at")), "its last session ended before it finished")

    fired = stats.get("loops_fired") or {}
    for mid, m in members.items():
        for lp in _loops_due(root, m, fired):
            add(mid, "loop_due", lp["since"], f"its open loop '{lp['id']}' is due", ref="loop:" + lp["key"])

    if bg:      # B3: queue() lets it run only while none of the person's own requests can run
        # the job a session already worked on goes on first (its continuation and its own request), then the oldest
        go = [x for x in bg if x[1].get("waiting_on") == "continue" or x[1].get("kind") == "again"]
        if go:
            tid = next((str(x[1].get("turn_id") or x[1].get("turn") or "") for x in go), "")
            pick = [x for x in bg if tid and tid in (str(x[1].get("turn_id") or ""), str(x[1].get("turn") or ""))] \
                or go[:1]
        else:
            pick = sorted(bg, key=lambda x: (str(x[1].get("queued_at") or x[1].get("created_at") or ""),
                                             str(x[1].get("created_at") or ""), x[0].name))[:1]
        for f, q, rel in pick:
            add(JOB_MEMBER, "background", _ts(q.get("created_at")), q.get("why") or "background work from One",
                None, rel, group="#background")

    cad = str(cfg.get("root_cadence", "needed"))
    last = stats.get("last_member")
    if "root" in members and last and last != "root" and cad != "needed":
        since_root = int(stats.get("member_turns_since_root", 0))
        n = 1 if cad == "every" else int(cad.split(":")[1]) if cad.startswith("batch:") else 0
        if n and since_root >= n:
            add("root", "root_plan", _ts(stats.get("last_ended_at")), f"read the last {since_root} result(s) and plan")

    out = []
    for e in c.values():
        mid = e["member"]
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
        streak = 0 if {"owner", "background"} & e["kinds"] else int(ms.get("no_progress_streak", 0))
        score = (base + unblock + urg + age) / (1 + cost) * (0.5 ** streak)
        only_reports = e["kinds"] <= {"reports"}
        idle_only = only_reports and e["reports"] < int(cfg.get("reports_batch", 3)) \
            and (now - e["oldest_report"]) / 3600 < float(cfg.get("reports_max_age_h", 2))
        never = e["never_offered_since"]
        cand = {"member": mid, "pipe": pipe, "kinds": sorted(e["kinds"]), "refs": e["refs"], "pin": e["pin"],
                "person": "owner" in e["kinds"] or (mid in person_groups and "background" not in e["kinds"]),
                "score": round(score, 2), "parts": {"base": base, "unblock": unblock, "urgency": urg,
                                                    "age": round(age, 1), "cost": round(cost, 2), "streak": streak},
                "oldest_age_h": round(age_h, 2), "never_offered_age_h": round((now - never) / 3600, 2) if never else 0,
                "reasons": e["reasons"], "items": e["items"], "only_if_idle": idle_only, "minutes": mins}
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
