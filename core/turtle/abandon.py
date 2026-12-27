"""abandon.py — Abandon Task (owner 2026-12-23: "turtle is trying to go back and finish old tasks even when I asked it
not to ... I should have an abandon task feature that ensures turtle doesn't try to resume it").

A HARD state in the turtle's private state (a task cannot write it), not words in a prompt a model can override:

  organism turtle abandon <request id> [--reason TEXT] [--json]   owner only
  organism turtle resume-task <request id> [--json]                owner only: the only way back
  organism turtle abandoned [--json]                               the abandoned tasks
  organism turtle match-abandon "<message>"                        is this message "stop working on X"? (JSON)

What abandoning does (abandon_task):
  1. finds the task's whole LINEAGE: the owner's request, every turn that served it, every request those turns queued
     ("again" continuations, `organism water` steps, plan parts and joins, design-check rounds: their `turn` or
     `from_turn`), every turn that served those, and the plans of the members involved; repeated until nothing new;
  2. stops it if a turn of it is running (the same stop as Stop);
  3. closes every open request of it (outcome "abandoned"; moved to done/), drops its plan (status "abandoned", the
     planner's queued next step removed), cancels its waiting pictures, clears its members' recovery flag;
  4. sets aside what a later session would read and resume from: a member's .swarms/HANDOFF.md and the active_loops of
     its .swarms/state.json, when this task's turns were the last to write them (kept in private state, restored by
     resume-task);
  5. records the lineage. From then on every path that could resume work skips it for good (gates): the loop's
     candidates (core/turtle/sense.py: requests, walls a turn of it wrote, recovery), the end of a turn of it that was
     still running (no continuation, no recovery: turtle.py account), its plan (lib/plan_gate.py: status "abandoned").
     Anything such a turn queues later carries its turn id and is skipped by the same gate.
resume-task reopens the requests abandon closed, restores the plan and the set-aside files (never over newer ones)
and lifts the gates; the work then continues as it was.
"""
from __future__ import annotations

import calendar
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import slot as slotmod  # noqa: E402

STORE = "abandoned.json"
OWNER_REF = "owner-requests/"
REQ_REF = ".organism/turtle/requests/"
MARK = "ORGANISM_TURN"


# ------------------------------------------------------------------ the record (private state)
def store_path(root: Path) -> Path:
    return slotmod.state_dir(root) / STORE


def load(root: Path) -> dict:
    try:
        d = json.loads(store_path(root).read_text())
        if isinstance(d, dict) and isinstance(d.get("tasks"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"v": 1, "tasks": {}}


def save(root: Path, d: dict) -> None:
    p = store_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    oc.atomic_write(p, json.dumps(d, indent=1, default=str) + "\n")


def active(root: Path) -> dict:
    """request id -> record, for every task abandoned and not resumed."""
    return {k: v for k, v in load(root)["tasks"].items() if isinstance(v, dict) and not v.get("resumed_at")}


class Gate:
    """What the loop must never run again: request refs (and their file names) and turn ids of abandoned tasks."""

    def __init__(self, root: Path):
        self.refs: set[str] = set()
        self.names: set[str] = set()
        self.turns: set[str] = set()
        self.members: set[str] = set()
        for rec in active(root).values():
            self.refs.update(rec.get("refs") or [])
            self.turns.update(rec.get("turns") or [])
            self.members.update(rec.get("members") or [])
        self.names = {Path(r).name for r in self.refs}
        self.rids = {Path(r).stem for r in self.refs if r.startswith(OWNER_REF)}

    def __bool__(self) -> bool:
        return bool(self.refs or self.turns)

    def request(self, rel: str | None, q: dict | None) -> bool:
        """A request of an abandoned task: one of its refs, or queued by one of its turns (continuation, step, part)."""
        if not self:
            return False
        if rel and (rel in self.refs or (Path(rel).name in self.names and is_request_ref(rel))):
            return True
        return bool(queued_by(q) & self.turns)

    def wall(self, w) -> bool:
        """A wall a turn of an abandoned task wrote (wall.py records the writing turn in its first history entry)."""
        if not self.turns or not isinstance(w, dict):
            return False
        h = w.get("history") or []
        return bool(h) and isinstance(h[0], dict) and h[0].get("turn") in self.turns

    def turn(self, tid: str | None) -> bool:
        return bool(tid) and tid in self.turns


def gate(root: Path) -> Gate:
    try:
        return Gate(root)
    except Exception:      # noqa: BLE001 -- an unreadable record must never stop the loop; it is rewritten on use
        g = Gate.__new__(Gate)
        g.refs, g.names, g.turns, g.members, g.rids = set(), set(), set(), set(), set()
        return g


def picture_gone(g: Gate, j: dict) -> bool:
    """A picture job of an abandoned task: asked by one of its turns, or for its request."""
    return bool(g) and (tid(j.get("turn")) in g.turns or bool(set(j.get("for_requests") or []) & g.rids))


def tid(v) -> str | None:
    """A turn id from '<turn id>' or ORGANISM_TURN's '<organism id>/<turn id>' (`turtle again` stores the latter)."""
    return v.split("/", 1)[1] if isinstance(v, str) and "/" in v else (v if isinstance(v, str) and v else None)


def queued_by(q) -> set[str]:
    """The turns that queued this request (its `turn` and `from_turn`), as turn ids."""
    q = q if isinstance(q, dict) else {}
    return {t for t in (tid(q.get("turn")), tid(q.get("from_turn"))) if t}


def turn_from_env() -> str | None:
    """The turn this process runs inside (ORGANISM_TURN = '<organism id>/<turn id>'), or None outside turns."""
    v = os.environ.get(MARK) or os.environ.get("ORGANISM_FROM_TURN") or ""     # FROM_TURN: lib/plan_gate.py
    return v.split("/", 1)[1] if "/" in v else (v or None)


def is_request_ref(r) -> bool:
    return isinstance(r, str) and (r.startswith(REQ_REF) or r.startswith(OWNER_REF)) and ".." not in r


# ------------------------------------------------------------------ lineage
def _requests(root: Path, T) -> list[tuple[str, Path, bool, dict]]:
    """(open-form ref, file, is_open, request) for every request, open and done, in both queues."""
    out = []
    for d, pref in ((T.sense.owner_requests_dir(root), OWNER_REF), (T.sense.requests_dir(root), REQ_REF)):
        for sub, is_open in ((d, True), (d / "done", False)):
            try:
                files = sorted(sub.glob("*.json"))
            except OSError:
                continue
            for f in files:
                if f.is_symlink():
                    continue
                q = T.rj(f, {})
                if q:
                    out.append((pref + f.name, f, is_open, q))
    return out


def find_request(root: Path, rid: str, T) -> tuple[str, Path, bool, dict] | None:
    """The owner's request with this id (file stem), open or done."""
    rid = Path(str(rid)).stem
    for ref, f, is_open, q in _requests(root, T):
        if ref.startswith(OWNER_REF) and f.stem == rid and q.get("by") == "owner":
            return ref, f, is_open, q
    return None


def task_of(root: Path, refs, T, depth: int = 8) -> tuple[list[str], list[str]]:
    """The person's request(s) a turn with these refs works for (lineage() walked upward: a request queued by a turn
    -> that turn's refs -> ...), as (owner request refs, files of those still open). 0.2.2: a batch approval belongs to
    the task, so a later turn of the same task keeps it and it ends when the person's request is closed."""
    reqs = _requests(root, T)
    by_ref = {ref: (f, o, q) for ref, f, o, q in reqs}
    tmap = {t.get("turn_id"): t for t in T.turns(root, 4000) if isinstance(t, dict)}
    cur = T.cur_of(root)
    if cur.get("turn_id"):
        tmap[cur["turn_id"]] = {"turn_id": cur["turn_id"], "refs": cur.get("refs") or []}
    owners, seen = set(), set()
    frontier = {r for r in (refs or []) if is_request_ref(r)}
    for _ in range(depth):
        nxt = set()
        for r in frontier - seen:
            seen.add(r)
            f, _o, q = by_ref.get(r, (None, False, {}))
            if r.startswith(OWNER_REF) and q.get("by") == "owner":
                owners.add(r)
                continue
            for t in queued_by(q):
                nxt |= {x for x in ((tmap.get(t) or {}).get("refs") or []) if is_request_ref(x)}
        if not nxt - seen:
            break
        frontier = nxt
    files = [str(by_ref[r][0]) for r in sorted(owners) if by_ref.get(r, (None, False))[1]]
    return sorted(owners), files


def lineage(root: Path, ref0: str, T) -> dict:
    """{refs, turns, members, files: [(ref, file, is_open)]} of the task whose owner request is ref0."""
    reqs = _requests(root, T)
    all_turns = list(T.turns(root, 4000))
    cur = T.cur_of(root)
    if cur.get("turn_id") and cur.get("status") in ("PLANNED", "RUNNING"):
        all_turns.append({"turn_id": cur["turn_id"], "member": cur.get("member"), "refs": cur.get("refs") or []})
    refs, tids, members = {ref0}, set(), set()
    plan = _plan_mod()
    walls = []
    try:
        import pil
        for _ch, f, w in pil.iter_walls(root):
            h = (w.get("history") or [{}])[0] if isinstance(w, dict) else {}
            if isinstance(h, dict) and h.get("turn"):
                walls.append((str(f.relative_to(root)), h["turn"]))
    except Exception:      # noqa: BLE001
        pass
    while True:
        n = (len(refs), len(tids), len(members))
        for t in all_turns:
            tr = set(t.get("refs") or [])
            # a turn given this task's requests belongs to it; a turn given only this task's walls too (one that also
            # had other work is left alone: its other work must not be lost)
            if tr & {r for r in refs if is_request_ref(r)} or (tr and tr <= refs):
                tids.add(t["turn_id"])
            if t.get("turn_id") in tids and t.get("member"):
                members.add(t["member"])
        for rel, wt in walls:
            if wt in tids:
                refs.add(rel)
        for ref, _f, _o, q in reqs:
            if ref in refs and q.get("turn_id"):
                tids.add(q["turn_id"])          # the turn that answered it (records from before turns kept refs)
            if queued_by(q) & tids:
                refs.add(ref)
        for m in list(members):              # a plan this task made: its parts' members belong to it too
            rec = plan.load(root, m) if plan else None
            if rec and rec.get("status") in ("parts", "join"):
                for p in rec.get("parts", []):
                    if p.get("member"):
                        members.add(p["member"])
        if (len(refs), len(tids), len(members)) == n:
            break
    files = [(ref, f, o) for ref, f, o, _q in reqs if ref in refs]
    # turns of it that also answered another of your requests: that request keeps its handoff (it is still open)
    others = {r for t in all_turns if t.get("turn_id") in tids for r in (t.get("refs") or [])
              if isinstance(r, str) and r.startswith(OWNER_REF) and r not in refs}
    shared = {t.get("member") for t in all_turns if t.get("turn_id") in tids
              and set(t.get("refs") or []) & others}
    return {"refs": sorted(refs), "turns": sorted(tids), "members": sorted(members), "files": files,
            "shared_with": sorted(Path(r).stem for r in others), "shared_members": sorted(m for m in shared if m)}


def _plan_mod():
    try:
        import plan_gate
        return plan_gate
    except Exception:      # noqa: BLE001
        return None


# ------------------------------------------------------------------ abandon / resume
def _aside_dir(root: Path, rid: str) -> Path:
    d = slotmod.state_dir(root) / "abandoned" / re.sub(r"[^A-Za-z0-9_.-]", "_", rid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ts(s) -> float:
    try:
        return float(calendar.timegm(time.strptime(str(s)[:19].replace("_", "T"), "%Y-%m-%dT%H:%M:%S")))
    except (ValueError, TypeError):
        return 0.0


def _plan_of_it(root: Path, m: str, pr: dict, tids: set, T) -> bool:
    """This member's plan was made by this task: applied (or its next step queued) during one of its turns."""
    wins = [(_ts(t.get("started_at")), _ts(t.get("ended_at")) or time.time()) for t in T.turns(root, 4000)
            if t.get("member") == m and t.get("turn_id") in tids]
    cur = T.cur_of(root)
    if cur.get("member") == m and cur.get("turn_id") in tids:
        wins.append((_ts(cur.get("started_at")), time.time()))
    at = _ts(pr.get("applied_at") or pr.get("at"))
    if at:
        return any(a - 5 <= at <= b + 120 for a, b in wins)
    return _last_writer_is(root, m, tids, T)


def _last_writer_is(root: Path, member: str, tids: set, T) -> bool:
    """This task's turns were the last turns of this member (no other turn of it ran after them)."""
    mine = [t for t in T.turns(root, 4000) if t.get("member") == member]
    cur = T.cur_of(root)
    if cur.get("member") == member and cur.get("status") in ("PLANNED", "RUNNING"):
        mine.append({"turn_id": cur.get("turn_id"), "started_at": cur.get("started_at")})
    if not mine:
        return False
    last = max(mine, key=lambda t: _ts(t.get("ended_at") or t.get("started_at")))
    return last.get("turn_id") in tids


def abandon_task(root: Path, rid: str, reason: str, T) -> dict:
    """See the module docstring. T is the turtle module (its file helpers). Idempotent: abandoning again re-closes
    anything the task's turns queued since."""
    hit = find_request(root, rid, T)
    if not hit:
        raise LookupError(f"no task {rid!r} (organism turtle app-state lists the ids)")
    ref0, f0, _open0, q0 = hit
    rid = f0.stem
    lin = lineage(root, ref0, T)
    tids = set(lin["turns"])
    now = oc.utc_now()
    reason = " ".join(str(reason or "").split())[:300] or "you abandoned it"
    store = load(root)
    rec = store["tasks"].get(rid) if not (store["tasks"].get(rid) or {}).get("resumed_at") else None
    rec = rec or {"at": now, "reason": reason, "asked": (q0.get("why") or q0.get("task") or "")[:300], "closed": [],
                  "plans": {}, "set_aside": [], "pictures": []}
    out = {"id": rid, "stopped": None, "closed": [], "plans": [], "set_aside": [], "pictures": [],
           "shared_with": lin["shared_with"]}
    # 2. a running turn of it stops (the same stop as Stop; review C18: bound to that turn only)
    cur = T.cur_of(root)
    if cur.get("status") in ("PLANNED", "RUNNING") and (cur.get("turn_id") in tids
                                                        or set(cur.get("refs") or []) & set(lin["refs"])):
        tids.add(cur["turn_id"])
        ctl = T.control(root)
        ctl["abandon_turn"] = cur["turn_id"]      # turtle.py watch: "abandoned by you", ends in seconds, no handoff
        T.save_control(root, ctl)
        out["stopped"] = cur["turn_id"]
    # 3a. its open requests close (moved to done with the reason; resume-task moves them back)
    for ref, f, is_open in lin["files"]:
        if not is_open or not f.is_file():
            continue
        q = T.rj(f, {})
        q.pop("waiting_on", None)
        q.update(outcome="abandoned", reason=reason, abandoned_at=now, ended_at=q.get("ended_at") or now)
        dst = f.parent / "done" / f.name
        try:
            T.wj(f, q)
            T.tree_move(f, dst)
        except OSError:
            continue
        rec["closed"].append({"ref": ref, "file": str(dst)})
        out["closed"].append(ref)
    if not any(c["ref"] == ref0 for c in rec["closed"]) and f0.parent.name == "done":
        q = T.rj(f0, {})       # already ended (failed, stopped, cut off): marked abandoned so nothing picks it up
        if q.get("outcome") != "abandoned":
            q.update(prior_outcome=q.get("outcome"), prior_reason=q.get("reason"), outcome="abandoned", reason=reason,
                     abandoned_at=now)
            T.wj(f0, q)
            rec["closed"].append({"ref": ref0, "file": str(f0), "was_done": True})
    # 3b. its plans: dropped (status abandoned, queued next step removed); the record keeps them for resume-task
    plan = _plan_mod()
    for m in lin["members"]:
        if not plan:
            break
        with plan.locked(root):
            pr = plan.load(root, m)
            if not pr or pr.get("status") == "abandoned" or not (pr.get("status") in ("parts", "join")
                                                                  or pr.get("pending")) \
                    or not _plan_of_it(root, m, pr, tids, T):
                continue
            rec["plans"][m] = pr
            pr = {**pr, "status": "abandoned", "abandoned_at": now, "abandoned_task": rid}
            pr.pop("pending", None)
            for p in pr.get("parts", []):
                if p.get("status") in ("open", "retry"):
                    p["status"] = "abandoned"
            plan.save(root, m, pr)
        out["plans"].append(m)
    # 3c. its pictures still waiting
    try:
        im = T._imagemod()
        ic = T.rj(T.sdir(root) / "image_current.json", {})
        for jf, j in im.jobs(root):
            mine = rid in (j.get("for_requests") or []) or tid(j.get("turn")) in tids
            if mine and j.get("status") == "RUNNING" and ic.get("status") == "RUNNING" and ic.get("turn_id") \
                    and str(ic.get("job") or "").endswith(jf.name):
                ctl = T.control(root)                # being made now: stopped like Stop (its follow-up is gated)
                ctl["stop_turn"] = ic["turn_id"]
                T.save_control(root, ctl)
                out["pictures"].append(str(jf))
                continue
            if mine and j.get("status") == "PENDING":
                j["status"] = "FAILED"
                j["result"] = {**(j.get("result") or {}), "stopped": True, "error": "the task was abandoned"}
                im.save_job(jf, j)
                rec["pictures"].append(str(jf))
                out["pictures"].append(str(jf))
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    # 3d. no recovery turn for a member whose last turn was this task's
    st = T.rj(T.sdir(root) / "stats.json", {})
    for m, ms in (st.get("members") or {}).items():
        if m in lin["members"] and ms.get("needs_recovery") and _last_writer_is(root, m, tids, T):
            ms["needs_recovery"] = False
    if st:
        T.wj(T.sdir(root) / "stats.json", st)
    # 4. what a later session reads and resumes from: set aside when this task wrote it last
    import reg
    r = reg.load(root)
    aside = _aside_dir(root, rid)
    n_aside = len(rec["set_aside"])
    for m in lin["members"]:
        try:
            mem = reg.must_get(r, m)
        except (Exception, SystemExit):      # noqa: BLE001 -- a retired part member
            continue
        if not _last_writer_is(root, m, tids, T) or m in lin["shared_members"]:
            continue
        sw = reg.member_dir(root, mem) / ".swarms"
        ho = sw / "HANDOFF.md"
        if ho.is_file() and not ho.is_symlink():
            keep = aside / f"{m}.HANDOFF.{n_aside}.md"
            n_aside += 1
            shutil.copy2(ho, keep)
            ho.unlink()
            rec["set_aside"].append({"member": m, "what": "HANDOFF.md", "from": str(ho), "kept": str(keep)})
            out["set_aside"].append(f"{m}: HANDOFF.md")
        sj = sw / "state.json"
        s = T.rj(sj, {}) if sj.is_file() and not sj.is_symlink() else {}
        if s.get("active_loops"):
            keep = aside / f"{m}.active_loops.{n_aside}.json"
            n_aside += 1
            keep.write_text(json.dumps(s["active_loops"], indent=1) + "\n")
            s["active_loops"] = []
            T.wj(sj, s)
            rec["set_aside"].append({"member": m, "what": "active_loops", "from": str(sj), "kept": str(keep)})
            out["set_aside"].append(f"{m}: active_loops")
    # 5. the record: the gates read it
    rec.update(refs=sorted(set(rec.get("refs") or []) | set(lin["refs"])),
               turns=sorted(set(rec.get("turns") or []) | tids),
               members=sorted(set(rec.get("members") or []) | set(lin["members"])), reason=reason, by="owner")
    store["tasks"][rid] = rec
    save(root, store)
    try:
        T.events.emit(root, "task_abandoned", by="owner", request=rid, turns=len(tids), why=reason[:200])
    except Exception:      # noqa: BLE001
        pass
    T.kick(root)
    return out


def after_turn(root: Path, tid_: str, T) -> None:
    """A turn of an abandoned task has ended (it was running when abandoned): abandon its task again, so whatever it
    queued, planned or wrote while being stopped is closed and set aside too."""
    for rid, rec in active(root).items():
        if tid_ in (rec.get("turns") or []):
            abandon_task(root, rid, rec.get("reason") or "", T)


def sweep(root: Path, T) -> list[str]:
    """Close every open request an abandoned task's turns queued after it was abandoned (the turn that was running
    then may queue a step as it is stopped). Called when such a turn ends and when the loop starts. resume-task
    reopens them with the rest."""
    g = gate(root)
    if not g:
        return []
    store = load(root)
    closed = []
    for ref, f, is_open, q in _requests(root, T):
        if not is_open or not g.request(ref, q):
            continue
        owner_rid = next((k for k, v in store["tasks"].items() if not v.get("resumed_at") and
                          (ref in (v.get("refs") or []) or queued_by(q) & set(v.get("turns") or []))), None)
        if not owner_rid:
            continue
        rec = store["tasks"][owner_rid]
        q.pop("waiting_on", None)
        q.update(outcome="abandoned", reason=rec.get("reason"), abandoned_at=oc.utc_now())
        dst = f.parent / "done" / f.name
        try:
            T.wj(f, q)
            T.tree_move(f, dst)
        except OSError:
            continue
        rec.setdefault("closed", []).append({"ref": ref, "file": str(dst)})
        rec["refs"] = sorted(set(rec.get("refs") or []) | {ref})
        closed.append(ref)
    if closed:
        save(root, store)
    return closed


def resume_task(root: Path, rid: str, T) -> dict:
    """Undo abandon_task, by the owner only: reopen what it closed, restore its plan and set-aside files (never over a
    newer one: then the old copy is put next to it), lift the gates."""
    rid = Path(str(rid)).stem
    store = load(root)
    rec = store["tasks"].get(rid)
    if not isinstance(rec, dict) or rec.get("resumed_at"):
        raise LookupError(f"task {rid!r} is not abandoned")
    out = {"id": rid, "reopened": [], "plans": [], "restored": [], "kept_next_to": []}
    for c in rec.get("closed") or []:
        f = Path(c["file"])
        q = T.rj(f, {}) if f.is_file() and not f.is_symlink() else {}
        if not q:
            continue
        for k in ("abandoned_at",):
            q.pop(k, None)
        if c.get("was_done"):         # it had ended before: back to how it ended
            q["outcome"] = q.pop("prior_outcome", None)
            q["reason"] = q.pop("prior_reason", None)
            T.wj(f, q)
            continue
        dst = f.parent.parent / f.name
        try:
            T.tree_move(f, dst)
        except OSError:
            continue                   # left closed (still abandoned) rather than half-reopened
        for k in ("outcome", "reason", "ended_at"):
            q.pop(k, None)
        T.wj(dst, q)
        out["reopened"].append(c["ref"])
    plan = _plan_mod()
    for m, pr in (rec.get("plans") or {}).items():
        if not plan:
            break
        with plan.locked(root):
            now = plan.load(root, m) or {}
            if now.get("status") in (None, "abandoned", "done") or not now:
                plan.save(root, m, pr)
                out["plans"].append(m)
    newest = {}
    for a in rec.get("set_aside") or []:         # a handoff set aside twice: the newer copy is the one to restore
        if a["what"] == "HANDOFF.md":
            newest[a["member"]] = a
    for a in rec.get("set_aside") or []:
        if a["what"] == "HANDOFF.md" and newest.get(a["member"]) is not a:
            continue
        src, keep = Path(a["from"]), Path(a["kept"])
        if not keep.is_file():
            continue
        if a["what"] == "HANDOFF.md":
            if not src.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(keep, src)
                out["restored"].append(f"{a['member']}: HANDOFF.md")
            else:      # a newer HANDOFF.md was written since: the old one goes next to it, the newer one stays
                nxt = src.with_name(f"HANDOFF.before-abandon-{rid[:24]}.md")
                shutil.copy2(keep, nxt)
                out["kept_next_to"].append(str(nxt))
        elif a["what"] == "active_loops":
            s = T.rj(src, {}) if src.is_file() else {}
            old = json.loads(keep.read_text() or "[]")
            have = {lp.get("id") for lp in s.get("active_loops") or [] if isinstance(lp, dict)}
            s["active_loops"] = list(s.get("active_loops") or []) + [lp for lp in old if isinstance(lp, dict)
                                                                    and lp.get("id") not in have]
            T.wj(src, s)
            out["restored"].append(f"{a['member']}: active_loops")
    rec["resumed_at"] = oc.utc_now()
    store["tasks"][rid] = rec
    save(root, store)
    try:
        T.events.emit(root, "task_resumed", by="owner", request=rid)
    except Exception:      # noqa: BLE001
        pass
    T.kick(root)
    return out


# ------------------------------------------------------------------ "stop working on X" in plain words
STOP_RX = re.compile(
    r"^\s*(?:please\s+|ok(?:ay)?[,\s]+|hey[,\s]+)?(?:"
    r"(?:stop|quit)(?:\s+(?:working\s+on|doing|trying\s+to\s+finish|finishing|with))?"
    r"|(?:don['\u2019]?t|do\s+not|never)\s+(?:finish|continue(?:\s+with)?|resume|keep\s+working\s+on|work\s+on|go\s+back\s+to"
    r"|bother\s+with)"
    r"|(?:no\s+need\s+to|you\s+don['\u2019]?t\s+need\s+to)\s+(?:finish|continue)"
    r"|abandon|give\s+up\s+on|forget\s+about|never\s*mind(?:\s+about)?)"
    r"\s+(?P<what>.+?)[\s.!]*$", re.I | re.S)
THAT_RX = re.compile(r"^(?:it|that|this|the\s+(?:current|last|old|previous)\s+(?:task|one|thing|job)|the\s+(?:task|job)"
                     r"|what\s+you(?:'re|\s+are)\s+doing)$", re.I)
STOPWORDS = set("a an the to of for and or on in at with my me it that this please task job work working any some "
                "from about".split())


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in STOPWORDS and len(w) > 1}


def match(rows: list[dict], text: str) -> dict:
    """{phrase: bool, match: row|None, candidates: [...]}. rows = the request feed (newest first). A match needs the
    stop phrase AND exactly one clear task: the words overlap best with one open or recent task, well ahead of the
    next. "stop working on that/it" means the task working now (or the newest unfinished one)."""
    m = STOP_RX.match(text or "")
    if not m:
        return {"phrase": False, "match": None, "candidates": []}
    what = m.group("what").strip().strip("\"'“”‘’")
    live = [r for r in rows if r.get("state") in ("working", "waiting", "failed", "stopped")]
    if THAT_RX.match(what):
        pick = next((r for r in live if r.get("state") == "working"), None) or (live[0] if live else None)
        return {"phrase": True, "match": pick, "candidates": [pick] if pick else []}
    ww = _words(what)
    scored = []
    for r in live:
        rw = _words(r.get("asked") or "")
        if ww and rw:
            s = len(ww & rw) / len(ww | rw)
            cover = len(ww & rw) / len(ww)
            scored.append((max(s, cover * 0.8), r))
    scored.sort(key=lambda x: -x[0])
    if scored and scored[0][0] >= 0.34 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.15):
        return {"phrase": True, "match": scored[0][1], "candidates": [r for _s, r in scored[:3]]}
    return {"phrase": True, "match": None, "candidates": [r for s, r in scored[:3] if s > 0]}
