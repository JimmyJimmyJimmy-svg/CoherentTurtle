"""activity.py — what the Turtle is doing, in the person's words (0.1.8-test.5, owner 2026-12-23).

One source for the panel headline, the Watch window title, the feed and the notifications: none of them may show
internal names ("root", "member", "wall", a member id) or a bare count ("a message from root (+1 more)"). The line
names the actual work: the person's own task, or the step of the plan it serves.

describe(root, member, items) -> {"kind", "line", "what", "task", "step", "steps", "items"}
  items: what the turn was picked for, as sense.candidates records them: {"kind", "text", "ref", "src"}.
  kind: task | continue | planning | plan_step | plan_join | plan_result | message | answer | recover | scheduled |
        review | followup | work
  line: one sentence for the panel and notifications ("Step 2 of 3: write the spending table").
  task: the person's own words of the task this serves, when known.
  items: every reason in the same plain words, best first (the panel lists them under "N more").
plan_progress(root, member) -> {"steps", "done", "next", "line"} for a task that runs as a plan, or None.
Stdlib only; never raises (a label must not stop the loop).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
for _p in (KIT / "lib", KIT / "core" / "registry", Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

MAX = 110      # one line in the panel; the full words stay in the request/feed
KINDS = ("task", "continue", "plan_step", "plan_join", "plan_result", "message", "answer", "recover", "scheduled",
         "review", "followup", "work")
# words that must never reach the surface on their own (tests/runtime/test_activity_018.py checks every state)
INTERNAL = re.compile(r"\b(root|sub-?roots?|members?|walls?|handoffs?|seed|speciat\w*)\b", re.I)


def _rj(p: Path) -> dict:
    try:
        if p.is_symlink() or not p.is_file():
            return {}
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def clean(s, n: int = MAX) -> str:
    """One line: control characters out, spaces folded, cut at a word with an ellipsis."""
    t = " ".join("".join(ch if ch.isprintable() else " " for ch in str(s or "")).split())
    if len(t) <= n:
        return t
    cut = t[:n - 1].rsplit(" ", 1)[0] if " " in t[:n - 1] else t[:n - 1]
    return cut.rstrip(",;:. ") + "…"


def _lower_first(s: str) -> str:
    return s[:1].lower() + s[1:] if s[:2] != s[:2].upper() else s


def _plan_of(root: Path, mid: str):
    try:
        import plan_gate
        return plan_gate
    except Exception:      # noqa: BLE001
        return None


def _step(root: Path, mid: str) -> dict | None:
    """{planner, step, steps, what, name} when `mid` runs a step of a plan."""
    pg = _plan_of(root, mid)
    try:
        own = pg.owner_of(root, mid) if pg else None
    except Exception:      # noqa: BLE001
        own = None
    if not own:
        return None
    planner, rec, part = own
    parts = [p for p in (rec.get("parts") or []) if isinstance(p, dict)]
    i = next((k for k, p in enumerate(parts) if p.get("member") == mid), 0)
    name = _plain(str(part.get("name") or "").replace("-", " ").replace("_", " "))
    what = _plain(str(part.get("task") or ""))
    return {"planner": planner, "step": i + 1, "steps": len(parts), "name": name, "what": what or name}


def _plain(t: str) -> str:
    """A planner's words for a step, or "" when they would show internal names (then the step shows by number)."""
    return "" if INTERNAL.search(t) else t


def _words_of_request(q: dict) -> str:
    w = q.get("why") if q.get("kind") in ("owner_input", "owner_loop") else \
        re.sub(r"^[A-Za-z0-9_.-]+ — ", "", str(q.get("why") or "").split("; ")[0])
    return str(w or q.get("task") or "").strip()


def task_words(root: Path, mid: str | None, refs: list | None = None) -> str | None:
    """The person's words of the open task this member serves when the turn's own reason does not carry them (a step,
    a check, a continuation note). In order: for a step of a plan (or its join), the planner's task that waits on its
    steps; a task of this member that was cut off and continues; the member's newest open task. (The turn's headline
    task, when it is one of yours, wins over all of these: _describe.)"""
    try:
        import sense
        files = sorted(sense.owner_requests_dir(root).glob("*.json"))
    except Exception:      # noqa: BLE001
        return None
    st = _step(root, mid) if mid else None
    planner = st["planner"] if st else mid
    newest = waits = cont = None
    for f in files:
        q = _rj(f)
        if q.get("by") != "owner" or q.get("kind") == "owner_loop" or q.get("member") not in (mid, planner):
            continue
        w = _words_of_request(q)
        if not w:
            continue
        if q.get("member") == planner and q.get("waiting_on") == "continue" and q.get("continue_kind") == "parts":
            waits = w      # the task that runs as this plan
        elif q.get("member") == mid and q.get("waiting_on") == "continue":
            cont = w       # cut off (length / context): its continuation note is this turn's work
        if q.get("member") in (mid, planner):
            newest = w
    return waits or cont or newest or None


def _binder(root: Path, mid: str) -> str:
    try:
        import reg
        m = reg.get(reg.load(root), mid) or {}
        b = str(m.get("binder") or "")
        return "" if "REPLACE ME" in b else b      # organism init's placeholder purpose is not a description
    except Exception:      # noqa: BLE001
        return ""


def _known(root: Path, mid) -> bool:
    try:
        import reg
        return isinstance(mid, str) and bool(reg.get(reg.load(root), mid))
    except Exception:      # noqa: BLE001
        return False


def _wall_title(w: dict) -> str:
    pl = w.get("payload") if isinstance(w.get("payload"), dict) else {}
    for k in ("summary", "title", "subject", "what", "task", "message", "text"):
        v = pl.get(k) if isinstance(pl.get(k), str) else w.get(k) if isinstance(w.get(k), str) else None
        if v and v.strip():
            return v
    t = str(w.get("type") or "").replace("_", " ").replace("-", " ").strip().lower()
    return t


def _step_label(st: dict) -> str:
    what = st["what"] or st["name"]
    return f"step {st['step']} of {st['steps']}" + (f" ({clean(what, 60)})" if what else "")


def one(root: Path, mid: str, it: dict, task: str | None) -> tuple:
    """(kind, line, what) for one reason a turn was picked. line: what is happening now ("Step 2 of 3: ...");
    what: the same work as a name, for "Done: <what>" and notifications."""
    kind, text, ref, src = it.get("kind"), str(it.get("text") or ""), it.get("ref"), it.get("src")
    st = _step(root, mid)
    about = f" about: {clean(task, 80)}" if task else ""
    q = {}
    if isinstance(ref, str) and kind in ("owner", "request", "notice", "scheduled"):
        try:
            import sense
            q = _rj(sense.ref_file(root, ref)) if sense.is_request_ref(ref) else {}
        except Exception:      # noqa: BLE001
            q = {}
    if kind in ("owner", "scheduled") and q.get("by") == "owner":
        full = _words_of_request(q) or text
        w = clean(full)
        if kind == "scheduled" or q.get("kind") == "owner_loop":
            return "scheduled", "Scheduled task: " + w, w, full
        if q.get("waiting_on") == "continue" or q.get("continuations"):
            return "continue", "Continuing your task: " + w, w, full
        return "task", "Working on your task: " + w, w, full
    if kind == "request" and q.get("kind") == "again" and q.get("resume_after_yes") and isinstance(ref, str):
        # owner 0.2.4-test.2: the run after a yes showed "Working on: Do what the owner asks ..." (the member's
        # charter) and then plain resting. Name the approved work, from Turtle's private resume records (the request
        # file is task-writable)
        w = ""
        try:
            if str(KIT / "core" / "browser_own") not in sys.path:
                sys.path.insert(0, str(KIT / "core" / "browser_own"))
            import own as _own
            rs = (_own.state(root).get("resume") or {}).values()
            name = Path(ref).name
            ws = sorted((r for r in rs if isinstance(r, dict) and r.get("req") == name and r.get("member") == mid),
                        key=lambda r: -float(r.get("at") or 0))
            r0 = ws[0] if ws else {}
            w = clean(re.sub(r"^do a batch job: ", "", str(r0.get("what") or "")), 90) \
                if r0.get("kind") == "batch" else ("a change in One" if r0.get("kind") == "one" else "")
            if INTERNAL.search(w):
                w = ""
        except Exception:      # noqa: BLE001 -- the plain line below
            w = ""
        line = "Carrying out what you approved" + (f": {w}" if w else "")
        return "task", line, ("What you approved: " + w) if w else "What you approved"
    if kind == "owner":       # an owner wall (message or answer)
        if "answer" in text:
            return "answer", "Reading your answer" + about, "Your answer" + about
        return "message", "Reading your message" + about, "Your message" + about
    if q.get("plan_join"):
        pg = _plan_of(root, mid)
        rec = (pg.load(root, mid) if pg else None) or {}
        n = len(rec.get("parts") or [])
        steps = f"the {n} steps" if n > 1 else "the steps"
        return "plan_join", f"Checking {steps}' results and putting them together", \
            f"Putting {steps} together" + (f": {clean(task, 80)}" if task else "")
    if st and kind in ("inbox", "request", "recover", "notice") and (kind != "inbox" or src in (None, st["planner"])):
        w = clean(st["what"] or st["name"], 90)
        lead = f"Step {st['step']} of {st['steps']}" + (f": {w}" if w else "")
        if q.get("continuation") or kind == "recover":
            return "plan_step", lead + " (continuing)", lead
        return "plan_step", lead, lead
    if kind in ("inbox", "reports"):
        sst = _step(root, src) if src else None
        if sst and sst["planner"] == mid:
            return "plan_result", f"Checking the result of {_step_label(sst)}", f"Check of {_step_label(sst)}"
        w = _rj(root / ref) if isinstance(ref, str) and ref.startswith("walls/") else {}
        if str(w.get("type") or "").upper() == "SEED":     # a new part of the work starting (not part of a plan)
            pl = w.get("payload") if isinstance(w.get("payload"), dict) else {}
            b = clean(pl.get("binder") or _binder(root, mid), 90)
            if b and not INTERNAL.search(b):
                return "work", "Starting new work: " + b, b
            return "work", "Starting new work" + (f" for your task: {clean(task, 80)}" if task else ""), \
                clean(task, 80) if task else "New work"
        title = clean(_wall_title(w), 80) if _known(root, src) else ""
        if INTERNAL.search(title):
            title = ""
        title = f"\u201c{title}\u201d" if title else ""        # quoted: these are a session's own words
        if kind == "reports":
            return "plan_result", "Reading a progress report" + (f": {title}" if title else about), \
                "Progress report" + (f": {title}" if title else about)
        return "message", "Reading a note" + (f": {title}" if title else about), \
            "Note" + (f": {title}" if title else about)
    if kind == "recover":
        return "recover", "Picking up where the last session stopped" + (f": {clean(task, 80)}" if task else ""), \
            clean(task, 80) if task else "Unfinished work from the last session"
    if kind == "loop_due":
        return "followup", "Following up on an earlier step" + (f" of: {clean(task, 80)}" if task else ""), \
            "Follow-up" + (f": {clean(task, 80)}" if task else " on an earlier step")
    if kind == "root_plan":
        m = re.search(r"\d+", text)
        n = int(m.group()) if m else 0
        res = f"the last {n} results" if n > 1 else "the last result"
        return "review", f"Reviewing {res} and deciding what comes next", "Review of " + res
    if q.get("continuation"):
        if task:
            return "continue", "Continuing your task: " + clean(task), clean(task)
        return "continue", "Continuing the work", "More work on the same step"
    if task:
        return "work", "Working on your task: " + clean(task), clean(task)
    b = clean(_binder(root, mid), 90)
    if b and not INTERNAL.search(b):
        return "work", "Working on: " + b, b
    return "work", "Working on the next step", "The next step"


ORDER = {"answer": 0, "task": 1, "continue": 2, "plan_join": 3, "plan_step": 4, "plan_result": 5, "scheduled": 6,
         "recover": 7, "message": 8, "review": 9, "followup": 10, "work": 11}


def describe(root: Path, mid: str | None, items: list[dict] | None) -> dict:
    """The turn's activity (see the module doc). Never raises."""
    try:
        return _describe(Path(root), mid or "", items or [])
    except Exception:      # noqa: BLE001
        return {"kind": "work", "line": "Working on the next step", "what": "The next step", "task": None,
                "step": None, "steps": None, "items": []}


def _describe(root: Path, mid: str, items: list[dict]) -> dict:
    task = task_words(root, mid)
    rows = [one(root, mid, it, task) for it in items if isinstance(it, dict)] or [one(root, mid, {}, task)]
    rows = [tuple(r) + (None,) * (4 - len(r)) for r in rows]      # (kind, line, what, your words when it is your task)
    seen, uniq = set(), []
    for r in sorted(rows, key=lambda r: ORDER.get(r[0], 99)):
        if r[1] not in seen:
            seen.add(r[1])
            uniq.append(r)
    kind, line, what, own = uniq[0]
    task = (own.strip() or task) if own else task      # the headline's own task is the one this turn serves
    st = _step(root, mid)
    out = {"kind": kind, "line": line, "what": what, "task": clean(task, 400) if task else None,
           "step": st["step"] if st else None, "steps": st["steps"] if st else None,
           "items": [r[1] for r in uniq[1:]]}
    if task and kind in ("plan_step", "plan_result", "plan_join", "review", "message", "followup"):
        out["items"].insert(0, "For your task: " + clean(task))
    if task and kind in ("task", "continue", "scheduled"):
        out["again"] = task[:4000]        # Try Again sends your own words in full (never a step's label)
    return out


def again(rec: dict | None, fallback: str | None) -> str | None:
    """What Try Again may send for a recorded turn: your own task's words; None for a step, a check or a note;
    the old words for records made before 0.1.8-test.5."""
    a = (rec or {}).get("activity") if isinstance(rec, dict) else None
    if isinstance(a, dict) and a.get("line"):
        return a.get("again") or None
    return fallback


def live(root: Path, mid: str | None, act: dict | None) -> dict | None:
    """The running turn's activity, with "Planning: splitting your task into N steps" while its session has written
    a plan into its HANDOFF.md that the harness has not applied yet (lib/plan_gate.py parses it at the session's end).
    Never raises; reads one small file."""
    try:
        if not isinstance(act, dict) or act.get("kind") not in ("task", "continue", "work") or not mid:
            return act
        import reg
        m = reg.get(reg.load(root), mid)
        if not m:
            return act
        f = reg.member_dir(root, m) / ".swarms" / "HANDOFF.md"
        if f.is_symlink() or not f.is_file() or f.stat().st_size > 200_000:
            return act
        pg = _plan_of(root, mid)
        plan = pg.parse(f.read_text(errors="replace")) if pg else None
        if not plan or plan.get("kind") != "parts" or not plan.get("parts"):
            return act
        rec = pg.load(root, mid) or {}
        if rec.get("hash") == plan.get("hash") or rec.get("status") in ("parts", "join"):
            return act         # already applied: the steps say what happens next
        n = len(plan["parts"])
        names = [_plain(clean(p.get("task") or p.get("name"), 80)) for p in plan["parts"] if isinstance(p, dict)]
        if n < 2:
            return act         # one part is not a split (plan_gate refuses it too)
        return {**act, "kind": "planning", "line": f"Planning: splitting your task into {n} steps",
                "items": [f"Step {i + 1}: {x}" for i, x in enumerate(names) if x] + list(act.get("items") or [])}
    except Exception:      # noqa: BLE001
        return act


def label(rec: dict | None, fallback: str | None = None) -> tuple[str | None, str | None]:
    """(line, what) of a recorded turn or state, or the fallback for records made before 0.1.8-test.5."""
    a = (rec or {}).get("activity") if isinstance(rec, dict) else None
    if isinstance(a, dict) and a.get("line"):
        return str(a["line"]), str(a.get("what") or a["line"])
    return fallback, fallback


def plan_progress(root: Path, mid: str | None) -> dict | None:
    """A task that runs as a plan: how far its steps are ("Split into 3 steps: 1 done; next: step 2 (...)")."""
    try:
        return _plan_progress(root, mid)
    except Exception:      # noqa: BLE001 -- the feed never fails over a label (a bad plan file)
        return None


def _plan_progress(root: Path, mid: str | None) -> dict | None:
    pg = _plan_of(root, mid or "")
    try:
        rec = (pg.load(root, mid) if pg and mid else None) or {}
    except Exception:      # noqa: BLE001
        return None
    if not isinstance(rec, dict):
        return None
    parts = [p for p in (rec.get("parts") or []) if isinstance(p, dict)]
    if rec.get("status") not in ("parts", "join") or not parts:
        return None
    n = len(parts)
    done = sum(1 for p in parts if p.get("status") == "done")
    failed = sum(1 for p in parts if p.get("status") == "failed")
    if rec.get("status") == "join":
        line = f"All {n} steps have ended" + (f" ({failed} did not pass its check)" if failed else "") + \
               ": putting them together next"
        return {"steps": n, "done": done, "next": None, "line": line}
    nxt = next(((i, p) for i, p in enumerate(parts) if p.get("status") in ("open", "retry")), None)
    line = f"Split into {n} steps" + (f": {done} done" if done else "")
    if nxt:
        w = _plain(clean(nxt[1].get("task") or str(nxt[1].get("name") or "").replace("-", " "), 70))
        line += f"; next: step {nxt[0] + 1}" + (f" ({w})" if w else "")
    return {"steps": n, "done": done, "next": nxt[0] + 1 if nxt else None, "line": line}
