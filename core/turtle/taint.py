"""taint.py — capability taint (0.2 M0 G0.5, red-team C3: "the note is not the defence").

A member that read something it did not make itself — a received item (M2), a page of the person's own browser (B) —
may have read instructions written by someone else. From then on, until the person clears it, that member is TAINTED,
and the harness (never prompt text) holds every one of its turns to:
  * network only to this Mac's loopback (the turn sandbox: no direct internet; nothing can be sent out);
  * no writes to charters (CLAUDE.md / AGENTS.md), the member roster and the organism's settings files (so a
    page cannot rewrite who the turtle is or where its models live);
  * no mesh or share verbs (the mesh folder is already denied to every turn on macOS; shares need the person's
    grant, core/turtle/owner_seal.require).
Canon stays writable (recorded and diffed, not alerted).

The taint follows the work, not only the member: requests and walls a tainted turn created or changed (by ctime,
which a task cannot set back) are recorded here, and a turn that serves one of them taints its own member too.

The store lives in the turtle's private state (a task cannot write it). Marking, recording and clearing happen in the
harness or from the person's own shell / the app, never from inside a session.

  organism turtle taint [--json]                 the tainted members, why and since when
  organism turtle clear-taint <member|all>       owner only: the person looked and lifts it
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "lib"))
import slot as slotmod  # noqa: E402
import organism_common as oc  # noqa: E402

STORE = "taint.json"
REFS_MAX = 2000
SCAN_MAX = 20000          # files looked at per tainted turn end (organism tree + given folders)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".cache"}
# paths under the organism root the harness itself writes all the time (logs, runner state): never work a member
# reads as instructions (review 020 r2 #1). One list.
HARNESS_PATHS = ("logs/", ".organism/")
# what a tainted member may not write (any file of that name, or these settings paths under the organism root).
# Not .organism/run: the turn's own runner writes its lock, heartbeats and markers there (review 020 B1).
CHARTER_NAMES = ("CLAUDE.md", "AGENTS.md")
AGENT_FILES = ("CLAUDE.local.md", "GEMINI.md", ".mcp.json", "opencode.json", "opencode.jsonc")
AGENT_DIRS = (".claude", ".opencode", ".gemini", ".agents")   # folders whose files agents load (hooks, plugins, skills)
SETTINGS_FILES = (".organism/organism.json", ".organism/registry.json", ".organism/open_endpoints.json",
                  ".organism/console.json", "rules/source.json")
SETTINGS_DIRS = (".organism/router",)


class Unreadable(Exception):
    """The taint record exists but cannot be read: callers treat every member as tainted (fail closed)."""


def store_path(root: Path) -> Path:
    return slotmod.state_dir(root) / STORE


def load(root: Path) -> dict:
    """The record; a missing file is an empty record, anything unreadable raises Unreadable (fail closed)."""
    p = store_path(root)
    try:
        raw = p.read_text()
    except FileNotFoundError:
        return {"v": 1, "members": {}, "refs": {}, "cleared": [], "cleared_at": {}}
    except OSError as e:
        raise Unreadable(str(e)) from e
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise Unreadable("damaged") from e
    if not (isinstance(d, dict) and isinstance(d.get("members"), dict) and isinstance(d.get("refs"), dict)):
        raise Unreadable("damaged")
    d.setdefault("cleared", [])
    d.setdefault("cleared_at", {})
    return d


def _save(root: Path, d: dict) -> None:
    if len(d["refs"]) > REFS_MAX:
        d["refs"] = dict(list(d["refs"].items())[-REFS_MAX:])
    d["cleared"] = d.get("cleared", [])[-200:]
    oc.atomic_write(store_path(root), json.dumps(d, indent=1, default=str) + "\n")


def _session() -> bool:
    import owner_seal
    return owner_seal.in_session()


def mark(root: Path, member: str, turn_id: str | None, reason: str) -> bool:
    """The member read something it did not make (reason in plain words). Harness only; True = recorded now."""
    if _session() or not member:
        return False
    d = load(root)
    if member in d["members"]:
        return False
    d["members"][member] = {"at": oc.utc_now(), "ts": time.time(), "turn": turn_id, "reason": str(reason)[:300]}
    _save(root, d)
    return True


def member_taint(root: Path, member: str) -> dict | None:
    return load(root)["members"].get(member)


def tainted(root: Path, member: str, refs=()) -> str | None:
    """Why this member's next turn is tainted (None = it is not): the member itself, or a ref it serves that a tainted
    turn created or changed after the person last cleared this member. Raises Unreadable (callers: tainted)."""
    d = load(root)
    m = d["members"].get(member)
    if m:
        return m.get("reason") or "tainted"
    since = float(d["cleared_at"].get(member, 0) or 0)
    for r in refs or ():
        e = d["refs"].get(r) if isinstance(r, str) else None
        if e and float(e.get("ts", 0) or 0) > since:
            return f"serves {r}, written by {e.get('member') or 'a helper'} in safe mode"
    return None


def _changed_since(base: Path, since: float, budget: list, skip_under: Path | None = None) -> list[Path]:
    """Files under base whose ctime (which a task cannot set back) is at or after since; never follows links.
    budget[0] counts down; budget[1] is set True when it ran out (callers fail closed)."""
    out: list[Path] = []
    try:
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = [x for x in dirnames if x not in SKIP_DIRS
                           and not (skip_under and Path(dirpath, x) == skip_under)]
            for fn in filenames:
                if budget[0] <= 0:
                    budget[1] = True
                    return out
                budget[0] -= 1
                p = Path(dirpath) / fn
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if st.st_ctime >= since:
                    out.append(p)
    except OSError:
        pass
    return out


def _all_members(root: Path) -> list[str]:
    try:
        sys.path.insert(0, str(HERE.parents[0] / "registry"))
        import reg
        return [m["id"] for m in reg.load(root).get("members", []) if m.get("id")] or ["root"]
    except (Exception, SystemExit):      # noqa: BLE001
        return ["root"]


def after_turn(root: Path, member: str, turn_id: str | None, started: float, given=(), tool_dirs=()) -> dict:
    """At the end of a turn of a tainted member (after its leftovers were stopped): everything it created or changed
    carries the taint. Requests and walls are recorded as refs (the turn that serves one is tainted); any other
    changed file taints the member whose folder holds it (it reads its HANDOFF.md, state.json and work next), and a
    change in the tainted member's own folder taints root (which reads members' reports). Changes in the folders the
    person gave taint root; changes in the agent tools' config folders (plugins, MCP servers) taint every member.
    A scan that runs out of budget taints root (fail closed). Returns {"refs": [...], "members": [...]}."""
    out = {"refs": [], "members": []}
    if _session():
        return out
    d = load(root)
    if member not in d["members"]:
        return out
    root = Path(root)
    rr = root.resolve()
    budget = [SCAN_MAX, False]
    changed = _changed_since(root, started - 1.0, budget)
    for g in given or ():
        gp = Path(g)
        if gp.is_dir() and _changed_since(gp, started - 1.0, budget, skip_under=rr):
            out["members"].append("root")
    for t in tool_dirs or ():
        tp = Path(t)
        if tp.is_dir() and _changed_since(tp, started - 1.0, budget):
            out["members"] += _all_members(root)
    try:
        sys.path.insert(0, str(HERE.parents[0] / "registry"))
        import reg
        registry = reg.load(root)
    except (Exception, SystemExit):      # noqa: BLE001
        reg, registry = None, None
    now = time.time()
    for p in changed:
        try:
            ref = str(p.relative_to(root))
        except ValueError:
            continue
        if ref.startswith(".organism/turtle/requests/") or ref.startswith("walls/"):
            open_ref = ref.replace("/done/", "/", 1) if ref.startswith(".organism/turtle/requests/done/") else ref
            for r in {ref, open_ref}:
                d["refs"][r] = {"turn": turn_id, "member": member, "at": oc.utc_now(), "ts": now}
            out["refs"].append(ref)
            continue
        if ref.startswith(HARNESS_PATHS):
            continue                     # logs, runner state: written by the harness, not read as instructions
        owner = None
        if reg and registry:
            try:          # the file's own name is not resolved: a planted link does not move it to another member
                where = p.parent.resolve()
                best = -1
                for m in registry.get("members", []):
                    md = reg.member_dir(root, m)
                    if (where == md or md in where.parents) and len(md.parts) > best:
                        owner, best = m.get("id"), len(md.parts)
            except Exception:      # noqa: BLE001
                owner = None
        owner = owner or "root"
        out["members"].append("root" if owner == member else owner)
    if budget[1]:
        out["members"].append("root")
    for m in sorted(set(out["members"]) - {member}):
        if m not in d["members"]:
            d["members"][m] = {"at": oc.utc_now(), "ts": now, "turn": turn_id,
                               "reason": f"{member} changed files it reads, in safe mode"}
    out["members"] = sorted(set(out["members"]) - {member})
    _save(root, d)
    return out


def clear(root: Path, which: str, by: str = "owner") -> list[str]:
    """The person lifts the taint of one member, or all ('all'). Never from inside a session. Clearing member X: refs
    written before now no longer taint X (no re-taint loop), and the refs X itself wrote while tainted are dropped
    (the person looked at X and accepts what it wrote). 'all' on a damaged record starts a fresh one."""
    if _session():
        raise PermissionError("the taint is cleared by the person (app or own shell), never from inside a task")
    try:
        d = load(root)
    except Unreadable:
        if which != "all":
            raise
        d = {"v": 1, "members": {}, "refs": {}, "cleared": [{"member": "*", "by": by, "at": oc.utc_now(),
                                                              "was": "damaged record"}], "cleared_at": {}}
    names = list(d["members"]) if which == "all" else ([which] if which in d["members"] else [])
    now = time.time()
    for n in names:
        d["cleared"].append({"member": n, "by": by, "at": oc.utc_now(), "was": d["members"].pop(n)})
    if which == "all":
        d["refs"] = {}
    else:
        d["cleared_at"][which] = now
        d["refs"] = {k: v for k, v in d["refs"].items() if v.get("member") != which}
    _save(root, d)
    return names or ([which] if which != "all" else [])


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _rx(p: str) -> str:
    return "".join("\\" + c if c in ".^$*+?()[]{}|\\" else c for c in p)


def profile_rules(org_root: Path) -> list[str]:
    """SBPL lines a tainted turn gets on top of the normal turn profile (core/turtle/access.sandbox_profile). Network
    rules come FIRST in the profile (later deny rules, e.g. the mesh socket, still win); file rules anywhere."""
    r = org_root.resolve()
    lines = []
    names = "|".join(_rx(n) for n in CHARTER_NAMES)
    lines.append(f'(deny file-write* (regex #"/({names})$"))')
    # 0.2 M4 (review 020 test.6 M4): what agents load as instructions, tools or hooks, anywhere: a page must not plant
    # a hook that a later task with network runs
    agent = "|".join(_rx(n) for n in AGENT_FILES)
    lines.append(f'(deny file-write* (regex #"/({agent})$"))')
    # a folder renamed into place is checked by its own path only (review 020 test.6 N4): the organism's settings
    # folder itself cannot be renamed or replaced in safe mode (the .claude folder: below, in any case)
    for p in {str(r / ".organism"), str(org_root.absolute() / ".organism")}:
        lines.append(f"(deny file-write* (literal {_q(p)}))")
    for f in SETTINGS_FILES:
        for p in {str(r / f), str(org_root.absolute() / f)}:
            lines.append(f"(deny file-write* (literal {_q(p)}))")
    for f in SETTINGS_DIRS:
        for p in {str(r / f), str(org_root.absolute() / f)}:
            lines.append(f"(deny file-write* (subpath {_q(p)}))")
    # macOS disks ignore case by default: Claude.md or .Claude/ open the same files the agents load, so the same
    # denies again in any case (review 020 test.6 recheck2), and everything under a .claude folder (skills, agents,
    # commands, hooks), not only its settings
    names_ci = "|".join(_ci(_rx(n)) for n in (*CHARTER_NAMES, *AGENT_FILES))
    lines.append(f'(deny file-write* (regex #"/({names_ci})$"))')
    # (not inside node_modules: packages ship .claude folders, and copying or unpacking them is ordinary work)
    # .opencode (plugins run at OpenCode's start, before any model call: review recheck4 S1) and .gemini the same
    for d in AGENT_DIRS:
        # (a package's own copy is exempt: node_modules BEFORE the folder; node_modules inside it is not: review
        # recheck7, skills planted under .agents/skills/node_modules/ were listed by OpenCode)
        lines.append(f'(deny file-write* (require-all (regex #"/{_ci(_rx(d))}(/|$)") '
                     f'(require-not (regex #"/node_modules/(.*/)?{_ci(_rx(d))}(/|$)"))))')
    for f in (".organism", *SETTINGS_FILES, *SETTINGS_DIRS):
        for p in {str(r / f), str(org_root.absolute() / f)}:
            if '"' not in p:
                lines.append(f'(deny file-write* (regex #"^{_ci(_rx(p))}{"(/|$)" if f in SETTINGS_DIRS else "$"}"))')
    return lines


def _ci(rx: str) -> str:
    """A regex that matches in any letter case (SBPL regexes have no case-insensitive flag): a -> [aA]."""
    out, esc = [], False
    for ch in rx:
        if esc:
            out.append(ch)
            esc = False
        elif ch == "\\":
            out.append(ch)
            esc = True
        elif ch.isalpha() and ch.lower() != ch.upper():
            out.append(f"[{ch.lower()}{ch.upper()}]")
        else:
            out.append(ch)
    return "".join(out)


# network: this Mac only (measured on macOS 15.8.3, 2026-12-24, branch m0-measure r3): `remote ip "localhost:*"` lets
# a task reach services on this Mac's own addresses (loopback, its own LAN address) and nothing else (gateway, LAN
# hosts, public IPs: EPERM). Unix sockets only inside the task's own folders: the system's DNS socket
# (/var/run/mDNSResponder) stays shut, so names cannot be looked up (no DNS exfiltration either).
def net_rules(socket_roots) -> list[str]:
    lines = ["(deny network-outbound)", '(allow network-outbound (remote ip "localhost:*"))']
    for r in socket_roots:
        lines.append(f"(allow network-outbound (remote unix-socket (subpath {_q(str(r))})))")
    return lines


def cli(root: Path, cmd: str, a: list[str]) -> int:
    if cmd == "taint":
        try:
            d = load(root)
        except Unreadable as e:
            oc.die(f"turtle: the safe-mode record cannot be read ({e}); every helper runs in safe mode. "
                   "Reset it: organism turtle clear-taint all", 1)
        rows = [{"member": k, **v} for k, v in d["members"].items()]
        if "--json" in a:
            print(json.dumps({"members": rows, "refs": len(d["refs"])}))
        else:
            for r in rows or [{"member": "(none)", "at": "", "reason": ""}]:
                print(f"{r['member']}  {r.get('at') or ''}  {r.get('reason') or ''}")
        return 0
    if cmd == "clear-taint":
        if not a or a[0].startswith("--"):
            oc.die("usage: organism turtle clear-taint <member|all> [--json]", 2)
        try:
            names = clear(root, a[0])
        except PermissionError as e:
            oc.die(f"turtle: {e}", 1)
        except Unreadable as e:
            oc.die(f"turtle: the safe-mode record cannot be read ({e}); reset it: organism turtle clear-taint all", 1)
        print(json.dumps({"cleared": names}) if "--json" in a else
              ("turtle: cleared " + ", ".join(names) if names else f"turtle: {a[0]} was not tainted"))
        return 0
    return 2
