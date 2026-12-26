#!/usr/bin/env python3
"""plan_gate.py — the harness holds a job's plan (0.1.7 A2; canon SW-11: a rule that must hold is a gate, not text).

A session writes its plan into its own .swarms/HANDOFF.md under the heading `## Plan` (paths from the organism folder):

    ## Plan
    One session: <why it fits>

or, when the job does not fit one session of this model:

    ## Plan
    Shared core: snake/API.md              (files the planner writes itself before it ends; frozen for the parts)
    - logic: owns snake/logic.js, snake/tests/**; the rules and their tests; check node snake/tests/logic.test.js
    - ui: owns snake/index.html, snake/game.js; the page and the game loop; check node --check snake/game.js

A part line is `- <name>: owns <files>; <what to build>; check <command>`: only a line with an `owns` field is a part
(so Done / Next / Open bullets are never parts), and the check is the rest of the line (it may hold ';' or '|'), or the
text inside backticks after `check`. Code fences are ignored. A `## Plan` with neither form is no plan.

At the end of every session (core/water/run_session.py, both run modes) the harness:
  1. reads that section and checks it (`validate`): 2-5 parts, names usable as member ids, each part owns files and has
     a check and a task, owns disjoint from each other, from the shared core and from other members (registry rules),
     the children/depth bounds; and MEASURES each part (`measure`: tokens of the files it reads + an allowance for the
     files it writes; the model's own estimate is never used) against one session's working room on this model (the
     room up to the wrap mark, context_budget.session_marks). A part too big goes back to be split, unless it is a
     single file (the smallest unit: it is read in parts). A parts plan whose whole job fits one session is refused too
     (canon SA-2: splitting is a marginal test, never a default);
  2. an invalid plan gets one retry with the validator's exact words; a second refusal = fallback: the work goes on
     as one session from HANDOFF.md. Either way the next session is queued (`pending` for the Turtle, which keeps the
     owner's request open; started directly by the organism);
  3. a valid plan: one member per part (`organism speciate subroot`; a part name the planner used before is reopened),
     each in its own fresh session; the Turtle runs them one at a time, the organism in parallel; nothing else differs;
  4. a part's session that ended: the harness runs the part's check (own process group, timeout): passed = done;
     failed = the part runs again with the output (at most 2 more times), then failed. A stopped session is not
     judged (run_session skips the gate: an app update or a service stop looks the same); open parts with no session
     end for STALE_H hours end failed and the planner gets the join. A part that made its own plan is checked only after its own join. When every part ended, the planner gets
     the join (its prompt lists the results); after the join the parts are retired (their slots free again);
  5. while parts are open the planner may not write their files: OpenCode refuses edit/write there (open_config.py);
     in Turtle mode (one session at a time) writes by other means are found at the end of the session and recorded.

State: .organism/run/plans/<member>.json (read-modify-write under a lock). Keyed on the model's context budget,
never the run mode. CLI: plan_gate.py show <member> | check <member> (validate HANDOFF's plan now, verdict as JSON).
"""
from __future__ import annotations

import contextlib
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
sys.path[:0] = [str(HERE), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)

MAX_PARTS = 5            # seeding bounds: at most 5 children per member
PART_SHARE = 0.60        # one session's working room = the room up to its wrap mark (context_budget.session_marks)
CHARS_PER_TOKEN = 3.5    # reading cost of existing files (code and prose; Qwen tokenizer gave 3.3-3.9 on the bench)
# Writing one new file costs its text plus the reasoning and edits around it. CONVENTIONAL starting value (2026-12-21):
# the bench's good solutions are 0.2-3.8 KB per file and models write about twice that with comments, so ~2,000
# tokens per file; refit from the benchmark's real sessions (written tokens per kind of file) once scored runs exist.
WRITE_TOKENS = {"default": 2000, ".md": 1200, ".json": 800, ".html": 1600, ".css": 1200, ".txt": 800}
EDIT_SHARE = 0.25        # changing an existing file: edits, not a rewrite (a quarter of its size, at least 300 tokens)
GLOB_FILES = 1           # a glob with nothing behind it yet stands for at least one new file (a bigger part
                         # finds out in its own session and plans its own sub-parts)
CHECK_TIMEOUT = 300      # seconds for a part's check
RETRIES = 2              # a part whose check fails runs again at most this many times
PLAN_RETRIES = 1         # an invalid plan is sent back this many times, then the work goes on as one session
FALLBACKS_MAX = 2        # fallback continuations queued per planner before the plan gate stops asking
STALE_H = 24             # an open part with no session end for this long no longer holds its planner's join
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".swarms", ".organism", ".venv"}


# ------------------------------------------------------------------ reading the plan
def section(text: str) -> str | None:
    """The `## Plan` (or `### Plan`) section of a HANDOFF.md, code fences removed, up to the next heading; or None."""
    t = re.sub(r"(?ms)^\s*(```|~~~).*?^\s*\1[^\n]*$", "", text or "")
    m = re.search(r"(?im)^#{2,3}\s*plan\b[^\n]*$\n?(.*?)(?=^#{1,3}\s|\Z)", t, re.S)
    return m.group(1).strip() if m else None


def _split_globs(s: str) -> list[str]:
    """Paths/globs from 'a/x.js, b/**' (quotes and backticks removed; a glob's '**' is kept)."""
    out = []
    for g in re.split(r"[,\s]+", s or ""):
        g = g.strip().strip("`'\"").rstrip(".,")
        if g.startswith("**") and g.endswith("**") and len(g) > 4 and "/" not in g:
            g = g[2:-2]                     # **bold** markdown around a word, not a glob
        if g:
            out.append(g)
    return out


PART_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s+(?:\*\*|`)?([A-Za-z][A-Za-z0-9 _-]{0,30}?)(?:\*\*|`)?\s*(?::|—|–|\s-)\s*(.*)$")


def _part(ln: str) -> dict | None:
    m = PART_RE.match(ln)
    if not m or not re.search(r"(?i)(^|[;|]\s*)owns?\b", m.group(2)):
        return None                       # only a line with an owns field is a part (Done/Next/Open bullets are not)
    name, rest = m.group(1).strip(), m.group(2)
    check = ""
    cm = re.search(r"(?i)(?:^|[;|]\s*)check\s*:?\s*`([^`]+)`", rest) or re.search(r"(?i)(?:^|[;|]\s*)check\s*:?\s+(.+)$", rest)
    if cm:
        check = cm.group(1).strip()
        rest = rest[:cm.start()] + rest[cm.end():]
    p = {"name": name, "owns": [], "check": check, "task": ""}
    other = []
    for f in (x.strip() for x in re.split(r"\s*[;|]\s*", rest) if x.strip()):
        fm = re.match(r"(?i)^owns?\s*:?\s+(.*)$", f)
        tm = re.match(r"(?i)^task\s*:?\s+(.*)$", f)
        if fm:
            p["owns"] += _split_globs(fm.group(1))
        else:
            other.append(tm.group(1).strip() if tm else f)
    p["task"] = "; ".join(other).strip()
    return p


def parse(text: str) -> dict | None:
    """{kind: one|parts, why, core: [...], parts: [{name, owns, check, task}], hash} from a HANDOFF.md, or None (no
    plan section, or a section with neither form: that is somebody's notes, not a plan)."""
    sec = section(text)
    if sec is None:
        return None
    core: list[str] = []
    parts: list[dict] = []
    one = None
    for raw in sec.splitlines():
        ln = raw.strip()
        if not ln:
            continue
        bare = ln.lstrip("-*• ").replace("**", "")
        m = re.match(r"(?i)^(?:plan\s*:\s*)?one\s+session\b\s*[:\-–—]?\s*(.*)$", bare)
        if m:
            one = m.group(1).strip() or "fits one session"
            continue
        m = re.match(r"(?i)^shared\s+core\s*:\s*(.*)$", bare)
        if m:
            core += [g for g in _split_globs(re.sub(r"\(.*?\)", "", m.group(1))) if "/" in g or "." in g]
            continue
        p = _part(ln)
        if p:
            parts.append(p)
    h = hashlib.sha256(json.dumps([one, core, parts], sort_keys=True).encode()).hexdigest()[:16]
    if parts:
        return {"kind": "parts", "why": "", "core": core, "parts": parts, "hash": h}
    if one is not None:
        return {"kind": "one", "why": one, "core": core, "parts": [], "hash": h}
    return None


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:24].rstrip("-")


# ------------------------------------------------------------------ measuring
def _rel(root: Path, g: str) -> str:
    """An owns glob as the registry keeps it: relative to the organism folder (an absolute path inside it is made
    relative; anything else is left for the validator to refuse)."""
    g = g.strip()
    if g.startswith("/"):
        try:
            return str(Path(g).relative_to(root))
        except ValueError:
            try:
                return str(Path(g).resolve().relative_to(root.resolve()))
            except (ValueError, OSError):
                return g
    return g[2:] if g.startswith("./") else g


def _is_glob(g: str) -> bool:
    return any(ch in g for ch in "*?[")


def files_of(root: Path, g: str) -> list[Path]:
    """Existing files a glob covers (relative to the organism folder); a folder name counts as folder/**."""
    g = _rel(root, g)
    if g.startswith("/") or ".." in Path(g).parts:
        return []
    p = root / g
    if not _is_glob(g):
        if p.is_file():
            return [p]
        g = g.rstrip("/") + "/**"
    base = root / re.split(r"[*?\[]", g, 1)[0].rsplit("/", 1)[0] if "/" in g else root
    out = []
    if not base.is_dir():
        return out
    pat = g.replace("**/", "*").replace("/**", "/*")      # fnmatch's * crosses '/' already
    for dp, dn, fn in os.walk(base):
        dn[:] = [d for d in dn if d not in SKIP_DIRS]
        for f in fn:
            q = Path(dp) / f
            rel = str(q.relative_to(root))
            if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, g):
                out.append(q)
        if len(out) > 2000:
            break
    return out


def _tokens_of(paths) -> int:
    n = 0
    for p in paths:
        try:
            n += p.stat().st_size
        except OSError:
            pass
    return int(n / CHARS_PER_TOKEN)


def _new_file(g: str) -> int:
    return WRITE_TOKENS.get(Path(g).suffix.lower(), WRITE_TOKENS["default"])


def measure(root: Path, part: dict, core: list[str]) -> dict:
    """What one part costs in tokens: reading its existing files and the shared core, plus writing: a new file its
    allowance, an existing file its edits (EDIT_SHARE of its size), a folder glob at least one new file more."""
    owned = sorted({f for g in part.get("owns", []) for f in files_of(root, g)})
    core_f = sorted({f for g in core for f in files_of(root, g)})
    read = _tokens_of(owned) + _tokens_of([f for f in core_f if f not in owned])
    write = 0
    for g in part.get("owns", []):
        rg = _rel(root, g)
        fs = files_of(root, rg)
        write += sum(max(300, int(_tokens_of([f]) * EDIT_SHARE)) for f in fs)
        if _is_glob(rg) or not Path(rg).suffix:
            write += GLOB_FILES * WRITE_TOKENS["default"]          # a folder: something new is written there too
        elif not fs:
            write += _new_file(rg)
    single = len(part.get("owns", [])) == 1 and not _is_glob(_rel(root, part["owns"][0])) \
        and bool(Path(part["owns"][0]).suffix)
    return {"read": read, "write": write, "total": read + write, "single_file": single}


def room(root: Path, pipe: str | None, env: dict | None = None, b: dict | None = None) -> dict:
    """One session's working room on this member's model: the budget minus the harness's own start (measured on
    earlier sessions; 2,700 when nothing was measured yet: the 0.1.7 lean start at 8K was 2,675 by the server's count),
    up to the wrap mark (PART_SHARE of that room)."""
    import context_budget as cb
    b = b or cb.budget(root, pipe or "claude", env)
    start = cb.measured_start(root, pipe) or 2700
    r = max(0, int(b["budget"]) - int(start))
    return {"budget": int(b["budget"]), "start": int(start), "room": r, "part_max": int(r * PART_SHARE)}


# ------------------------------------------------------------------ state (read-modify-write under a lock)
def _dir(root: Path) -> Path:
    return root / ".organism" / "run" / "plans"


def _path(root: Path, mid: str) -> Path:
    return _dir(root) / f"{mid}.json"


@contextlib.contextmanager
def locked(root: Path):
    """One lock for every plan record: part sessions of the organism end in parallel (review A2 #3)."""
    _dir(root).mkdir(parents=True, exist_ok=True)
    with open(_dir(root) / ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load(root: Path, mid: str) -> dict | None:
    try:
        return json.loads(_path(root, mid).read_text())
    except (OSError, ValueError):
        return None


def save(root: Path, mid: str, rec: dict) -> None:
    p = _path(root, mid)
    p.parent.mkdir(parents=True, exist_ok=True)
    oc.atomic_write(p, json.dumps(rec, indent=1) + "\n")


def owner_of(root: Path, part_member: str) -> tuple[str, dict, dict] | None:
    """(planner id, plan record, part) for a member that runs a part of someone's running plan."""
    d = _dir(root)
    if not d.is_dir():
        return None
    for f in sorted(d.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for p in rec.get("parts", []):
            if p.get("member") == part_member and rec.get("status") == "parts":
                return f.stem, rec, p
    return None


def _ts(s) -> float:
    try:
        return time.mktime(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (ValueError, TypeError):
        return 0.0


def open_parts(root: Path, mid: str) -> list[dict]:
    rec = load(root, mid) or {}
    if rec.get("status") != "parts":
        return []
    return [p for p in rec.get("parts", []) if p.get("status") in ("open", "retry")]


def waiting(root: Path, mid: str) -> bool:
    """The planner waits for its parts (the Turtle holds its join until then). Open parts with no session end for
    STALE_H hours (stopped, stuck on a provider, never continued) are ended as failed and the planner gets the join:
    its deny rules lift and its prompt lists them (re-check 8)."""
    op = open_parts(root, mid)
    if not op:
        return False
    rec = load(root, mid) or {}
    last = max([_ts(rec.get("applied_at"))] + [_ts(p.get("last_end")) for p in rec.get("parts", [])])
    if not last or time.time() - last < STALE_H * 3600:
        return True
    with locked(root):
        rec = load(root, mid) or {}
        if rec.get("status") == "parts":
            for p in rec.get("parts", []):
                if p.get("status") in ("open", "retry"):
                    p.update(status="failed", last_check=f"no session ended for {STALE_H} h (stopped or stuck)")
            rec["status"], rec["parts_ended_at"] = "join", oc.utc_now()
            save(root, mid, rec)
    _emit(root, "plan_parts_stale", member=mid)
    return False


def denied_globs(root: Path, mid: str) -> list[str]:
    """Files the planner may not write while its parts are open (relative to the organism folder)."""
    return [_rel(root, g) for p in open_parts(root, mid) for g in p.get("owns", [])]


def _git_top(root: Path) -> Path | None:
    for d in [root.resolve(), *root.resolve().parents]:
        if (d / ".git").exists():
            return d
    return None


def opencode_deny(root: Path, mid: str) -> dict:
    """OpenCode 1.19.6 permission rules for edit/write/patch. It matches the path relative to its worktree (the git
    repository's top folder, else '/'), and its '*' crosses '/'. So each glob is given anchored three ways: relative
    to the organism folder (worktree = the organism), relative to the git top above it, and relative to '/'. Verified
    with the pinned binary 2026-12-21 ('tmp/.../part/*' refused; '/tmp/.../part/*' never matches). A bare '*.js' would
    match at any depth: such a glob is anchored to the organism folder by the two absolute forms only."""
    rules: dict[str, str] = {}
    top = _git_top(root)
    base_abs = str(root.resolve()).lstrip("/")
    base_git = str(root.resolve().relative_to(top)) if top and top != root.resolve() else ""
    for g in denied_globs(root, mid):
        g = g.replace("**/", "*").replace("/**", "/*").rstrip("/")
        forms = [base_abs + "/" + g] + ([base_git + "/" + g] if base_git else [])
        if "/" in g or not _is_glob(g):
            forms.append(g)
        for pat in forms:
            rules[pat] = "deny"
    return rules


def snapshot(root: Path, globs: list[str]) -> dict:
    out = {}
    for g in globs:
        for f in files_of(root, g):
            try:
                st = f.stat()
                out[str(f.relative_to(root))] = [st.st_size, st.st_mtime_ns]
            except OSError:
                pass
    return out


# ------------------------------------------------------------------ acting
def _organism(root: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN", "TURTLE_TICKET", "ORGANISM_SLOT_FD")}
    env["ORGANISM_ROOT"] = str(root)
    if os.environ.get("ORGANISM_TURN"):     # not a session of its own, but what it queues belongs to that turn's task
        env["ORGANISM_FROM_TURN"] = os.environ["ORGANISM_TURN"]      # (Abandon Task: core/turtle/abandon.py)
    return subprocess.run([*launch.organism(KIT), *args], env=env, capture_output=True, text=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)


def turtle_mode(root: Path) -> bool:
    try:
        return json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode") == "turtle"
    except (OSError, ValueError):
        return False


def queue_turn(root: Path, member: str, task: str, wait_pid: int | None = None) -> None:
    """The member's next session with this task. Turtle: a queue entry (the loop runs one session at a time). Organism:
    started now, or once `wait_pid` (the session runner that is ending) has exited, as run_session._continue does."""
    tf = _dir(root) / f"task_{member}_{oc.utc_stamp()}_{os.getpid()}.md"
    tf.parent.mkdir(parents=True, exist_ok=True)
    oc.atomic_write(tf, task)
    if turtle_mode(root):
        _organism(root, "turtle", "enqueue", member, "--task-file", str(tf), "--by", "turtle")
        return
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN", "ORGANISM_CONTEXT_CHAIN")}
    env.update(ORGANISM_ROOT=str(root), PG_PID=str(wait_pid or 0), PG_ORG=str(KIT / "bin" / "organism"),
               PG_MEMBER=member, PG_TASK=str(tf))
    (root / "logs").mkdir(exist_ok=True)
    with oc.open_append(root / "logs" / "plan_gate.log") as fh:
        subprocess.Popen(["/bin/sh", "-c", 'i=0; while [ "$PG_PID" != 0 ] && kill -0 "$PG_PID" 2>/dev/null && '
                          '[ $i -lt 600 ]; do sleep 0.2; i=$((i+1)); done; '
                          'exec "$PG_ORG" water "$PG_MEMBER" --task-file "$PG_TASK"'],
                         env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, start_new_session=True)


def next_for_planner(root: Path, mid: str, task: str, wait_pid: int) -> None:
    """The planner's own next session (a plan retry, or the fallback). The Turtle queues it as the continuation of
    the turn that just ended (`pending`, read by turtle.ended_why: the owner's request stays open); the organism starts
    it once this session's runner has exited."""
    if turtle_mode(root):
        with locked(root):
            rec = load(root, mid) or {}
            rec["pending"] = task
            save(root, mid, rec)
        return
    queue_turn(root, mid, task, wait_pid=wait_pid)


def take_pending(root: Path, mid: str) -> str | None:
    """The Turtle takes the planner's queued next task (once)."""
    with locked(root):
        rec = load(root, mid)
        if not rec or not rec.get("pending"):
            return None
        t = rec.pop("pending")
        save(root, mid, rec)
        return t


def _emit(root: Path, kind: str, **kw) -> None:
    try:
        import organism_events as events
        events.emit(root, kind, by="harness", via="plan_gate", **kw)
    except Exception:      # noqa: BLE001
        pass


def part_task(root: Path, mid: str, plan: dict, p: dict) -> str:
    core = ", ".join(str(root / _rel(root, g)) for g in plan["core"]) or "none"
    owns = ", ".join(str(root / _rel(root, g)) for g in p["owns"])
    return (f"You build one part of {mid}'s plan: {p['task']}\n"
            f"Your files (write only these; full paths): {owns}\n"
            f"Shared core (read it; never change it): {core}\n"
            f"The check the harness runs when you end (from {root}): {p['check']}\n"
            "Run that check yourself before you end and fix until it passes. If this part is still too big for one "
            "session, write your own ## Plan in your HANDOFF.md.")


def _set_status(root: Path, ids: list[str], status: str) -> None:
    import reg
    with reg.locked(root):
        r = reg.load(root)
        for m in r.get("members", []):
            if m.get("id") in ids:
                m["status"] = status
        reg.save(r, root)


def setup_advice(root: Path, mid: str, need: int | None, rm: dict | None) -> dict | None:
    """0.1.7 A3: would another model/context on this machine do this job better? (core/model/advice.py: switch advice
    only from measured benchmark rows; every model capped at 8K -> small steps.) Local open pipe only; never acts."""
    try:
        import reg
        if not reg.effective_pipe(reg.load(root), reg.must_get(reg.load(root), mid)).startswith("open"):
            return None
        sys.path.insert(0, str(KIT / "core" / "model"))
        import advice
        a = advice.for_root(root, need, room=(rm or {}).get("part_max"))
        return {k: a.get(k) for k in ("advice", "text", "command")} if a.get("advice") != "none" else None
    except (Exception, SystemExit):      # noqa: BLE001  advice never blocks a plan
        return None


def validate(root: Path, mid: str, plan: dict, rm: dict, r: dict | None = None) -> list[str]:
    """The validator's exact words for every problem (empty = accepted)."""
    import reg
    r = r or reg.load(root)
    if plan["kind"] == "one":
        return []
    errs: list[str] = []
    parts = plan["parts"]
    rec = load(root, mid) or {}
    mine = set(rec.get("members") or []) | {p.get("member") for p in rec.get("parts", [])}
    if len(parts) < 2:
        errs.append("a plan with parts needs 2 to 5 parts; one part is 'One session: <why>'")
    if len(parts) > MAX_PARTS:
        errs.append(f"{len(parts)} parts: at most {MAX_PARTS} per member (seeding bounds); group them, or let a part "
                    "plan its own sub-parts")
    max_d, max_c, _ = reg.bounds()
    me = reg.get(r, mid) or {}
    if int(me.get("level", 0)) + 1 > max_d:
        errs.append(f"you are at level {me.get('level')}, the deepest a member may be (depth bound {max_d}): you "
                    "cannot split further; write 'One session: smallest step' and do it in small edits")
    seen: dict[str, str] = {}
    for p in parts:
        sid = slug(p["name"])
        p["member"] = sid
        if not oc.slug_ok(sid):
            errs.append(f"part '{p['name']}': the name is not usable as a member id (2-24 letters, digits or dashes, "
                        "starting with a letter; not a reserved word such as root)")
        elif sid in seen:
            errs.append(f"part '{p['name']}': the name is used twice")
        elif reg.get(r, sid) and (sid not in mine or (reg.get(r, sid) or {}).get("parent") != mid):
            errs.append(f"part '{p['name']}': a member called '{sid}' already exists; choose another name")
        seen[sid] = p["name"]
        if not p["owns"]:
            errs.append(f"part '{p['name']}': no files: add 'owns <files or folder/**>'")
        if not p["check"]:
            errs.append(f"part '{p['name']}': no check: end the line with 'check <command that proves the part works>'")
        if not p["task"]:
            errs.append(f"part '{p['name']}': say in a few words what to build (before the check)")
        for g in p["owns"]:
            rg = _rel(root, g)
            if rg.startswith("/") or ".." in Path(rg).parts:
                errs.append(f"part '{p['name']}': '{g}' is outside the organism folder {root}")
    active_kids = {m["id"] for m in reg.children(r, mid)}
    if len(active_kids - set(seen)) + len(set(seen)) > max_c and not errs:
        errs.append(f"you already have {len(active_kids)} members ({', '.join(sorted(active_kids))}); with these parts "
                    f"you would have more than {max_c}: reuse their names for parts, or use fewer parts")
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            for ga in a["owns"]:
                for gb in b["owns"]:
                    if reg.globs_overlap(_rel(root, ga), _rel(root, gb)):
                        errs.append(f"parts '{a['name']}' and '{b['name']}' both own '{ga}' / '{gb}': each file "
                                    "belongs to one part")
        for gc in plan["core"]:
            for ga in a["owns"]:
                if reg.globs_overlap(_rel(root, gc), _rel(root, ga)):
                    errs.append(f"shared core '{gc}' is also owned by part '{a['name']}': you write the shared core "
                                "before the parts start; it is not a part's file")
    if errs:
        return errs
    for p in parts:
        if p["member"] in mine:
            continue
        for c in reg.owns_conflicts(r, [_rel(root, g) for g in p["owns"]], mid):
            errs.append(f"part '{p['name']}': {c}")
    if errs:
        return errs
    total = 0
    for p in parts:
        ms = measure(root, p, plan["core"])
        p["measured"] = ms
        total += ms["total"]
        if ms["total"] > rm["part_max"] and not ms["single_file"]:
            errs.append(f"part '{p['name']}' needs about {ms['total']:,} tokens (reading {ms['read']:,} + writing "
                        f"{ms['write']:,}); one session of this model has room for about {rm['part_max']:,}: split it "
                        "into smaller parts (one file, or one function, each)")
    core_tok = _tokens_of(sorted({f for g in plan["core"] for f in files_of(root, g)}))
    whole = total - core_tok * max(0, len(parts) - 1)        # the core is read by every part, written once
    plan["whole"] = whole
    if not errs and whole <= rm["part_max"]:
        errs.append(f"the whole job needs about {whole:,} tokens and fits one session of this model (room about "
                    f"{rm['part_max']:,}): write 'One session: fits' and do it in this session (splitting costs more "
                    "than it saves here)")
    return errs


def apply(root: Path, mid: str, plan: dict, rm: dict | None = None) -> list[str]:
    """One member per part; a name this planner used before is reopened (ACTIVE again, queued with its new task in
    both run modes). A speciation that fails half-way retires what this call made. Returns problems."""
    import reg
    rec = load(root, mid) or {}
    have = {p.get("member"): p for p in rec.get("parts", [])}
    known = set(rec.get("members") or []) | set(have)
    r = reg.load(root)
    pdir = reg.must_get(r, mid)["dir"].rstrip("/")
    parts, made, reopened, probs = [], [], [], []
    for p in plan["parts"]:
        sid = p["member"]
        owns = [_rel(root, g) for g in p["owns"]]
        if sid in known and reg.get(r, sid):
            q = dict(have.get(sid) or {"name": p["name"], "member": sid})
            q.update(owns=owns, check=p["check"], task=p["task"], status="open", tries=0, measured=p.get("measured"))
            q.pop("last_check", None)
            parts.append(q)
            reopened.append(sid)
            continue
        d = f"{pdir}/sub-roots/{sid}" if pdir != "." else f"sub-roots/{sid}"
        args = ["speciate", "subroot", sid, "--parent", mid, "--binder", (p["task"] or p["name"])[:280],
                "--task", part_task(root, mid, plan, p)]
        for g in owns + [f"{d}/**"]:
            args += ["--owns", g]
        cp = _organism(root, *args)
        if cp.returncode != 0:
            probs.append(f"part '{p['name']}': {(cp.stderr or cp.stdout).strip()[-300:]}")
            break
        made.append(sid)
        parts.append({"name": p["name"], "member": sid, "owns": owns, "check": p["check"], "task": p["task"],
                      "status": "open", "tries": 0, "measured": p.get("measured")})
    if probs:
        if made:
            _set_status(root, made, "RETIRED")       # never leave half a plan running from its seed walls
            with locked(root):                       # ...but the planner may reuse those names on its retry
                rec = load(root, mid) or {}
                rec["members"] = sorted(set(rec.get("members") or []) | set(made))
                save(root, mid, rec)
        return probs
    if reopened:
        _set_status(root, reopened, "ACTIVE")
        with reg.locked(root):                       # a reopened part owns its NEW files (re-check 1)
            r2 = reg.load(root)
            for m in r2.get("members", []):
                q = next((p for p in parts if p["member"] == m.get("id") and m.get("id") in reopened), None)
                if q:
                    own_dir = f"{m['dir'].rstrip('/')}/**"
                    m["owns"] = list(dict.fromkeys(q["owns"] + [own_dir]))
            reg.save(r2, root)
        for x in reopened:     # a reopened part has no new seed wall: its new task is queued (both run modes)
            q = next(p for p in parts if p["member"] == x)
            queue_turn(root, x, part_task(root, mid, plan, q))
    with locked(root):
        rec = load(root, mid) or {}
        rec.update(member=mid, status="parts", hash=plan["hash"], core=plan["core"], parts=parts,
                   members=sorted(set(rec.get("members") or []) | {p["member"] for p in parts}),
                   applied_at=oc.utc_now(), invalid=0, fallbacks=0, violations=[],
                   advice=setup_advice(root, mid, plan.get("whole"), rm))
        rec.pop("pending", None)
        save(root, mid, rec)
    _emit(root, "plan_applied", member=mid, parts=[p["member"] for p in parts], reopened=reopened)
    if not turtle_mode(root):      # the organism runs new parts in parallel; the Turtle picks up their seed walls
        for sid in made:
            queue_turn(root, sid, "Process your seed wall: build your part.")
    return []


def run_check(root: Path, part: dict) -> tuple[bool, str]:
    """The part's check, from the organism folder, in its own process group (a server it starts is ended with it).
    It runs where the session ran: inside the session runner (macOS Turtle: inside the turn's sandbox)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TURTLE_", "ORGANISM_SLOT"))}
    try:
        pr = subprocess.Popen(part["check"], shell=True, cwd=str(root), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, start_new_session=True)
    except OSError as e:
        return False, str(e)
    try:
        out, _ = pr.communicate(timeout=CHECK_TIMEOUT)
        ok = pr.returncode == 0
    except subprocess.TimeoutExpired:
        out, ok = f"the check ran longer than {CHECK_TIMEOUT} s", False
    finally:
        try:
            os.killpg(pr.pid, signal.SIGKILL)       # anything the check left running
        except OSError:
            pass
    return ok, (out or "")[-1500:]


def join_lines(root: Path, mid: str) -> list[str]:
    """For the planner's prompt (both run modes): the parts' results once all have ended."""
    rec = load(root, mid) or {}
    if rec.get("status") != "join":
        return []
    rows = [f"  - {p['name']} ({p['member']}): " + ("check passed" if p.get("status") == "done" else
                                                    "FAILED: " + (p.get("last_check") or "")[-200:])
            for p in rec.get("parts", [])]
    return ["- YOUR PLAN'S PARTS HAVE ENDED (the harness ran each part's check):", *rows,
            "  Join them now: read only what the join needs, run the check of the whole job, fix small seams. A part "
            "that failed: fix it if small, or write a new ## Plan for what is left (a part's old name reopens it). "
            "Then write 'Plan: done' in HANDOFF.md."]


def plan_lines(root: Path, mid: str) -> list[str]:
    """Prompt lines about this member's plan state (planner waiting/joining)."""
    out = join_lines(root, mid)
    op = open_parts(root, mid)
    if op:
        out.append("- Parts of your plan are still open (" + ", ".join(p["member"] for p in op) + "): their files are "
                   "theirs until they end; do not write them.")
    rec = load(root, mid) or {}
    if rec.get("violations"):
        out.append("- Your last session changed files that belong to parts (" + ", ".join(rec["violations"][-5:])
                   + "). Leave parts' files to their members.")
    return out


def _part_ended(root: Path, mid: str, outcome: str, runner_pid: int, final: bool) -> dict:
    """A part's session ended: run its check (outside the lock), then record the result under the lock."""
    own = owner_of(root, mid)
    if not own:
        return {}
    pm, _rec, part = own
    if part.get("status") not in ("open", "retry"):
        return {}
    if outcome == "stopped":
        ok, out, kind = False, "stopped by the owner", "stopped"
    elif outcome in ("ok", "crash", "unknown") or (outcome == "context_budget" and final):
        ok, out = run_check(root, part)
        kind = "checked"
    else:
        with locked(root):       # a provider failure or a continuation: still open; note the activity (STALE_H)
            prec = load(root, pm) or {}
            for p in prec.get("parts", []):
                if p.get("member") == mid:
                    p["last_end"] = oc.utc_now()
            save(root, pm, prec)
        return {}
    res: dict = {}
    retry_task = None
    with locked(root):
        prec = load(root, pm) or {}
        part = next((p for p in prec.get("parts", []) if p.get("member") == mid), None)
        if not part or prec.get("status") != "parts" or part.get("status") not in ("open", "retry"):
            return {}
        part["last_check"], part["last_end"] = out, oc.utc_now()
        if ok:
            part["status"] = "done"
            res = {"action": "check_passed", "part": mid}
        elif kind == "stopped":
            part["status"] = "failed"
            res = {"action": "part_failed", "part": mid}
        else:
            part["tries"] = int(part.get("tries", 0)) + 1
            if part["tries"] <= RETRIES:
                part["status"] = "retry"
                res = {"action": "check_failed", "part": mid}
                retry_task = (f"The harness ran your part's check `{part['check']}` and it failed (try {part['tries']} "
                              f"of {RETRIES + 1}). Output (end):\n{out}\nFix it and run the check again before you end.")
            else:
                part["status"] = "failed"
                res = {"action": "part_failed", "part": mid}
        ended = all(p.get("status") in ("done", "failed") for p in prec["parts"])
        if ended:
            prec["status"] = "join"
            prec["parts_ended_at"] = oc.utc_now()
        save(root, pm, prec)
    if retry_task:
        queue_turn(root, mid, retry_task, wait_pid=runner_pid)
    _emit(root, "plan_part_checked", member=mid, planner=pm, passed=ok)
    if ended:
        _emit(root, "plan_parts_ended", member=pm,
              done=[p["member"] for p in prec["parts"] if p.get("status") == "done"])
        if not turtle_mode(root):        # the Turtle releases the planner's held join by itself
            queue_turn(root, pm, "Your plan's parts have ended: join them (see the plan lines in your prompt).")
    return res


def _own_plan(root: Path, mid: str, ho_text: str | None, outcome: str, rm: dict | None, runner_pid: int) -> dict:
    """The planner's own plan, at the end of its session."""
    res: dict = {"action": "none", "takes_over": False}
    rec = load(root, mid) or {}
    if rec.get("status") == "join" and outcome != "stopped":
        with locked(root):
            rec = load(root, mid) or {}
            rec["status"], rec["joined_at"] = "joined", oc.utc_now()
            save(root, mid, rec)
        done = [p["member"] for p in rec.get("parts", [])]
        _set_status(root, done, "RETIRED")       # their work is joined; their slots are free (review A2 #5)
        _emit(root, "plan_joined", member=mid)
        res["action"] = "joined"
        rec = load(root, mid) or {}              # a new plan written in the join session is read now (re-check A)
    plan = parse(ho_text or "")
    if not plan or outcome == "stopped" or rm is None:
        return res
    joined = res["action"] == "joined"
    if rec.get("status") == "abandoned" and (plan["hash"] == rec.get("hash") or plan["kind"] == "parts" and {
            slug(p["name"]) for p in plan["parts"]} == {p["member"] for p in rec.get("parts", [])}):
        return res          # the owner abandoned this plan's task: the same plan left in HANDOFF.md is never re-applied
    if plan["hash"] == rec.get("hash") and rec.get("status") in ("parts", "join", "joined", "one", "fallback"):
        res["takes_over"] = rec.get("status") == "parts"
        return res
    if plan["kind"] == "parts" and rec.get("status") == "parts" and \
            {slug(p["name"]) for p in plan["parts"]} == {p["member"] for p in rec.get("parts", [])}:
        res["takes_over"] = True       # the same parts, re-worded: the running plan stays
        return res
    errs = validate(root, mid, plan, rm)
    if not errs and plan["kind"] == "one":
        with locked(root):
            rec = load(root, mid) or {}
            rec.update(member=mid, status="one", hash=plan["hash"], why=plan["why"], at=oc.utc_now(), invalid=0,
                       fallbacks=0)
            save(root, mid, rec)
        res["action"] = "one"
        return res
    if not errs:
        probs = apply(root, mid, plan, rm)
        if not probs:
            return {"action": "applied", "takes_over": True, "parts": [p["member"] for p in plan["parts"]],
                    **({"joined": True} if joined else {})}
        errs = probs
    with locked(root):
        rec = load(root, mid) or {}
        n = int(rec.get("invalid", 0)) + 1
        fb = n > PLAN_RETRIES
        nf = int(rec.get("fallbacks", 0)) + (1 if fb else 0)
        rec.update(member=mid, hash=plan["hash"], invalid=n, last_errors=errs, at=oc.utc_now(),
                   status="fallback" if fb else "invalid", fallbacks=nf)
        save(root, mid, rec)
    _emit(root, "plan_refused", member=mid, errors=errs[:5], fallback=fb)
    if not fb:
        next_for_planner(root, mid, "The harness did not accept the ## Plan in your HANDOFF.md:\n"
                         + "\n".join(f"- {e}" for e in errs) + "\nFix only the ## Plan section (keep everything else), "
                         "write the shared core if you have not, then end. If the job fits one session, write 'One "
                         "session: <why>' and do it.", runner_pid)
        return {"action": "retry", "errors": errs, "takes_over": True}
    if nf <= FALLBACKS_MAX:
        next_for_planner(root, mid, "Your plan could not be accepted (" + "; ".join(errs)[:600] + "). Do the work "
                         "yourself now, one step at a time from HANDOFF.md: write 'One session: fallback' as the ## "
                         "Plan, read files in parts, finish and check one file before the next, keep HANDOFF.md "
                         "current (Done / Next / Open).", runner_pid)
        return {"action": "fallback", "errors": errs, "takes_over": True}
    return {"action": "fallback", "errors": errs, "takes_over": False}


def at_session_end(root: Path, mid: str, ho_text: str | None, outcome: str, rm: dict | None, runner_pid: int,
                   before: dict | None = None, final: bool = True) -> dict:
    """Called by run_session.py when a session ends (both run modes). Returns what happened:
    {action: none|one|retry|fallback|applied|check_passed|check_failed|part_failed|joined, ...,
     takes_over: bool (the plan gate queued what comes next: no context continuation of this session)}.
    final: no context continuation follows this session (a part that used its budget is checked only then)."""
    res: dict = {"action": "none", "takes_over": False}
    rec = load(root, mid)
    # 1. Turtle mode, one session at a time: a change to an open part's file during the planner's session is the
    #    planner's (bash, or a tool OpenCode did not stop). The organism runs parts alongside: not attributable there.
    if before is not None and rec and rec.get("status") == "parts" and turtle_mode(root):
        after = snapshot(root, denied_globs(root, mid))
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        if changed:
            with locked(root):
                rec = load(root, mid) or {}
                rec["violations"] = (rec.get("violations", []) + changed)[-20:]
                save(root, mid, rec)
            _emit(root, "plan_owner_wrote_part", member=mid, files=changed[:10])
            res["violations"] = changed
    # 2. the session's own plan first: a part that splits itself is checked only after its own join (review A2 #4)
    own = _own_plan(root, mid, ho_text, outcome, rm, runner_pid)
    res.update({k: v for k, v in own.items() if k != "action" or v != "none"})
    if own.get("takes_over") or waiting(root, mid):
        return res
    # 3. a part of someone's plan ended
    pr = _part_ended(root, mid, outcome, runner_pid, final)
    if pr:
        res.update(pr)
    return res


def main(a: list[str]) -> int:
    if len(a) < 2 or a[0] not in ("show", "check"):
        print(__doc__)
        return 0 if a and a[0] in ("-h", "--help") else 2
    root = oc.org_root()
    import reg
    m = reg.must_get(reg.load(root), a[1])
    if a[0] == "show":
        print(json.dumps(load(root, a[1]) or {}, indent=1))
        return 0
    ho = reg.member_dir(root, m) / ".swarms" / "HANDOFF.md"
    plan = parse(ho.read_text() if ho.is_file() else "")
    if not plan:
        print(json.dumps({"plan": None}))
        return 0
    rm = room(root, reg.effective_pipe(reg.load(root), m))
    errs = validate(root, a[1], plan, rm)
    print(json.dumps({"plan": plan, "room": rm, "errors": errs}, indent=1))
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
