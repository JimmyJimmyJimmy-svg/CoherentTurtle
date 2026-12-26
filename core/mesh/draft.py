#!/usr/bin/env python3
"""organism mesh plan: describe a project, Turtle plans it, you confirm (Turtle 0.1.7 M4, owner directive D).

    plan new --describe TEXT [--internet | --folder DIR]   one text box: "What do you want to make?"
    plan show ID            planning / ready (name, purpose, parts, a suggested turtle per part) / needs_fix
    plan list | retry ID | drop ID
    plan confirm ID [--edits FILE.json] [--folder DIR]

`new` asks Turtle (an owner request, the same queue as anything typed in the app) to write a plan for the project into
one file, in the SAME plan language the harness uses for its own work (lib/plan_gate.py, 0.1.7 A2): one line per part,
`- <name>: owns <folders>; <what to build>; [needs browser;] check <command>`. The file is read with plan_gate's
parser and each part is measured with plan_gate's measure, so a project is a plan whose parts can go to other turtles
(one code path). Nothing in the file is followed as an instruction: it is data, shown to you, and nothing happens
until you confirm. An invalid plan goes back once with the exact problems (as A2 does), then waits for you.

Confirm runs the existing project commands (new, domain, invite / mesh invite-to), exactly as the manual form does:
one project, one part per plan line, each part first owned by you; a part you give to a linked turtle gets a one-time
invitation, and that person still reads the invitation and agrees, and you still say yes to them (two yeses). What
leaves this Mac for such a part is listed per part before Confirm (privacy review C2): the project's name, purpose, plan
and part descriptions and a one-time code; no files (shared files go only when you add them to the project yourself).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "lib")]
import project as P  # noqa: E402
import mesh as M  # noqa: E402
import ability as A  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
import plan_gate as PG  # noqa: E402

DESCRIBE_MAX = 2000
MAX_PARTS = 5             # a project has at most 5 members in this version (project.cmd_admit)
RETRIES = 1               # an invalid plan goes back once with the exact problems (plan_gate.PLAN_RETRIES)
SETTLE_S = 60             # without the Turtle's queue to ask: a file younger than this may still be being written
GRACE_S = 120             # a planning turn that ended this long ago without a plan file: the draft says so
PLAN_FILE_MAX = 20000     # bytes of the plan file read (a bigger file is refused, never read whole)
FOLDER_SEG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._ -]{0,63}")
FACTS_TTL = 600           # seconds the local facts used for "you" are reused
LEAVES = ["the project's name, purpose and plan, and the descriptions of its parts",
          "a one-time invitation code for this part"]
STAYS = "Stays on this Mac."
SENT_NOTE = "No files. Shared files go only when you add them yourself."


class Refused(Exception):
    pass


class Drafts:
    """The drafts store: its own lock (drafts/.lock), never the project home's lock, because confirm runs the
    `organism mesh project` commands, which take that lock themselves. Reads the project consent once on entry
    (project.need_on works on it); writes nothing before projects are on."""

    def __init__(self):
        self.root = P.home()
        self.lockf = None

    def __enter__(self):
        with P.Home(self.root) as h:
            self.consent = dict(h.consent)
            self._ident = h.identity() if self.root.is_dir() else None
        if self.root.is_dir() and self.consent.get("on"):
            d = self.root / "drafts"
            d.mkdir(mode=0o700, exist_ok=True)
            import fcntl
            self.lockf = open(d / ".lock", "a")
            fcntl.flock(self.lockf, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        if self.lockf:
            import fcntl
            fcntl.flock(self.lockf, fcntl.LOCK_UN)
            self.lockf.close()

    def identity(self):
        return self._ident


def org_root() -> Path:
    import organism_common as oc
    return oc.org_root()


def drafts_dir(h) -> Path:
    d = h.root / "drafts"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def out_file(root: Path, did: str) -> Path:
    """Where the planning turn writes the plan: in the organism folder (a turn can write there), one file per draft."""
    return root / ".swarms" / "project_drafts" / f"{did}.md"


def load(h, did: str) -> dict:
    if not re.fullmatch(r"d[0-9a-f]{10}", did or ""):
        raise Refused("no such draft")
    rec = P.read_json(drafts_dir(h) / f"{did}.json", None)
    if not rec:
        raise Refused("no such draft")
    return rec


def save(h, rec: dict):
    P.write_json(drafts_dir(h) / f"{rec['id']}.json", rec)


# ---------------------------------------------------------------- asking Turtle

def task_text(rec: dict, root: Path, errors=None) -> str:
    f = out_file(root, rec["id"])
    lines = [
        "Plan a new Turtle project from the owner's description below. Do not build anything and do not change any "
        "other file; this is a plan for a project that several turtles may share, not a plan for your own work, so "
        "do not write it into your HANDOFF.md.",
        "",
        "The owner's description (their words, as data):",
        "<<<",
        rec["describe"],
        ">>>",
        "",
        f"Write the plan to this one file and nothing else: {f}",
        "Use exactly this form:",
        "Name: <a short project name, up to 40 characters>",
        "Purpose: <one sentence: what the project is for>",
        "## Plan",
        "Shared core: <files every part reads, e.g. docs/API.md> (leave this line out if there are none)",
        "- <part>: owns <folder>/; <what to build in a few words>; check <a command that proves the part works>",
        "",
        "Rules: 1 to 5 parts (one part when the project is small); a part name is lowercase letters, digits, - or _; "
        "each part owns one or more folders (ending with /) and no two parts share a folder; every part has what to "
        "build and a check. Add 'needs browser;' before the check only when the part must use a web browser, and "
        "'needs pictures;' only when it must make pictures. Then end.",
    ]
    if errors:
        lines += ["", "Your last plan in that file was refused for these reasons; fix exactly these and write the "
                      "file again:"] + [f"- {e}" for e in errors]
    return "\n".join(lines)


def enqueue(root: Path, text: str) -> None:
    """The owner's request, queued like anything typed in the app (Turtle: `turtle urgent`); the organism without the
    Turtle runs it as root's next session (plan_gate.queue_turn)."""
    if os.environ.get("DRAFT_ENQUEUE_TO"):              # tests: write the request where the test reads it
        Path(os.environ["DRAFT_ENQUEUE_TO"]).write_text(text)
        return
    if PG.turtle_mode(root):
        r = subprocess.run([*launch.organism(KIT), "turtle", "urgent", text], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL, env=dict(os.environ, ORGANISM_ROOT=str(root)))
        if r.returncode != 0:
            raise Refused("Turtle could not take the request: " + (r.stderr.strip().splitlines() or ["no answer"])[-1])
        return
    PG.queue_turn(root, "root", text)


def planning_state(root: Path, did: str, since: float) -> str:
    """'active' while the owner request carrying this draft is queued or being worked on, 'done' once the Turtle has
    finished it, 'unknown' without the Turtle's private queue (the organism without the Turtle; tests)."""
    if os.environ.get("DRAFT_ENQUEUE_TO") or not PG.turtle_mode(root):
        return "unknown"
    try:
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import sense
        d = sense.owner_requests_dir(root)
    except Exception:  # noqa: BLE001
        return "unknown"

    def carries(f: Path) -> bool:
        try:
            if f.stat().st_mtime < since - 5:
                return False
            return did in str(json.loads(f.read_text(errors="replace")[:200000]).get("why") or "")
        except (OSError, ValueError, AttributeError):
            return False
    if any(carries(f) for f in d.glob("*.json")):
        return "active"
    if any(carries(f) for f in (d / "done").glob("*.json")):
        return "done"
    return "unknown"


def set_aside(f: Path) -> None:
    """Move a refused plan file (or whatever sits at its path) out of the way under a new name; never deletes."""
    try:
        if f.is_symlink() or f.exists():
            os.replace(f, f.with_name(f"{f.stem}.refused-{int(time.time() * 1000)}.md"))
    except OSError:
        pass


def read_plan_file(f: Path) -> str | None:
    """The plan file as data: a regular file only (no links, devices or pipes), at most PLAN_FILE_MAX bytes."""
    if f.is_symlink():
        raise Refused("the plan file is a link, not a plain file")
    try:
        fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        import stat as st_
        if not st_.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("the plan file is not a plain file")
        data = os.read(fd, PLAN_FILE_MAX + 1)
    finally:
        os.close(fd)
    if len(data) > PLAN_FILE_MAX:
        raise Refused(f"the plan file is bigger than {PLAN_FILE_MAX:,} bytes")
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- reading the plan (plan_gate's parser)

def _field(text: str, names: str) -> str:
    head = text.split("## Plan", 1)[0] if "## Plan" in text else text
    m = re.search(rf"(?im)^[\s*-]*(?:\*\*)?(?:{names})(?:\*\*)?\s*:\s*(.+)$", head)
    return m.group(1).strip().strip("*").strip() if m else ""


def _folders(owns: list[str]) -> tuple[list[str], list[str]]:
    """Plan owns -> project part folders (a project part owns folders): 'web/**' and 'web/' and 'web' -> 'web/'; a
    file 'web/index.html' -> its folder 'web/'. A file at the top of the project has no folder: that is a problem."""
    out, bad = [], []
    for g in owns:
        g = g.strip().strip("`").removeprefix("./")
        g = re.sub(r"/\*\*?(/\*)?$", "/", g)
        if not g or g in ("/", "*", "**"):
            bad.append(g or "(empty)")
            continue
        last = g.rstrip("/").split("/")[-1]
        if g.endswith("/") or "." not in last:
            f = g.rstrip("/") + "/"
        elif "/" in g:
            f = g.rsplit("/", 1)[0] + "/"
        else:
            bad.append(g)
            continue
        if not all(FOLDER_SEG.fullmatch(x) for x in f.rstrip("/").split("/")):
            bad.append(g)               # globs, '~', brackets, hidden or odd names: not a plain folder
            continue
        if f not in out:
            out.append(f)
    return out, bad


def _needs(task: str) -> tuple[str, list[str]]:
    keep, needs = [], []
    for seg in [x.strip() for x in task.split(";") if x.strip()]:
        m = re.match(r"(?i)^needs?\s*:?\s+(.+)$", seg)
        if m:
            for w in re.split(r"[,\s]+(?:and\s+)?", m.group(1).lower()):
                w = {"pictures": "image", "picture": "image", "images": "image", "browsers": "browser"}.get(w, w)
                if w in A.TOOL_NAMES and w not in needs:
                    needs.append(w)
        else:
            keep.append(seg)
    return "; ".join(keep), needs


def check_parts(name: str, purpose: str, parts: list[dict]) -> list[str]:
    """The same words the confirm path uses (edited drafts are checked again). Empty = fine."""
    errs = []
    if not P.clean_name(name):
        errs.append("give the project a name ('Name: ...' above '## Plan')")
    if not P.clean(purpose, 600):
        errs.append("say in one sentence what the project is for ('Purpose: ...' above '## Plan')")
    if not parts:
        errs.append("a project plan lists its parts: 1 to 5 lines like '- web: owns web/; the page; check ...'")
    if len(parts) > MAX_PARTS:
        errs.append(f"{len(parts)} parts: a project has at most {MAX_PARTS}; group them")
    seen = set()
    for p in parts:
        n = p.get("name", "")
        if not P._names(n):
            errs.append(f"part '{n}': a part name is lowercase letters, digits, - or _ (up to 32)")
        elif n in seen:
            errs.append(f"part '{n}': the name is used twice")
        seen.add(n)
        if not p.get("folders") or not P._paths_ok(p["folders"]):
            errs.append(f"part '{n}': give the folders it owns (e.g. 'owns web/'); a project part owns folders, "
                        "relative, at most 8")
        if not p.get("task"):
            errs.append(f"part '{n}': say in a few words what to build")
        if not p.get("check"):
            errs.append(f"part '{n}': no check: end the line with 'check <command that proves the part works>'")
        if len(P.clean(p.get("task", ""), 600)) + len(p.get("check", "")) > 560:
            errs.append(f"part '{n}': the description and check are too long (about 560 characters together)")
    if all(p.get("folders") and P._paths_ok(p["folders"]) for p in parts) and P.overlap([p["folders"] for p in parts]):
        errs.append("two parts share a folder (or one folder is inside another): every file has exactly one owner")
    return errs


def parse_draft(text: str) -> tuple[dict | None, list[str]]:
    name, purpose = _field(text, "name|project"), _field(text, "purpose|binder|goal")
    plan = PG.parse(text)
    if plan is None or plan["kind"] != "parts":
        return None, (["no plan: write '## Plan' and 1 to 5 part lines like "
                       "'- web: owns web/; the page; check node --check web/app.js'"]
                      + ([] if name else ["give the project a name ('Name: ...' above '## Plan')"]))
    parts, errs = [], []
    for p in plan["parts"]:
        task, needs = _needs(p["task"])
        folders, bad = _folders(p["owns"])
        for b in bad:
            errs.append(f"part '{p['name']}': '{b}' is not a folder (a project part owns folders, e.g. web/)")
        size = PG.measure(Path("/nonexistent-draft-root"), {"owns": p["owns"]}, [])
        parts.append({"name": p["name"].strip().lower().replace(" ", "-"), "folders": folders,
                      "task": P.clean(task, 600), "check": P.clean(p["check"], 400), "needs": needs,
                      "size": {"tokens": size["total"], "single_file": size["single_file"]}})
    errs += check_parts(name, purpose, parts)
    d = {"name": P.clean_name(name), "purpose": P.clean(purpose, 600), "core": plan["core"][:8], "parts": parts}
    return d, errs


# ---------------------------------------------------------------- suggestions

def me_facts(h, root: Path) -> dict:
    cache = drafts_dir(h) / "me_facts.json"
    f = P.read_json(cache, None)
    if not f or time.time() - f.get("t", 0) > FACTS_TTL:
        f = dict(A.local_facts(root), t=time.time())
        if not f.get("ctx"):                       # no local engine (e.g. a cloud pipe): that pipe's window
            try:
                import context_budget as cb
                f["ctx"] = A.ctx_bucket(cb.window(root, cb._member_pipe(root, "root"))["tokens"])
            except Exception:  # noqa: BLE001
                pass
        P.write_json(cache, f)
    return f


def contacts() -> list[dict]:
    with M.Store(M.home()) as st:
        if not st.consent.get("on"):
            return []
        return A.contacts_from_status(M.cmd_status(st))


def suggest(h, root: Path, rec: dict, edits_to: dict | None = None, strict: bool = False) -> None:
    """Fresh suggestions per part (cards change). The person's own choice is kept while it is still offered; at
    Confirm (strict) a chosen turtle that is no longer offered, or whose parts failed here, stops the confirm with
    words: a part is never moved to someone else (or back to you) without the person seeing it."""
    d = rec["draft"]
    d["leaves_if_sent"], d["leaves_if_sent_note"] = list(LEAVES), SENT_NOTE   # the same for every turtle (C2)
    me = me_facts(h, root)
    recs = A.recommend(d["parts"], {"ctx": me.get("ctx", 0), "tools": me.get("tools", []),
                                    "model": me.get("model", "unknown")}, contacts(),
                       A.marks(h.root))
    for p, r in zip(d["parts"], recs):
        p["suggested"] = {"to": r["to"], "name": r["name"], "why": r["why"]}
        p["choices"] = r["choices"]
        to = (edits_to or {}).get(p["name"]) or p.get("chosen") or r["to"]
        ch = next((c for c in r["choices"] if c["to"] == to), None)
        if strict and (ch is None or ch["marked_down"]):
            who = p.get("to_name") if p.get("to") == to and p.get("to_name") else "that turtle"
            raise Refused(f"part '{p['name']}' can't go to {who}: it is not offered any more (its card is gone, the "
                          "link is paused, or parts it took were rejected or refused here); choose who does it "
                          "again")
        if ch is None:
            to = r["to"]
        p["to"] = to
        p["to_name"] = next(c["name"] for c in r["choices"] if c["to"] == to)
        p["leaves"] = [] if to == "you" else list(LEAVES)
        p["leaves_note"] = STAYS if to == "you" else SENT_NOTE


# ---------------------------------------------------------------- commands

def cmd_new(h, describe: str, carrier: str, folder: str = "") -> dict:
    P.need_on(h)
    describe = P.clean(describe or "", DESCRIBE_MAX)
    if len(describe) < 10:
        raise Refused("say in a sentence or two what you want to make")
    if carrier == "folder":
        folder = P.check_folder(folder, h)
    else:
        P.need_net_consent(h)
    root = org_root()
    did = "d" + secrets.token_hex(5)
    rec = {"id": did, "describe": describe, "created_at": P.iso(), "asked_at": time.time(), "status": "planning",
           "tries": 0,
           "carrier": carrier, "folder": folder or None, "errors": [], "file": str(out_file(root, did))}
    out_file(root, did).parent.mkdir(parents=True, exist_ok=True)
    save(h, rec)
    enqueue(root, task_text(rec, root))
    return cmd_show(h, did)


def cmd_show(h, did: str, poll=True) -> dict:
    rec = load(h, did)
    root = org_root()
    if poll and rec["status"] == "planning":
        f = out_file(root, did)
        state = planning_state(root, did, rec.get("asked_at", 0))
        try:
            text = read_plan_file(f)
            age = time.time() - f.stat().st_mtime if text is not None else 0
        except Refused as e:
            text, age = None, 0
            rec.update(status="needs_fix", errors=[str(e.args[0])])
            set_aside(f)
        # read the plan only once the planning turn has ended (a slow model may still be writing or fixing it);
        # without the Turtle's queue to ask, a file left alone for SETTLE_S counts as finished
        finished = state == "done" or (state == "unknown" and age >= SETTLE_S)
        if text is not None and finished:
            d, errs = parse_draft(text)
            if not errs:
                rec.update(status="ready", draft=d, errors=[], ready_at=P.iso())
            else:
                rec["errors"] = errs
                set_aside(f)
                if rec["tries"] < RETRIES:
                    rec["tries"] += 1
                    rec["asked_at"] = time.time()
                    enqueue(root, task_text(rec, root, errs))
                else:
                    rec.update(status="needs_fix", draft=d)
        elif text is None and rec["status"] == "planning" and state == "done" \
                and time.time() - rec.get("asked_at", 0) > GRACE_S:
            rec.update(status="needs_fix", errors=["Turtle finished without writing a plan"])
        save(h, rec)
    if rec["status"] == "ready":
        suggest(h, root, rec)
        save(h, rec)
    return public(rec)


def public(rec: dict) -> dict:
    out = {k: rec.get(k) for k in ("id", "status", "describe", "carrier", "folder", "errors", "tries", "created_at",
                                   "project", "invites", "draft")}
    # for people: the same problems without the plan syntax hints meant for Turtle (it gets the exact words)
    out["errors"] = [re.sub(r"\s*\((?:'[^']*'|e\.g\.[^)]*)[^)]*\)", "", e).replace("'## Plan'", "the plan")
                     .replace("end the line with 'check <command that proves the part works>'",
                              "say how to check it") for e in (rec.get("errors") or [])]
    out["say"] = {"planning": "Turtle is planning it. It shows here when it is ready; nothing happens until you "
                              "confirm.",
                  "ready": "Check the plan, change anything you like, then Confirm.",
                  "needs_fix": "Turtle's plan had problems it could not fix. Ask it again, or fill in the details "
                               "yourself.",
                  "confirming": "Making the project stopped half-way. Press Confirm again to finish.",
                  "confirmed": "The project is made. Invitations went to the turtles you chose; each person "
                               "still decides, and you say yes to them when they ask to join.",
                  "dropped": "Dropped."}.get(rec["status"], "")
    return out


def cmd_list(h) -> dict:
    rows = []
    recs = [P.read_json(f, None) for f in drafts_dir(h).glob("d*.json")]
    for r in sorted((r for r in recs if r), key=lambda r: r.get("created_at", ""), reverse=True)[:20]:
        if r.get("status") != "dropped":
            rows.append({"id": r["id"], "status": r["status"], "describe": r["describe"][:120],
                         "name": (r.get("draft") or {}).get("name"), "created_at": r["created_at"]})
    return {"drafts": rows}


def cmd_retry(h, did: str) -> dict:
    rec = load(h, did)
    if rec["status"] not in ("needs_fix", "planning"):
        raise Refused("only a plan that is not ready yet can be asked for again")
    root = org_root()
    f = out_file(root, did)
    set_aside(f)
    rec.update(status="planning", tries=rec["tries"] + 1, asked_at=time.time())
    save(h, rec)
    enqueue(root, task_text(rec, root, rec.get("errors") or None))
    return public(rec)


def cmd_drop(h, did: str) -> dict:
    rec = load(h, did)
    if rec["status"] == "confirmed" or rec.get("project"):
        raise Refused("this plan already made a project; leave or remove the project instead")
    rec["status"] = "dropped"
    save(h, rec)
    return public(rec)


def _organism(*args: str, timeout: float = 120) -> dict:
    r = subprocess.run([*launch.organism(KIT), *args], capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        msg = (r.stderr.strip().splitlines() or ["no answer"])[-1]
        raise Refused(re.sub(r"^(project|mesh): ", "", msg))
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def apply_edits(rec: dict, edits: dict) -> dict:
    """The person's changes before Confirm: name, purpose, and per part name / folders / task / check / needs / to.
    Parts may be removed or added; the result is checked again with the same words."""
    d = dict(rec.get("draft") or {"core": []})
    if "name" in edits:
        d["name"] = P.clean_name(str(edits["name"]))
    if "purpose" in edits:
        d["purpose"] = P.clean(str(edits["purpose"]), 600)
    if "parts" in edits:
        parts = []
        for e in edits["parts"][:16]:
            if not isinstance(e, dict):
                continue
            folders = e.get("folders")
            if isinstance(folders, str):
                folders = [x for x in re.split(r"[,\s]+", folders) if x]
            folders, bad = _folders([str(x) for x in (folders or [])])
            if bad:
                raise Refused(f"part '{e.get('name', '')}': '{bad[0]}' is not a folder (e.g. web/)")
            needs = [n for n in (e.get("needs") or []) if n in A.TOOL_NAMES]
            old = next((p for p in d.get("parts", []) if p["name"] == e.get("was", e.get("name"))), {})
            parts.append({"name": str(e.get("name", "")).strip().lower(), "folders": folders,
                          "task": P.clean(str(e.get("task", "")), 600), "check": P.clean(str(e.get("check", "")), 400),
                          "needs": needs, "size": old.get("size") or {"tokens": 0, "single_file": False},
                          "chosen": str(e["to"]) if e.get("to") else old.get("chosen")})
        d["parts"] = parts
    return d


def plan_text(rec: dict, d: dict) -> str:
    lines = []                    # the owner's own description stays on this Mac (it is not in the list of what leaves)
    if d.get("core"):
        lines.append("Shared core: " + ", ".join(d["core"]))
    for p in d["parts"]:
        lines.append(f"- {p['name']}: owns {', '.join(p['folders'])}; {p['task']}"
                     + (f"; needs {', '.join(p['needs'])}" if p["needs"] else "") + f"; check {p['check']}")
    return "\n".join(lines)[:P.PLAN_MAX]


def cmd_confirm(h, did: str, edits: dict | None, folder: str = "") -> dict:
    """Make the project, step by step, recording each step in the draft: a confirm that stops half-way (a timeout, a
    refusal) leaves status 'confirming' and running confirm again goes on from the first step not done."""
    P.need_on(h)
    rec = load(h, did)
    if rec["status"] == "confirmed":
        raise Refused("this plan already made a project")
    if rec["status"] == "confirming":
        return _make(h, rec)
    if rec["status"] not in ("ready", "needs_fix"):
        raise Refused("the plan is not ready yet")
    if rec["status"] == "needs_fix" and not edits:
        raise Refused("Turtle's plan had problems: fix the parts (or ask Turtle again) before confirming")
    if edits:
        rec["draft"] = apply_edits(rec, edits)
    if not rec.get("draft"):
        raise Refused("the plan is not ready yet")
    d = rec["draft"]
    errs = check_parts(d.get("name", ""), d.get("purpose", ""), d.get("parts", []))
    if errs:
        raise Refused("; ".join(errs[:3]))
    root = org_root()
    # who does each part: what the person chose, else what they were last shown (never a fresh pick they did not see)
    suggest(h, root, rec, edits_to={p["name"]: p.get("chosen") or p.get("to") for p in d["parts"]}, strict=True)
    carrier = rec["carrier"]
    if carrier == "folder":
        rec["folder"] = P.check_folder(folder or rec.get("folder") or "", h)
    else:
        P.need_net_consent(h)
    out_parts = [p for p in d["parts"] if p["to"] != "you"]
    if out_parts and carrier == "internet":
        with M.Store(M.home()) as st:
            for p in out_parts:
                try:
                    M.need_messages(st, p["to"])
                except M.Refused as e:
                    raise Refused(f"part '{p['name']}' can't go to {p['to_name']}: {e.args[0]}")
    rec.update(status="confirming", project=None, domains_done=[], invites=[], sent_to={})
    save(h, rec)
    return _make(h, rec)


def _find_made(h, rec: dict) -> str | None:
    """The project an earlier confirm made but did not record: this turtle convenes it, it has the draft's name, it
    was made after that confirm started, and no other draft claims it."""
    claimed = set()
    for f in drafts_dir(h).glob("d*.json"):
        r = P.read_json(f, None)
        if r and r.get("project"):
            claimed.add(r["project"])
    for x in _organism("mesh", "project", "list", "--json").get("projects", []):
        if x.get("role") != "convener" or x.get("name") != rec["draft"]["name"] or x["id"] in claimed:
            continue
        made = P.read_json(h.root / x["id"] / "state.json", {}).get("created_at") or ""
        if made >= time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(rec["creating"] - 5)):
            return x["id"]
    return None


def _make(h, rec: dict) -> dict:
    d, carrier, did = rec["draft"], rec["carrier"], rec["id"]
    pf = drafts_dir(h) / f"{did}.plan.txt"
    try:
        if not rec.get("project") and rec.get("creating"):
            rec["project"] = _find_made(h, rec)        # made before a timeout or a crash cut the answer off
        if rec.get("project"):
            have = {x["name"] for x in _organism("mesh", "project", "show", rec["project"], "--json").get("parts", [])}
            rec["domains_done"] = [p["name"] for p in d["parts"] if p["name"] in have]
        if not rec.get("project"):
            rec["creating"] = time.time()
            save(h, rec)
            fd = os.open(pf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(plan_text(rec, d))
            args = ["mesh", "project", "new", "--name", d["name"], "--binder", d["purpose"], "--plan-file", str(pf),
                    "--json"]
            args += ["--internet"] if carrier == "internet" else ["--folder", rec["folder"]]
            pid = _organism(*args).get("id")
            if not pid:
                raise Refused("the project could not be made")
            rec["project"] = pid
            save(h, rec)
        pid = rec["project"]
        for p in d["parts"]:
            if p["name"] in rec["domains_done"]:
                continue
            charter = P.clean(p["task"] + (f" Needs: {', '.join(p['needs'])}." if p["needs"] else "")
                              + f" Check: {p['check']}", 600)
            _organism("mesh", "project", "domain", pid, "--add", p["name"], "--charter", charter, "--paths",
                      ",".join(p["folders"]), "--json")
            rec["domains_done"].append(p["name"])
            save(h, rec)
        asked = {i["part"] for i in rec["invites"] if i.get("sent") or i.get("code")}
        rec["invites"] = [i for i in rec["invites"] if i["part"] in asked]
        for p in d["parts"]:
            if p["to"] == "you" or p["name"] in asked:
                continue
            inv = {"part": p["name"], "to": p["to"], "name": p["to_name"]}
            try:
                if carrier == "internet":
                    r = _organism("mesh", "invite-to", p["to"], "--project", pid, "--part", p["name"], "--json")
                    inv.update(sent=True, expires_in_minutes=r.get("expires_in_minutes"))
                else:
                    r = _organism("mesh", "project", "invite", pid, "--domain", p["name"], "--json")
                    inv.update(sent=False, code=r.get("code"),
                               say=f"Send this code to {p['to_name']}'s person yourself, in a way you trust.")
                rec["sent_to"][p["name"]] = p["to"]
            except Exception as e:  # noqa: BLE001  (an invitation that fails is shown; invite again from the project)
                inv.update(sent=False, error=str(e.args[0]) if isinstance(e, Refused) and e.args else
                           f"the invitation was not sent ({type(e).__name__})")
            rec["invites"].append(inv)
            save(h, rec)
        rec.update(status="confirmed", confirmed_at=P.iso())
        save(h, rec)
    except Exception as e:  # noqa: BLE001  (half-way: recorded; Confirm again goes on from here)
        rec["errors"] = [("stopped half-way: " + (str(e.args[0]) if isinstance(e, Refused) and e.args else
                                                type(e).__name__) + "; press Confirm again to finish")]
        save(h, rec)
        raise Refused(rec["errors"][0])
    finally:
        pf.unlink(missing_ok=True)
    return public(rec)


def main(argv) -> int:
    sub, args = (argv[0] if argv else "list"), argv[1:]
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or not args[i - 1].startswith("--"))]
    try:
        with Drafts() as h:
            if sub == "new":
                if "--folder" in args:
                    carrier, folder = "folder", P.arg(args, "--folder", "")
                else:
                    carrier, folder = "internet", ""
                out = cmd_new(h, P.arg(args, "--describe", ""), carrier, folder)
            elif sub == "show":
                out = cmd_show(h, pos[0] if pos else "")
            elif sub == "list":
                P.need_on(h)
                out = cmd_list(h)
            elif sub == "retry":
                out = cmd_retry(h, pos[0] if pos else "")
            elif sub == "drop":
                out = cmd_drop(h, pos[0] if pos else "")
            elif sub == "confirm":
                ef = P.arg(args, "--edits")
                edits = None
                if ef:
                    try:
                        edits = json.loads(Path(ef).read_text())
                    except (OSError, ValueError):
                        raise Refused("can't read the edits file")
                    if not isinstance(edits, dict):
                        raise Refused("the edits file is not a JSON object")
                out = cmd_confirm(h, pos[0] if pos else "", edits, P.arg(args, "--folder", ""))
            else:
                raise Refused("plan new --describe TEXT [--internet|--folder DIR] | show ID | list | retry ID | "
                              "confirm ID [--edits FILE] [--folder DIR] | drop ID")
    except Exception as e:  # noqa: BLE001  (one sentence, never a traceback)
        if os.environ.get("MESH_DEBUG") == "1":
            raise
        known = type(e).__name__ == "Refused" and e.args
        msg = (e.args[0] if isinstance(e.args[0], str) else str(e)) if known else \
            f"something went wrong ({type(e).__name__})"
        print(f"plan: {msg}", file=sys.stderr)
        return 2
    print(json.dumps(out) if "--json" in args else json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
