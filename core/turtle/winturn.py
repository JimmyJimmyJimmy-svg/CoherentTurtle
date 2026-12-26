"""winturn.py — a task turn on Windows runs confined (lib/win/winjail.py TokenJail), the counterpart of the macOS turn
sandbox (core/turtle/access.sandbox_profile). Plan: oss-release WINDOWS_PORT_PLAN.md section 10, W4c-2.

How (measured on GitHub's Windows runners, runs 51994719956..52011859440): the agent (OpenCode and every program it
runs) gets a RESTRICTED TOKEN, not an AppContainer (OpenCode cannot start children in an AppContainer: NUL is closed
there). Every access check then passes for the person AND for the turn's restricting SIDs, which are Everyone, Users,
Authenticated Users, RESTRICTED and two SIDs only Turtle's access lists name:
  turn_sid(org)   modify: the organism's folder and the folders the person added (access.folders)
  turn_kit_sid()  read + run: the toolkit (its Python, OpenCode, busybox-w32)
plus "read attributes" (no listing, no contents) on the folders above them, for realpath. Closed to a turn: the
person's other files (their profile is theirs only), Turtle's private files (W1q owner-only lists), Credential Manager
(W5), Turtle's state, other processes of the person (their access lists name no restricting SID). The agent's shell is
busybox-w32 (Git for Windows' bash cannot run confined; it stays for the toolkit's own scripts, run outside).

NOT isolated: the network (that needs admin). So a turn that must be network-locked (safe mode after reading received
items, the person's own browser) is REFUSED on Windows with a plain sentence (owner, 2026-12-26: accepted for the
beta; the next build adds one admin prompt for a firewall rule). Also open (owner accepted, said in Safety + README):
environment variables (incl. keys set with setx) and the recent-documents list are readable by tasks.

  start(root, state_dir, kit, org_id, cmd, env, folders, internet) -> Turn   (Popen-like: pid, stdout, poll, wait, kill)
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
WIN = KIT / "lib" / "win"
if str(WIN) not in sys.path:
    sys.path.append(str(WIN))

_GRANTED: set = set()          # (path, sid) done by this process: each access list is read once per folder per loop

NET_LOCKED_REFUSAL = ("Not started: this task must run offline (safe mode or your own browser), and this Windows beta "
                      "cannot turn a task's internet off yet. Clear safe mode in Safety, or run it on a Mac.")


def _ensure(wj, path: Path, sid: str, rights: str) -> None:
    key = (os.path.normcase(str(path)), sid)
    if key in _GRANTED:
        return
    wj.add_ace(path, sid, rights)
    wj.grant_path_attributes(path, sid)
    _GRANTED.add(key)


def grants(wj, org_id: str, root: Path, kit: Path, folders: list[str]) -> tuple[str, str]:
    """Grant what a turn of this organism may use (once per folder); returns (turn SID, kit SID)."""
    ts, ks = wj.turn_sid(org_id), wj.turn_kit_sid()
    _ensure(wj, kit, ks, wj.READ_RUN)
    _ensure(wj, root, ts, wj.MODIFY)
    for f in folders:
        if os.path.isdir(f):
            _ensure(wj, Path(f), ts, wj.MODIFY)
    return ts, ks


class Turn:
    """A confined turn, used where turtle.py used the turn's Popen: pid, stdout (bytes), poll(), wait(), kill()."""

    def __init__(self, jail, proc, rfd: int | None):
        self.jail, self._p, self.pid = jail, proc, proc.pid
        self.stdout = os.fdopen(rfd, "rb") if rfd is not None else None
        self.returncode = None

    def poll(self):
        self.returncode = self._p.poll()
        return self.returncode

    def wait(self, timeout: float | None = None):
        self.returncode = self._p.wait(timeout)
        return self.returncode

    def kill(self) -> None:
        """Stop the whole turn at once (every process in its job, its own servers too)."""
        if not self.jail.closed:
            self.jail.terminate(1)

    def send_signal(self, _sig) -> None:      # what run_session forwards: Windows has no catchable signal here
        self.kill()

    terminate = kill

    def pids(self) -> list[int]:
        return self.jail.pids()

    def close(self) -> None:
        try:
            self.jail.close()
        finally:
            self._p.close()
            try:
                if self.stdout:
                    self.stdout.close()
            except OSError:
                pass


def agent_home(root: Path) -> Path:
    """OpenCode's data, state, cache and config (and the turn's TEMP) for this organism: inside its folder."""
    return root / ".organism" / "agent-home"


def start(root: Path, state_dir: Path, kit: Path, org_id: str, cmd: list[str], env: dict, folders: list[str],
          internet: bool = True, out_fd: int | None = None, cwd: str | None = None) -> Turn:
    """Start a command confined as this organism's turns are. env: exactly what it gets (plus the folder variables
    Windows needs). out_fd: where its output goes (default: a pipe, read through Turn.stdout). internet is not
    enforced here (a token cannot close the network): agent() refuses a turn that needs it closed."""
    import winjail as wj
    ts, ks = grants(wj, org_id, root, kit, folders)
    tmp = agent_home(root) / "tmp"
    jail = wj.TokenJail(f"turn.{org_id}", ts, [ks], str(tmp))
    try:
        e = {k: v for k, v in env.items() if v is not None}
        e.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), ORGANISM_JAILED="1")
        e.pop("ORGANISM_JAIL_PORTS", None)           # loopback is the PC's: no forwarded ports
        if out_fd is not None:
            return Turn(jail, jail.spawn(cmd, cwd=cwd or str(root), env=e, stdout=out_fd, stderr=out_fd), None)
        rfd, wfd = os.pipe()
        try:
            p = jail.spawn(cmd, cwd=cwd or str(root), env=e, stdout=wfd, stderr=wfd)
        except BaseException:
            os.close(rfd)
            raise
        finally:
            os.close(wfd)
        return Turn(jail, p, rfd)
    except BaseException:
        jail.close()
        raise


def probe_in_turn_jail(root: Path, state_dir: Path, kit: Path, org_id: str, argv: list[str], folders: list[str],
                       timeout: float = 120) -> tuple[int, str]:
    """Run argv confined exactly as start() confines a turn: the W4 gate's way to prove what a task can and cannot
    read without depending on a model's choices."""
    t = start(root, state_dir, kit, org_id, argv, dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), folders)
    out: list[bytes] = []
    th = threading.Thread(target=lambda: out.append(t.stdout.read()), daemon=True)
    th.start()
    try:
        rc = t.wait(timeout)
    finally:
        t.close()
    th.join(5)
    return rc, b"".join(out).decode("utf-8", "replace")


SPEC_ENV = "ORGANISM_WIN_JAIL"     # set by the turtle for a turn's runner: how the agent is confined


def spec_for(root: Path, state_dir: Path, org_id: str, folders: list[str], ports: list[int], internet: bool) -> str:
    return json.dumps({"root": str(root), "state_dir": str(state_dir), "org_id": org_id, "folders": folders,
                       "ports": ports, "internet": internet})


def _split_env(cmd: list[str]) -> tuple[dict, list[str]]:
    """`env A=1 B=2 prog args` (how the pipes build the agent's command) -> ({A: 1, B: 2}, [prog, args])."""
    if cmd and os.path.basename(cmd[0]).lower() in ("env", "env.exe"):
        extra, i = {}, 1
        while i < len(cmd) and "=" in cmd[i] and not cmd[i].startswith("-"):
            k, v = cmd[i].split("=", 1)
            extra[k] = v
            i += 1
        return extra, cmd[i:]
    return {}, list(cmd)


class NetLockedRefused(OSError):
    pass


def agent(cmd: list[str], spec_json: str, out_fd: int) -> Turn:
    """The agent of a turn (OpenCode and every program it runs), confined, started by the runner
    (core/water/run_session.py), which stays outside: the toolkit's bash scripts need Git for Windows' bash, which
    cannot run confined (measured), while the agent's own shell is busybox-w32, which can."""
    sp = json.loads(spec_json)
    if not sp.get("internet", True):
        raise NetLockedRefused(NET_LOCKED_REFUSAL)       # fail closed: never a 'locked' turn with the network open
    extra, argv = _split_env(cmd)
    bb = KIT / ".tools" / "busybox"
    env = dict(os.environ)
    env.update(extra)
    root = Path(sp["root"])
    home = agent_home(root)
    for sub in ("data", "state", "cache", "config"):
        (home / sub / "opencode").mkdir(parents=True, exist_ok=True)
    for sub in ("AppData/Roaming", "AppData/Local", "tmp"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env.update(XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"),
               XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"),
               HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
               LOCALAPPDATA=str(home / "AppData" / "Local"))
    sysroot = os.environ.get("SYSTEMROOT", r"C:\Windows")
    # git: Git for Windows' own git.exe (native, runs confined; only its bash cannot) -- an organism is a git
    # repository and OpenCode reads it at start
    env["PATH"] = os.pathsep.join([str(bb), str(KIT / ".tools" / "git" / "cmd"), str(KIT / ".tools" / "python"),
                                   str(Path(sysroot) / "System32"), sysroot])
    env["OPENCODE_GIT_BASH_PATH"] = str(bb / "bash.exe")
    for k in (SPEC_ENV, "PWD", "OLDPWD", "SHELL"):     # bash's own (MSYS forms like /c/Users/...): never the agent's
        env.pop(k, None)
    return start(root, Path(sp["state_dir"]), KIT, sp["org_id"], argv, env, list(sp.get("folders") or []),
                 bool(sp.get("internet", True)), out_fd=out_fd, cwd=os.getcwd())
