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
Linux reads /proc; elsewhere `ps` (weaker: no environment, no cwd). Stdlib only.
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

HARNESS = {"opencode", "claude", "codex", "gemini", "agy", "antigravity"}
NODE_HINTS = ("@anthropic-ai/claude-code", "@google/gemini-cli", "@openai/codex", "opencode-ai", "/opencode/",
              "antigravity")
RUNTIMES = {"node", "bun", "deno", "nodejs"}
SHELLS = {"bash", "sh", "dash", "zsh", "fish", "ksh", "tcsh", "csh"}
ME = os.getuid()


def _names() -> set[str]:
    """Known agent CLIs plus ORGANISM_TURTLE_HARNESS_NAMES. A leading '=' replaces the known list, only together with
    ORGANISM_TURTLE_TEST=1 (hermetic tests run inside a real agent session on a shared machine)."""
    raw = os.environ.get("ORGANISM_TURTLE_HARNESS_NAMES", "")
    extra = {x.strip() for x in raw.lstrip("=").split(",") if x.strip()}
    # review S10: replacing the known list switches real-CLI detection off; honoured only with the test switch too
    if raw.startswith("=") and extra and os.environ.get("ORGANISM_TURTLE_TEST") == "1":
        return extra
    return HARNESS | extra


def _read(p: str, binary=False):
    try:
        with open(p, "rb") as fh:
            b = fh.read()
        return b if binary else b.decode("utf-8", "replace")
    except OSError:
        return None


def _procs() -> dict[int, dict]:
    out = {}
    if not os.path.isdir("/proc/self"):
        return _procs_ps()
    for n in os.listdir("/proc"):
        if not n.isdigit():
            continue
        pid = int(n)
        try:
            if os.stat(f"/proc/{n}").st_uid != ME:
                continue
        except OSError:
            continue
        stat = _read(f"/proc/{n}/stat")
        cmd = _read(f"/proc/{n}/cmdline", True)
        if not stat or cmd is None:
            continue
        try:
            rest = stat.rsplit(")", 1)[1].split()
            state, ppid = rest[0], int(rest[1])
        except (IndexError, ValueError):
            continue
        if state == "Z":
            continue
        argv = [a.decode("utf-8", "replace") for a in cmd.split(b"\0") if a]
        out[pid] = {"pid": pid, "ppid": ppid, "argv": argv}
    return out


def _procs_ps() -> dict[int, dict]:
    out = {}
    try:
        r = subprocess.run(["ps", "-U", str(ME), "-o", "pid=,ppid=,stat=,args="], capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.SubprocessError):
        return out
    for line in r.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or parts[2].startswith("Z"):
            continue
        out[int(parts[0])] = {"pid": int(parts[0]), "ppid": int(parts[1]), "argv": parts[3].split()}
    return out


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
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
        r = str(root.resolve())
        if cwd == r or cwd.startswith(r + "/"):
            return True
    except OSError:
        pass
    env = _read(f"/proc/{pid}/environ", True)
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
    env = _read(f"/proc/{pid}/environ", True) or b""
    for kv in env.split(b"\0"):
        if kv.startswith(b"ORGANISM_TURN=") or kv.startswith(b"ORGANISM_ROOT="):
            return True
    try:
        d = Path(os.readlink(f"/proc/{pid}/cwd"))
    except OSError:
        return False
    for cand in [d, *list(d.parents)[:8]]:
        if (cand / ".organism" / "organism.json").is_file():
            return True
    return False


def _marker(pid: int) -> str | None:
    env = _read(f"/proc/{pid}/environ", True)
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
                    "marker": _marker(pid), "argv0": " ".join(p["argv"][:2])[:120]})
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
    for h in sorted(hs, key=lambda x: (x["ppid"] != runner_pid, x["pid"])):
        if h["root"]:
            if (not agent_seen and h["marker"] == want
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
    st = _read(f"/proc/{pid}/stat")
    if st is None:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        return st.rsplit(")", 1)[1].split()[0] != "Z"
    except IndexError:
        return False
