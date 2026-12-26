"""watch.py — the authority for "at most one AI session in this organism": look at the machine's processes.

Files (locks, tickets, mode flags) can be edited by any agent running as the owner's user; processes cannot hide from
/proc. A harness process is one whose program is a known agent CLI (opencode, claude, codex, gemini, agy/antigravity;
node/bun entry points of those; extra names in ORGANISM_TURTLE_HARNESS_NAMES, comma-separated, for tests). A harness
*root* has no harness process among its ancestors. A process belongs to the organism when its working directory is
inside the organism root, or its environment names the organism (ORGANISM_ROOT) or carries its turn marker.

scan(root)          -> list of harness processes of this organism (all, with root/nested flags)
foreign(root)       -> harness roots of this organism (used when no turn runs: any one blocks a launch)
violations(root, turn, runner_pid) -> harness processes that break the one-session rule during a turn:
                       other roots, and harness processes started from a shell inside the turn (a member running
                       `claude -p` / `opencode run` from its tool shell). The turn's own agent is the harness root
                       whose parent is the session runner.
Process facts come from lib/organism_proc.py: /proc on Linux, libproc/sysctl on macOS (same facts: program, parent,
working directory, environment); elsewhere `ps` (weaker: no environment, no cwd). Stdlib only.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import organism_proc as proc  # noqa: E402

HARNESS = {"opencode", "claude", "codex", "gemini", "agy", "antigravity"}
NODE_HINTS = ("@anthropic-ai/claude-code", "@google/gemini-cli", "@openai/codex", "opencode-ai", "/opencode/",
              "antigravity")
RUNTIMES = {"node", "bun", "deno", "nodejs"}
SHELLS = {"bash", "sh", "dash", "zsh", "fish", "ksh", "tcsh", "csh"}
ME = os.getuid() if hasattr(os, "getuid") else None   # Windows: no uids


def _names() -> set[str]:
    """Known agent CLIs plus ORGANISM_TURTLE_HARNESS_NAMES. A leading '=' replaces the known list, only together with
    ORGANISM_TURTLE_TEST=1 (hermetic tests run inside a real agent session on a shared machine)."""
    raw = os.environ.get("ORGANISM_TURTLE_HARNESS_NAMES", "")
    extra = {x.strip() for x in raw.lstrip("=").split(",") if x.strip()}
    # review S10: replacing the known list switches real-CLI detection off; honoured only with the test switch too
    if raw.startswith("=") and extra and os.environ.get("ORGANISM_TURTLE_TEST") == "1":
        return extra
    return HARNESS | extra


def _procs() -> dict[int, dict]:
    """This user's live processes: {pid: {pid, ppid, argv}} (exited-but-unreaped ones left out)."""
    return {pid: {"pid": pid, "ppid": q["ppid"], "argv": q["argv"]} for pid, q in proc.procs().items()
            if q["state"] != "Z"}


def harness_of(argv: list[str]) -> str | None:
    if not argv:
        return None
    names = _names()
    a0 = os.path.basename(argv[0])
    if a0 in names:
        return a0
    if len(argv) > 1:
        a1 = argv[1]
        if a0 in RUNTIMES or a0 in SHELLS or a0.startswith("python"):
            if os.path.basename(a1) in names:     # `bash /path/claude`, `node /path/opencode`
                return os.path.basename(a1)
            if a0 in RUNTIMES:
                for h in NODE_HINTS:
                    if h in a1:
                        return {"@anthropic-ai/claude-code": "claude", "@google/gemini-cli": "gemini",
                                "@openai/codex": "codex", "opencode-ai": "opencode", "/opencode/": "opencode",
                                "antigravity": "agy"}[h]
    return None


def _belongs(pid: int, root: Path, marker_prefix: bytes) -> bool:
    cwd = proc.cwd(pid)
    if cwd is not None:
        r = str(root.resolve())
        if cwd == r or cwd.startswith(r + "/"):
            return True
    env = proc.environ(pid)
    if env:
        want_root = b"ORGANISM_ROOT=" + str(root).encode()
        for kv in env.split(b"\0"):
            if kv == want_root or kv.startswith(marker_prefix):
                return True
    return False


def _belongs_any(pid: int) -> bool:
    """Per-machine scope (owner decision 2026-12-11): a harness process of ANY organism of this user: its environment
    names an organism (ORGANISM_ROOT / ORGANISM_TURN, set for every organism session), or it runs inside a folder
    that holds an organism (an interactive session the owner opened there). Unrelated AI sessions do not count."""
    env = proc.environ(pid) or b""
    if any(kv.startswith(b"ORGANISM_TURN=") for kv in env.split(b"\0")):
        # a turn of an organism with its own machine dir (a test, the benchmark: their own HOME or
        # ORGANISM_MACHINE_DIR) has its own slot: not ours to end (0.1.7: the suites' stub turns SIGTERMed benchmark
        # sessions on the same box, 2026-12-21). Unreadable or unset: counted (fails closed).
        return _same_machine_dir(env)
    for kv in env.split(b"\0"):
        if kv.startswith(b"ORGANISM_ROOT="):
            return True
    c = proc.cwd(pid)
    if c is None:
        return False
    d = Path(c)
    for cand in [d, *list(d.parents)[:8]]:
        if (cand / ".organism" / "organism.json").is_file():
            return True
    return False


def _same_machine_dir(env: bytes) -> bool:
    """Does this process's environment point at the same machine dir (slot.machine_dir: ORGANISM_MACHINE_DIR, else
    HOME/.local/state/organism) as this turtle? True when it cannot tell."""
    d = {}
    for kv in env.split(b"\0"):
        k, _, v = kv.partition(b"=")
        if k in (b"ORGANISM_MACHINE_DIR", b"HOME") and v:
            d[k] = v.decode("utf-8", "replace")
    other = d.get(b"ORGANISM_MACHINE_DIR") or (d.get(b"HOME") and os.path.join(d[b"HOME"], ".local", "state", "organism"))
    if not other:
        return True
    try:
        import slot
        return os.path.realpath(other) == os.path.realpath(str(slot.machine_dir()))
    except Exception:      # noqa: BLE001
        return True


def _marker(pid: int) -> str | None:
    env = proc.environ(pid)
    if env:
        for kv in env.split(b"\0"):
            if kv.startswith(b"ORGANISM_TURN="):
                return kv.split(b"=", 1)[1].decode("utf-8", "replace")
    return None


def scan(root: Path, org_id: str, box: bool = False, extra: set[int] | None = None) -> list[dict]:
    ps = _procs()
    pref = f"ORGANISM_TURN={org_id}/".encode()
    hs = {}
    for pid, p in ps.items():
        h = harness_of(p["argv"])
        if h:
            hs[pid] = dict(p, harness=h)
    out = []
    for pid, p in hs.items():
        if not ((extra and pid in extra) or (_belongs_any(pid) if box else _belongs(pid, root, pref))):
            continue
        # walk up: nearest harness ancestor, and whether a shell sits between
        cur, shell_between, anc = p["ppid"], False, None
        seen = set()
        while cur > 1 and cur not in seen:
            seen.add(cur)
            if cur in hs:
                m = _marker(cur)
                if m and m.startswith(f"{org_id}/"):
                    anc = cur     # a harness of one of this organism's turns: this process is inside that turn
                    break
                break             # a harness outside the organism (e.g. the owner's own session that started the
                                  # turtle): the boundary; this process counts as a root of its own

            q = ps.get(cur)
            if not q:
                break
            if q["argv"] and os.path.basename(q["argv"][0]) in SHELLS and harness_of(q["argv"]) is None:
                shell_between = True
            cur = q["ppid"]
        out.append({"pid": pid, "ppid": p["ppid"], "harness": p["harness"], "root": anc is None,
                    "nested_via_shell": anc is not None and shell_between, "ancestor": anc,
                    "marker": _marker(pid), "env_unreadable": not proc.environ(pid),   # refused or empty
                    "argv0": " ".join(p["argv"][:2])[:120]})
    return out


def foreign(root: Path, org_id: str, box: bool = False) -> list[dict]:
    return [h for h in scan(root, org_id, box) if h["root"]]


def descendants(pid: int) -> set[int]:
    """Every live process below pid (with the loop as subreaper this includes the turn's orphans)."""
    ps = _procs()
    kids: dict[int, list[int]] = {}
    for p, q in ps.items():
        kids.setdefault(q["ppid"], []).append(p)
    out, todo = set(), [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in out:
                out.add(c)
                todo.append(c)
    return out


def violations(root: Path, org_id: str, turn: str, runner_pid: int | None, box: bool = False,
               mine: set[int] | None = None) -> list[dict]:
    hs = scan(root, org_id, box, extra=mine)
    want = f"{org_id}/{turn}"
    bad = []
    agent_seen = False
    for h in sorted(hs, key=lambda x: (x["ppid"] != runner_pid, x["marker"] != want, x["pid"])):
        if h["root"]:
            # the turn's own agent: its marker, or (where the system would not show its environment) its parent, the
            # turn's session runner. /proc always shows it on Linux; this only matters if macOS ever hides it.
            mine_by_marker = h["marker"] == want
            mine_by_parent = h["env_unreadable"] and runner_pid is not None
            if (not agent_seen and (mine_by_marker or mine_by_parent)
                    and (runner_pid is None or h["ppid"] == runner_pid)):
                agent_seen = True       # the turn's own agent: the harness root started by the session runner
                continue
            if h["marker"] or (mine and h["pid"] in mine):   # started by the turtle (any turn), even if detached
                bad.append(dict(h, why="another AI session in this organism"))
            else:                # someone's own session (the owner's?): never killed; recorded, the turn goes on
                bad.append(dict(h, why="an AI session not started by the turtle is open", spare=True))
        elif h["nested_via_shell"]:
            bad.append(dict(h, why="an AI session started from inside the turn's shell"))
    return bad


def end(pids: list[int], grace: float = 5.0) -> None:
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    t = time.time() + grace
    while time.time() < t and any(_alive(p) for p in pids):
        time.sleep(0.1)
    for p in pids:
        if _alive(p):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass


def _alive(pid: int) -> bool:
    return proc.alive(pid)
