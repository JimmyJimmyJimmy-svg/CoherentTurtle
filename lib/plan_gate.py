#!/usr/bin/env python3
"""plan_gate.py — the harness holds a job's plan (0.1.7 A2; canon SW-11: a rule that must hold is a gate, not text).

A session writes its plan into its own .swarms/HANDOFF.md under the heading `## Plan`:

    ## Plan
    One session: <why it fits>

or, when the job does not fit one session of this model:

    ## Plan
    Shared core: snake/logic.js            (files the planner writes itself before it ends; frozen for the parts)
    - logic: owns snake/logic.js, snake/tests/**; check node snake/tests/logic.test.js; the rules and their tests
    - ui: owns snake/index.html, snake/game.js; check node --check snake/game.js; the page and the game loop

At the end of every session (core/water/run_session.py, both run modes) the harness reads that section and:
  - checks it (`validate`): 2-5 parts, names usable as member ids, each part owns files and has a check and a task,
    owns disjoint from each other, from the shared core and from other members (registry rules);
  - MEASURES each part (`measure`): tokens of the files it must read (its existing files + the shared core) plus an
    allowance for each file it writes. The model's own estimate is never used. A part that does not fit about half of
    one session's room on this model goes back to be split; a parts plan whose whole job fits one session is refused
    too (canon SA-2: splitting is a marginal test, never a default);
  - an invalid plan gets one retry with the validator's exact words, then the session's work goes on as one session
    with continuations (recorded as `fallback`);
  - a valid plan: one member per part (`organism speciate subroot`), each in its own fresh session; the Turtle runs them
    one at a time, the organism in parallel; nothing else differs. When a part's session ends the harness runs the
    part's check itself: passed = done; failed = the part runs again with the output (at most 2 more times), then
    `failed`. When every part is done or failed, the planner gets the join (its prompt lists the results).
  - while parts are open the planner may not write their files: OpenCode refuses edit/write there (open_config.py),
    and writes by other means are found at the end of the session (files compared) and recorded as violations.

State: .organism/run/plans/<member>.json. Keyed on the model's context budget (context_budget.py), never the run mode.
CLI: plan_gate.py show <member> | check <member> (validate HANDOFF's plan now, print the verdict as JSON).
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
sys.path[:0] = [str(HERE), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402

MAX_PARTS = 5            # seeding bounds: at most 5 children per member
FIT_SHARE = 0.5          # a part must fit about half of one session's room (the prompt's "about half")
CHARS_PER_TOKEN = 3.5    # reading cost of existing files (code and prose; Qwen tokenizer gave 3.3-3.9 on the bench)
# Writing one new file costs its text plus the reasoning and edits around it. CONVENTIONAL starting value (2026-12-21):
# the bench's good solutions are 0.2-3.8 KB per file and models write about twice that with comments, so ~2,000
# tokens per file; refit from the benchmark's real sessions (written tokens per kind of file) once scored runs exist.
WRITE_TOKENS = {"default": 2000, ".md": 1200, ".json": 800, ".html": 1600, ".css": 1200, ".txt": 800}
GLOB_FILES = 1           # a glob with nothing behind it yet stands for at least one new file (a bigger part
                         # finds out in its own session and plans its own sub-parts)
CHECK_TIMEOUT = 300      # seconds for a part's check
RETRIES = 2              # a part whose check fails runs again at most this many times
PLAN_RETRIES = 1         # an invalid plan is sent back this many times, then the work goes on as one session
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".swarms", ".organism", ".venv"}


# ------------------------------------------------------------------ reading the plan
def section(text: str) -> str | None:
    """The `## Plan` section of a HANDOFF.md (up to the next heading of level 1 or 2), or None."""
    m = re.search(r"(?im)^##\s*plan\b[^\n]*\n(.*?)(?=^#{1,2}\s|\Z)", text or "", re.S)
    return m.group(1).strip() if m else None


def _split_globs(s: str) -> list[str]:
    return [g.strip().strip("`'\"").rstrip(".") for g in re.split(r"[,\s]+", s or "") if g.strip().strip("`'\"")]


def parse(text: str) -> dict | None:
    """{kind: one|parts, why, core: [...], parts: [{name, owns, check, task}], hash} from a HANDOFF.md, or None."""
    sec = section(text)
    if sec is None:
        return None
    h = hashlib.sha256(sec.encode()).hexdigest()[:16]
    core: list[str] = []
    parts: list[dict] = []
    one = None
    for raw in sec.splitlines():
        ln = raw.strip()
        if not ln:
            continue
        m = re.match(r"(?i)^(?:plan\s*:\s*)?one\s+session\b\s*[:\-–—]?\s*(.*)$", ln.lstrip("-* "))
        if m and not parts:
            one = m.group(1).strip() or "fits one session"
            continue
        m = re.match(r"(?i)^shared\s+core\s*:\s*(.*)$", ln.lstrip("-* "))
        if m:
            core += [g for g in _split_globs(re.sub(r"\(.*?\)", "", m.group(1))) if "/" in g or "." in g]
            continue
        m = re.match(r"^(?:[-*]|\d+[.)])\s+`?([A-Za-z][A-Za-z0-9 _-]{0,30}?)`?\s*:\s*(.*)$", ln)
        if not m:
            continue
        name, rest = m.group(1), m.group(2)
        fields = [f.strip() for f in re.split(r"\s*[;|]\s*", rest) if f.strip()]
        p = {"name": name.strip(), "owns": [], "check": "", "task": ""}
        other = []
        for f in fields:
            fm = re.match(r"(?i)^owns?\s*:?\s+(.*)$", f)
            cm = re.match(r"(?i)^check\s*:?\s+(.*)$", f)
            tm = re.match(r"(?i)^task\s*:?\s+(.*)$", f)
            if fm:
                p["owns"] += _split_globs(fm.group(1))
            elif cm:
                p["check"] = cm.group(1).strip().strip("`")
            elif tm:
                other.append(tm.group(1).strip())
            else:
                other.append(f)
        p["task"] = "; ".join(other).strip()
        parts.append(p)
    if parts:
        return {"kind": "parts", "why": "", "core": core, "parts": parts, "hash": h}
    if one is not None:
        return {"kind": "one", "why": one, "core": core, "parts": [], "hash": h}
    return {"kind": "unknown", "why": "", "core": core, "parts": [], "hash": h}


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


def files_of(root: Path, g: str) -> list[Path]:
    """Existing files a glob covers (relative to the organism folder); a folder name counts as folder/**."""
    g = _rel(root, g)
    if g.startswith("/") or ".." in Path(g).parts:
        return []
    p = root / g
    if not any(ch in g for ch in "*?["):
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


def _tokens_of(paths: list[Path]) -> int:
    n = 0
    for p in paths:
        try:
            n += p.stat().st_size
        except OSError:
            pass
    return int(n / CHARS_PER_TOKEN)


def _write_allowance(root: Path, g: str) -> int:
    g = _rel(root, g)
    if any(ch in g for ch in "*?[") or not Path(g).suffix:
        return 0 if files_of(root, g) else GLOB_FILES * WRITE_TOKENS["default"]
    return WRITE_TOKENS.get(Path(g).suffix.lower(), WRITE_TOKENS["default"])


def measure(root: Path, part: dict, core: list[str]) -> dict:
    """What one part costs in tokens: reading its existing files and the shared core, plus writing its files. Every
    owned file is counted as written (a part changes what it owns); existing ones are read too."""
    owned = sorted({f for g in part.get("owns", []) for f in files_of(root, g)})
    core_f = sorted({f for g in core for f in files_of(root, g)})
    read = _tokens_of(owned) + _tokens_of([f for f in core_f if f not in owned])
    write = 0
    for g in part.get("owns", []):
        fs = files_of(root, g)
        if fs:
            write += sum(max(WRITE_TOKENS.get(f.suffix.lower(), WRITE_TOKENS["default"]) // 2,
                             int(f.stat().st_size / CHARS_PER_TOKEN)) for f in fs if f.is_file())
        else:
            write += _write_allowance(root, g)
    return {"read": read, "write": write, "total": read + write}


def room(root: Path, pipe: str | None, env: dict | None = None, b: dict | None = None) -> dict:
    """One session's room on this member's model: the budget minus the harness's own start (measured on earlier
    sessions; 2,700 when nothing was measured yet: the 0.1.7 lean start at 8K was 2,675 by the server's count)."""
    import context_budget as cb
    b = b or cb.budget(root, pipe or "claude", env)
    start = cb.measured_start(root, pipe) or 2700
    r = max(0, int(b["budget"]) - int(start))
    return {"budget": int(b["budget"]), "start": int(start), "room": r, "part_max": int(r * FIT_SHARE)}


# ------------------------------------------------------------------ checking
def validate(root: Path, mid: str, plan: dict, rm: dict, r: dict | None = None) -> list[str]:
    """The validator's exact words for every problem (empty = accepted)."""
    import reg
    r = r or reg.load(root)
    errs: list[str] = []
    if plan["kind"] == "unknown":
        return ["the ## Plan section has neither a line 'One session: <why>' nor part lines "
                "'- <name>: owns <files>; check <command>; <what to build>'"]
    if plan["kind"] == "one":
        return []
    parts = plan["parts"]
    if len(parts) < 2:
        errs.append("a plan with parts needs 2 to 5 parts; one part is 'One session: <why>'")
    if len(parts) > MAX_PARTS:
        errs.append(f"{len(parts)} parts: at most {MAX_PARTS} per member (seeding bounds); group them, or let a part "
                    "plan its own sub-parts")
    rec = load(root, mid) or {}
    mine = {p.get("member") for p in rec.get("parts", [])}
    seen: dict[str, str] = {}
    for p in parts:
        sid = slug(p["name"])
        p["member"] = sid
        if not oc.slug_ok(sid):
            errs.append(f"part '{p['name']}': the name is not usable as a member id (2-24 letters, digits or dashes, "
                        "starting with a letter; not a reserved word such as root)")
        elif sid in seen:
            errs.append(f"part '{p['name']}': the name is used twice")
        elif reg.get(r, sid) and sid not in mine:
            errs.append(f"part '{p['name']}': a member called '{sid}' already exists; choose another name")
        seen[sid] = p["name"]
        if not p["owns"]:
            errs.append(f"part '{p['name']}': no files: add 'owns <files or folder/**>'")
        if not p["check"]:
            errs.append(f"part '{p['name']}': no check: add 'check <command that proves the part works>'")
        if not p["task"]:
            errs.append(f"part '{p['name']}': say in a few words what to build")
        for g in p["owns"]:
            rg = _rel(root, g)
            if rg.startswith("/") or ".." in Path(rg).parts:
                errs.append(f"part '{p['name']}': '{g}' is outside the organism folder {root}")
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
        owns = [_rel(root, g) for g in p["owns"]]
        if p["member"] in mine:
            continue
        for c in reg.owns_conflicts(r, owns, mid):
            errs.append(f"part '{p['name']}': {c}")
    if errs:
        return errs
    total = 0
    for p in parts:
        ms = measure(root, p, plan["core"])
        p["measured"] = ms
        if ms["total"] > rm["part_max"]:
            errs.append(f"part '{p['name']}' needs about {ms['total']:,} tokens (reading {ms['read']:,} + writing "
                        f"{ms['write']:,}); one session of this model has room for about {rm['part_max']:,} per part: "
                        "split it into smaller parts (one file, or one function, each)")
        total += ms["total"]
    core_tok = _tokens_of(sorted({f for g in plan["core"] for f in files_of(root, g)}))
    whole = total - core_tok * max(0, len(parts) - 1)        # the core is read by every part, written once
    if not errs and whole <= rm["part_max"]:
        errs.append(f"the whole job needs about {whole:,} tokens and fits one session of this model (room about "
                    f"{rm['part_max']:,}): write 'One session: fits' and do it in this session (splitting costs more "
                    "than it saves here)")
    return errs


# ------------------------------------------------------------------ state
def _path(root: Path, mid: str) -> Path:
    return root / ".organism" / "run" / "plans" / f"{mid}.json"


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
    """(planner id, plan record, part) for a member that runs a part of someone's plan."""
    d = root / ".organism" / "run" / "plans"
    if not d.is_dir():
        return None
    for f in sorted(d.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for p in rec.get("parts", []):
            if p.get("member") == part_member and rec.get("status") in ("parts", "join"):
                return f.stem, rec, p
    return None


def open_parts(root: Path, mid: str) -> list[dict]:
    rec = load(root, mid) or {}
    if rec.get("status") != "parts":
        return []
    return [p for p in rec.get("parts", []) if p.get("status") in ("open", "retry")]


def waiting(root: Path, mid: str) -> bool:
    """The planner waits for its parts (the Turtle holds its join until then)."""
    return bool(open_parts(root, mid))


def denied_globs(root: Path, mid: str) -> list[str]:
    """Files the planner may not write while its parts are open (relative to the organism folder)."""
    return [_rel(root, g) for p in open_parts(root, mid) for g in p.get("owns", [])]


def opencode_deny(root: Path, mid: str) -> dict:
    """OpenCode 1.19.6 permission rules for edit/write/patch: it matches the path relative to its worktree (the git
    root, else '/') and its '*' crosses '/', so each glob is given anchored at any depth (*/<rel>) and as is.
    Verified with the pinned binary 2026-12-21: '*/part/*' refused, '/abs/part/*' did not match."""
    rules: dict[str, str] = {}
    for g in denied_globs(root, mid):
        g = g.replace("**/", "*").replace("/**", "/*").rstrip("/")
        abs_rel = str(root.resolve()).lstrip("/") + "/" + g
        for pat in (g, "*/" + g, abs_rel):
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


# ------------------------------------------------------------------ acting at the end of a session
def _organism(root: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN", "TURTLE_TICKET", "ORGANISM_SLOT_FD")}
    env["ORGANISM_ROOT"] = str(root)
    return subprocess.run([str(KIT / "bin" / "organism"), *args], env=env, capture_output=True, text=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)


def turtle_mode(root: Path) -> bool:
    try:
        return json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode") == "turtle"
    except (OSError, ValueError):
        return False


def queue_turn(root: Path, member: str, task: str, wait_pid: int | None = None) -> None:
    """The member's next session with this task. Turtle: a queue entry (the loop runs one session at a time). Organism:
    started now, or once `wait_pid` (the session runner that is ending) has exited, as run_session._continue does."""
    tf = root / ".organism" / "run" / "plans" / f"task_{member}_{oc.utc_stamp()}.md"
    tf.parent.mkdir(parents=True, exist_ok=True)
    oc.atomic_write(tf, task)
    if turtle_mode(root):
        _organism(root, "turtle", "enqueue", member, "--task-file", str(tf), "--by", "turtle")
        return
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_TURN", "ORGANISM_CONTEXT_CHAIN")}
    env.update(ORGANISM_ROOT=str(root), PG_PID=str(wait_pid or 0), PG_ORG=str(KIT / "bin" / "organism"),
               PG_MEMBER=member, PG_TASK=str(tf))
    with oc.open_append(root / "logs" / "plan_gate.log") as fh:
        subprocess.Popen(["/bin/sh", "-c", 'i=0; while [ "$PG_PID" != 0 ] && kill -0 "$PG_PID" 2>/dev/null && '
                          '[ $i -lt 600 ]; do sleep 0.2; i=$((i+1)); done; '
                          'exec "$PG_ORG" water "$PG_MEMBER" --task-file "$PG_TASK"'],
                         env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, start_new_session=True)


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


def setup_advice(root: Path, mid: str, plan: dict) -> dict | None:
    """0.1.7 A3: the job needed a split on this setup; would another model/context on this machine do it better?
    (core/model/advice.py: switch advice only from measured benchmark rows; 8K everywhere -> small steps.) Local
    engine only; never acts."""
    try:
        import reg
        if not reg.effective_pipe(reg.load(root), reg.must_get(reg.load(root), mid)).startswith("open"):
            return None
        sys.path.insert(0, str(KIT / "core" / "model"))
        import advice
        need = sum(int((p.get("measured") or {}).get("total") or 0) for p in plan["parts"]) or None
        a = advice.for_root(root, need)
        return {k: a.get(k) for k in ("advice", "text", "command")} if a.get("advice") != "none" else None
    except (Exception, SystemExit):      # noqa: BLE001  advice never blocks a plan
        return None


def apply(root: Path, mid: str, plan: dict) -> list[str]:
    """One member per part (existing ones from an earlier version of the same plan are kept). Returns problems."""
    probs = []
    rec = load(root, mid) or {}
    have = {p.get("member"): p for p in rec.get("parts", [])}
    import reg
    r = reg.load(root)
    parent = reg.must_get(r, mid)
    pdir = parent["dir"].rstrip("/")
    parts = []
    for p in plan["parts"]:
        sid = p["member"]
        owns = [_rel(root, g) for g in p["owns"]]
        if sid in have and reg.get(r, sid):
            q = have[sid]
            q.update(owns=owns, check=p["check"], task=p["task"])
            if q.get("status") in ("failed",):
                q.update(status="open", tries=0)
            parts.append(q)
            continue
        d = f"{pdir}/sub-roots/{sid}" if pdir != "." else f"sub-roots/{sid}"
        args = ["speciate", "subroot", sid, "--parent", mid, "--binder", (p["task"] or p["name"])[:280],
                "--task", part_task(root, mid, plan, p)]
        for g in owns + [f"{d}/**"]:
            args += ["--owns", g]
        cp = _organism(root, *args)
        if cp.returncode != 0:
            probs.append(f"part '{p['name']}': {(cp.stderr or cp.stdout).strip()[-300:]}")
            continue
        parts.append({"name": p["name"], "member": sid, "owns": owns, "check": p["check"], "task": p["task"],
                      "status": "open", "tries": 0, "measured": p.get("measured")})
    if probs:
        return probs
    rec.update(member=mid, status="parts", hash=plan["hash"], core=plan["core"], parts=parts,
               applied_at=oc.utc_now(), invalid=0, advice=setup_advice(root, mid, plan))
    save(root, mid, rec)
    _emit(root, "plan_applied", member=mid, parts=[p["member"] for p in parts])
    if not turtle_mode(root):      # the organism runs the parts in parallel; the Turtle's loop picks up the seed walls
        for p in parts:
            if p["status"] == "open":
                queue_turn(root, p["member"], "Process your seed wall: build your part.")
    return []


def run_check(root: Path, part: dict) -> tuple[bool, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TURTLE_", "ORGANISM_SLOT"))}
    try:
        cp = subprocess.run(part["check"], shell=True, cwd=str(root), env=env, capture_output=True, text=True,
                            timeout=CHECK_TIMEOUT, stdin=subprocess.DEVNULL)
        out = ((cp.stdout or "") + (cp.stderr or ""))[-1500:]
        return cp.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, f"the check ran longer than {CHECK_TIMEOUT} s"
    except OSError as e:
        return False, str(e)


def join_lines(root: Path, mid: str) -> list[str]:
    """For the planner's prompt (both run modes): the parts' results once all have ended."""
    rec = load(root, mid) or {}
    if rec.get("status") != "join":
        return []
    rows = [f"  - {p['name']} ({p['member']}): {'check passed' if p.get('status') == 'done' else 'FAILED: ' + (p.get('last_check') or '')[-200:]}"
            for p in rec.get("parts", [])]
    return ["- YOUR PLAN'S PARTS HAVE ENDED (the harness ran each part's check):", *rows,
            "  Join them now: read only what the join needs, run the check of the whole job, fix small seams. A part "
            "that failed: fix it if small, or write a new ## Plan for what is left. Then mark the plan done in "
            "HANDOFF.md ('Plan: done')."]


def plan_lines(root: Path, mid: str) -> list[str]:
    """Prompt lines about this member's plan state (planner waiting/joining, or a part's own role)."""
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


def at_session_end(root: Path, mid: str, ho_text: str | None, outcome: str, rm: dict | None, runner_pid: int,
                   before: dict | None = None) -> dict:
    """Called by run_session.py when a session ends (both run modes). Returns what happened:
    {action: none|one|retry|fallback|applied|check_passed|check_failed|part_failed|joined, ...,
     takes_over: bool (the parts carry the work on: no context continuation of the planner)}."""
    res: dict = {"action": "none", "takes_over": False}
    rec = load(root, mid)
    # 1. the planner wrote part files while its parts were open (bash, or a tool OpenCode did not stop)
    if before is not None and rec and rec.get("status") == "parts":
        after = snapshot(root, denied_globs(root, mid))
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        if changed:
            rec["violations"] = (rec.get("violations", []) + changed)[-20:]
            save(root, mid, rec)
            _emit(root, "plan_owner_wrote_part", member=mid, files=changed[:10])
            res["violations"] = changed
    # 2. a part's session ended: run its check
    own = owner_of(root, mid)
    if own and outcome in ("ok", "crash", "unknown"):      # the session worked (a provider failure did nothing)
        pm, prec, part = own
        if part.get("status") in ("open", "retry"):
            ok, out = run_check(root, part)
            part["last_check"] = out
            part["tries"] = int(part.get("tries", 0)) + (0 if ok else 1)
            if ok:
                part["status"] = "done"
                res.update(action="check_passed", part=mid)
            elif part["tries"] <= RETRIES:
                part["status"] = "retry"
                res.update(action="check_failed", part=mid)
                queue_turn(root, mid, f"The harness ran your part's check `{part['check']}` and it failed "
                                      f"(try {part['tries']} of {RETRIES + 1}). Output (end):\n{out}\nFix it and run "
                                      "the check again before you end.", wait_pid=runner_pid)
            else:
                part["status"] = "failed"
                res.update(action="part_failed", part=mid)
            if all(p.get("status") in ("done", "failed") for p in prec["parts"]):
                prec["status"] = "join"
                prec["parts_ended_at"] = oc.utc_now()
                _emit(root, "plan_parts_ended", member=pm,
                      done=[p["member"] for p in prec["parts"] if p.get("status") == "done"])
                if not turtle_mode(root):        # the Turtle releases the planner's held join by itself
                    queue_turn(root, pm, "Your plan's parts have ended: join them (see the plan lines above).")
            save(root, pm, prec)
            _emit(root, "plan_part_checked", member=mid, planner=pm, passed=ok)
    # 3. the planner's own plan
    if rec and rec.get("status") == "join" and outcome not in ("stopped",):
        sec = section(ho_text or "") or ""
        if re.search(r"(?i)\bplan\s*:\s*done\b", ho_text or "") or outcome == "ok":
            rec["status"] = "joined"
            rec["joined_at"] = oc.utc_now()
            save(root, mid, rec)
            res["action"] = "joined"
            _emit(root, "plan_joined", member=mid)
        if not sec:
            return res
    plan = parse(ho_text or "")
    if not plan or outcome == "stopped" or rm is None:
        return res
    rec = load(root, mid) or {}
    if plan["hash"] == rec.get("hash") and rec.get("status") in ("parts", "join", "joined", "one", "fallback"):
        if rec.get("status") == "parts":
            res["takes_over"] = True
        return res
    if plan["kind"] == "parts" and rec.get("status") in ("parts",) and \
            {slug(p["name"]) for p in plan["parts"]} == {p["member"] for p in rec.get("parts", [])}:
        res["takes_over"] = True       # the same parts, re-worded: the running plan stays
        return res
    if rec.get("status") == "joined" and re.search(r"(?i)\bplan\s*:\s*done\b", ho_text or ""):
        return res
    errs = validate(root, mid, plan, rm)
    if not errs and plan["kind"] == "one":
        rec.update(member=mid, status="one", hash=plan["hash"], why=plan["why"], at=oc.utc_now(), invalid=0)
        save(root, mid, rec)
        res["action"] = "one"
        return res
    if not errs:
        probs = apply(root, mid, plan)
        if not probs:
            res.update(action="applied", takes_over=True, parts=[p["member"] for p in plan["parts"]])
            return res
        errs = probs
    n = int(rec.get("invalid", 0)) + 1
    rec.update(member=mid, hash=plan["hash"], invalid=n, last_errors=errs, at=oc.utc_now(),
               status="fallback" if n > PLAN_RETRIES else "invalid")
    save(root, mid, rec)
    _emit(root, "plan_refused", member=mid, errors=errs[:5], fallback=n > PLAN_RETRIES)
    if n > PLAN_RETRIES:
        res.update(action="fallback", errors=errs)
        return res
    res.update(action="retry", errors=errs, takes_over=True)
    queue_turn(root, mid, "The harness did not accept the ## Plan in your HANDOFF.md:\n" + "\n".join(f"- {e}" for e in errs)
               + "\nFix only the ## Plan section (keep everything else), then end. If the job fits one session, write "
                 "'One session: <why>' and do it.", wait_pid=runner_pid)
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
