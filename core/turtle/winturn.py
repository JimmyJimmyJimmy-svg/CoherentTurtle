"""winturn.py — a task turn on Windows runs confined (lib/win/winjail.py TokenJail), the counterpart of the macOS turn
sandbox (core/turtle/access.sandbox_profile). Plan: oss-release WINDOWS_PORT_PLAN.md section 10, W4c-3.

Same rule as the Mac: everything is allowed except writing outside the turn's folders and reading the person's
private places and Turtle's keys. How (measured on GitHub's Windows runners, runs 52007730959..52021057946):
  writes   the turn's integrity is Low; it writes only where Turtle put a low label: the organism's folder and the
           folders the person added (grants(); the agent's home, data and TEMP live inside the organism)
  reads    the turn's token is restricted to the person's groups + Administrators + the turn SID + TURNS_SID; every
           private list of Turtle's and the PRIVATE folders below deny TURNS_SID (a folder the person added inside one
           gets an explicit allow, which comes first). Credential Manager refuses the turn (no user SID in its token).
  other    the person's processes (medium) cannot be opened; own window station and desktop; a job that ends with the
           runner (kill on close), no breakaway out of it.
The agent's shell is busybox-w32 (Git for Windows' bash cannot run confined; it stays for the toolkit's own scripts,
which run outside); Git for Windows' native git.exe is on its PATH.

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


# The Windows form of access.PRIVATE (the person's places a turn never reads unless granted): known folders, tool
# secrets and histories in the profile, and the app data folders (Library/Application Support, browsers, mail, ...)
PRIVATE = ["Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Favorites", "Contacts", "Links",
           "Saved Games", "Searches", "OneDrive", ".ssh", ".gnupg", ".aws", ".config", ".docker", ".kube", ".azure",
           ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".bash_history", ".python_history", ".psql_history",
           ".mysql_history", "AppData/Roaming", "AppData/Local/Google", "AppData/Local/Microsoft/Edge",
           "AppData/Local/BraveSoftware", "AppData/Local/Mozilla", "AppData/Local/Microsoft/Credentials",
           "AppData/Local/Microsoft/Vault", "AppData/Local/Microsoft/Outlook", "AppData/Local/Packages"]
PRIVATE_GLOBS = ["OneDrive - *"]


def private_dirs(home: Path) -> list[Path]:
    out = [home / p for p in PRIVATE] + [x for g in PRIVATE_GLOBS for x in home.glob(g)]
    return [p for p in out if os.path.lexists(p) and not os.path.islink(p)]


def _ensure(key: tuple, fn) -> None:
    if key in _GRANTED:
        return
    fn()
    _GRANTED.add(key)


def grants(wj, org_id: str, root: Path, kit: Path, folders: list[str], home: Path | None = None) -> tuple[str, str]:
    """Open what a turn of this organism may write and close the person's PRIVATE folders (once per folder; a folder
    already done costs one read of its list). Returns (turn SID, TURNS_SID)."""
    ts, all_turns = wj.turn_sid(org_id), wj.turns_sid()
    home = Path(home or os.environ.get("USERPROFILE") or Path.home())
    for d in [root, *[Path(f) for f in folders if os.path.isdir(f)]]:
        def open_it(d=d):
            wj.add_ace(d, ts, wj.MODIFY)            # explicit: comes before a deny inherited from a PRIVATE folder
            wj.set_low_label(d)
        _ensure((os.path.normcase(str(d)), ts), open_it)
    for d in private_dirs(home):
        def close_it(d=d):
            try:
                wj.add_ace(d, all_turns, "FA", inherit=os.path.isdir(d), deny=True)
            except OSError as e:
                # Windows writes the folder's own list first, then walks what is inside; an item it cannot change
                # (in use, a list of its own) keeps its old list. Said, not fatal: Turtle's keys have their own deny
                print(f"winturn: closing {d} to tasks was not complete: {e}", file=sys.stderr, flush=True)
        _ensure((os.path.normcase(str(d)), all_turns), close_it)
    return ts, all_turns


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
          internet: bool = True, out_fd: int | None = None, cwd: str | None = None, home: Path | None = None) -> Turn:
    """Start a command confined as this organism's turns are. env: exactly what it gets (plus the folder variables
    Windows needs). out_fd: where its output goes (default: a pipe, read through Turn.stdout). internet is not
    enforced here (a token cannot close the network): agent() refuses a turn that needs it closed."""
    import winjail as wj
    ts, ks = grants(wj, org_id, root, kit, folders, home)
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
                       timeout: float = 120, home: Path | None = None) -> tuple[int, str]:
    """Run argv confined exactly as start() confines a turn: the W4 gate's way to prove what a task can and cannot
    read without depending on a model's choices."""
    t = start(root, state_dir, kit, org_id, argv, dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), folders, home=home)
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
    # the organism is a git repository the person owns; a Low turn is still that person, but on an elevated account
    # Windows makes Administrators its owner and git would call it dubious (run 52015946031)
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0=root.as_posix())
    for k in (SPEC_ENV, "PWD", "OLDPWD", "SHELL"):     # bash's own (MSYS forms like /c/Users/...): never the agent's
        env.pop(k, None)
    return start(root, Path(sp["state_dir"]), KIT, sp["org_id"], argv, env, list(sp.get("folders") or []),
                 bool(sp.get("internet", True)), out_fd=out_fd, cwd=os.getcwd())
