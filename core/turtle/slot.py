"""slot.py — the one-instance slot of a Coherent Turtle organism. Stdlib only; Linux and macOS (lib/organism_proc.py).

Three independent checks keep "at most one agent CLI session alive" true (owner invariant I1; SW-11 gates, not text):
  1. the slot lock .organism/run/slot.lock (flock). Whoever starts a model session takes it and the open descriptor is
     inherited by the session, so the lock outlives a crashed loop for exactly as long as the orphan session lives;
  2. the turn marker: every session runs with ORGANISM_TURN=<org-id>/<turn-id> in its environment, which every
     process it creates inherits (fork, exec, setsid). marked() finds them all through each process's environment
     (/proc/<pid>/environ on Linux, the same record through sysctl on macOS);
  3. the session registry (.organism/run/active.json, process-group aware: sessions.alive()).
A launch needs the lock AND no marked process AND no registered session. After a session ends, sweep() ends whatever
still carries its marker.
"""
from __future__ import annotations

import fcntl
import json
import re
import os
import signal
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402

MARK = "ORGANISM_TURN"


def _file_id(root: Path) -> str:
    try:
        o = json.loads((root / ".organism" / "organism.json").read_text())
        # the id names a folder of the turtle's private state: only a plain name is accepted, so a file in the organism
        # tree cannot point the turtle at a folder of the writer's choosing (P1 review M1); anything else -> path hash
        if isinstance(o, dict) and isinstance(o.get("id"), str) and re.fullmatch(ID_RE, o["id"]):
            return o["id"]
    except (OSError, ValueError):
        pass
    import hashlib
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]


ID_RE = r"[A-Za-z0-9_-]{1,64}"
PINS = "organism_ids.json"


def ino_key(root: Path) -> str | None:
    try:
        st = os.stat(root)
        return f"ino:{st.st_dev}:{st.st_ino}"
    except OSError:
        return None
PINS_MAX = 500


def org_id(root: Path) -> str:
    """Stable id of this organism for markers and private state (two organisms on one machine are independent).
    The id is read from .organism/organism.json once and then pinned per organism folder in the machine dir, which a
    turn cannot write (macOS sandbox): a turn that edits organism.json can no longer move the turtle to an empty
    private state, where the owner's spend cap, loops and capabilities would be gone (review M10 recheck B1)."""
    key = str(Path(root).resolve())
    keys = [key] + ([ino_key(root)] if ino_key(root) else [])     # a moved folder keeps its inode (same disk)
    pins_p = machine_dir() / PINS
    try:
        pins = json.loads(pins_p.read_text())
        pins = pins if isinstance(pins, dict) else {}
    except (OSError, ValueError):
        pins = {}
    for k in keys:
        pinned = pins.get(k)
        if isinstance(pinned, str) and re.fullmatch(ID_RE, pinned):
            return pinned
    oid = _file_id(Path(root))
    if copied_from(root, oid, pins):     # a copy of another organism that still exists: never share its state
        import hashlib
        oid = "c" + hashlib.sha256(key.encode()).hexdigest()[:11]
    if os.environ.get(MARK) or oc.member_session():
        return oid                       # never pinned from inside a session
    return pin(root, oid, force=False)


def copied_from(root: Path, oid: str, pins: dict) -> str | None:
    """The other organism folder this one was copied from (engine fit 2: a copied organism.json carries the original's
    id; pinning it would give the copy the original's private state, engine key, spend ledger and loop lock), else None.
    A moved folder is not a copy: the folder its id is pinned to no longer exists (or is this one)."""
    me = ino_key(root)
    here = str(Path(root).resolve())
    for k, v in pins.items():
        if v != oid or k.startswith("ino:") or k == here:
            continue
        try:
            if (Path(k) / ".organism" / "organism.json").is_file() and ino_key(Path(k)) != me:
                return k
        except OSError:
            continue
    return None


def pin(root: Path, oid: str, force: bool = True) -> str:
    """Record oid for this organism folder (path and inode). force: `organism init` made a new organism here (a reset
    into the same folder), so its new id replaces an earlier pin. Not from inside a session."""
    key = str(Path(root).resolve())
    keys = [key] + ([ino_key(root)] if ino_key(root) else [])
    pins_p = machine_dir() / PINS
    if os.environ.get(MARK) or oc.member_session() or not re.fullmatch(ID_RE, oid):
        return oid
    try:
        fd = os.open(machine_dir() / f".{PINS}.lock", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                pins = json.loads(pins_p.read_text())
                pins = pins if isinstance(pins, dict) else {}
            except (OSError, ValueError):
                pins = {}
            for k in keys:
                if not force and isinstance(pins.get(k), str) and re.fullmatch(ID_RE, pins[k]):
                    return pins[k]
            for k in keys:
                pins[k] = oid
            if len(pins) > PINS_MAX:      # forget folders that no longer hold an organism (test dirs, deleted ones)
                pins = {k: v for k, v in pins.items() if k.startswith("ino:") or (Path(k) / ".organism").is_dir()}
                pins = dict(list(pins.items())[-PINS_MAX:])
            tmp = pins_p.with_name(f"{PINS}.tmp.{os.getpid()}")
            with open(tmp, "w") as fh:
                fh.write(json.dumps(pins, indent=1) + "\n")
            os.replace(tmp, pins_p)
        finally:
            os.close(fd)
    except OSError:
        pass
    return oid


def state_base() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "organism"


def state_dir(root: Path) -> Path:
    """The turtle's private state for this organism, outside the organism tree (members' sandboxes and git never see
    it): control, stats, spend ledger, loop lock, heartbeat (review F3, F17)."""
    d = state_base() / org_id(root) / "turtle"
    d.mkdir(parents=True, exist_ok=True)
    return d


def note_stop(root: Path, by: str, why: str) -> None:
    """Say who is about to stop this organism's loop and why; the loop puts it in its last heartbeat, so 'stopped' is
    never without a reason (U2 D3). Written only where the loop's private state already exists."""
    d = state_base() / org_id(root) / "turtle"
    if not d.is_dir():
        return
    try:
        oc.atomic_write(d / "stop_request.json", json.dumps({"at": time.time(), "by": by, "why": why}) + "\n")
    except OSError:
        pass


def machine_dir() -> Path:
    """Machine-wide turtle files (the per-machine slot lock and machine.json). Fixed per user from HOME, never from
    XDG_STATE_HOME: a shell, cron and the systemd user manager can see different XDG values, and two different 'machine'
    locks would let two sessions start (review S7). ORGANISM_MACHINE_DIR overrides it for hermetic tests only."""
    d = Path(os.environ.get("ORGANISM_MACHINE_DIR") or Path.home() / ".local" / "state" / "organism")
    d.mkdir(parents=True, exist_ok=True)
    return d


def box_scope(root: Path) -> bool:
    """One machine-wide answer (review C6): <machine_dir>/machine.json {"slot_scope": "box"|"organism"}.
    Default box: one AI session per machine across all organisms (owner decision 2026-12-11)."""
    try:
        return json.loads((machine_dir() / "machine.json").read_text()).get("slot_scope", "box") == "box"
    except (OSError, ValueError):
        return True


def lock_path(root: Path) -> Path:
    if box_scope(root):
        return machine_dir() / "slot.lock"      # one session for every organism of this user (owner setting)
    return state_dir(root) / "slot.lock"


def flock_held(p: Path) -> bool:
    """Is a flock held on p by anyone? Read from /proc/locks so probing never collides with a real try_take (review
    C20); falls back to a non-blocking probe where there is no lock table (macOS): a probe holds the lock for
    microseconds, and take_nb() retries briefly so a probe never makes a real take fail."""
    try:
        st = os.stat(p)
    except OSError:
        return False
    lines = None
    if proc.has_lock_table():
        try:
            lines = Path("/proc/locks").read_text().splitlines()
        except OSError:
            lines = None
    if lines is not None:
        want = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
        for ln in lines:
            f = ln.split()
            if len(f) >= 6 and f[1] == "FLOCK" and f[5].lower() == want.lower():
                return True
        return False
    try:
        fd = os.open(p, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def take_nb(fd) -> bool:
    """flock(LOCK_EX|LOCK_NB) on fd. Without a lock table (macOS) someone's flock_held() probe may hold the lock for a
    few microseconds: retry for up to 0.3 s before calling it taken (review C20 on systems without /proc/locks)."""
    tries = 1 if proc.has_lock_table() else 7
    for i in range(tries):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if i + 1 < tries:
                time.sleep(0.05)
    return False


def loop_running(root: Path) -> bool:
    return flock_held(state_dir(root) / "loop.lock")


def holder_path(root: Path) -> Path:
    return lock_path(root).with_suffix(".json")


class Slot:
    """The held slot. fd is inheritable: pass it to the session (subprocess pass_fds=slot.inherit)."""

    def __init__(self, root: Path, fd: int, who: str, turn: str):
        self.root, self.fd, self.who, self.turn = root, fd, who, turn

    @property
    def inherit(self) -> tuple:
        """Descriptors the session inherits: the lock, so it stays held while an orphan session lives. Windows ends a
        byte-range lock with the process that took it, whoever else holds the handle, so it cannot outlive the loop
        there; the session gets none and an orphan is found by checks 2 and 3 (marker, registry; winproc reads the
        marker from each process's parameter block)."""
        return () if os.name == "nt" else (self.fd,)

    def release(self) -> None:
        if self.fd >= 0:
            try:
                h = holder_path(self.root)
                cur = json.loads(h.read_text())
                if cur.get("turn") == self.turn:
                    h.unlink()
            except (OSError, ValueError):
                pass
            os.close(self.fd)   # the lock is dropped only when every inheritor has closed it too
            self.fd = -1

    def env(self) -> dict:
        return {MARK: f"{org_id(self.root)}/{self.turn}", "ORGANISM_SLOT_FD": str(self.fd)}


def try_take(root: Path, who: str, turn: str) -> Slot | None:
    """Take the slot without waiting. None = someone (a session, the concierge, an orphan) holds it."""
    p = lock_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    if not take_nb(fd):
        os.close(fd)
        return None
    hi = fcntl.fcntl(fd, fcntl.F_DUPFD, 20)     # >= 20: clear of the shell's own descriptors (water.sh uses 9)
    os.close(fd)
    fd = hi
    os.set_inheritable(fd, True)
    oc.atomic_write(holder_path(root), json.dumps({"who": who, "turn": turn, "pid": os.getpid(),
                                                   "since": oc.utc_now()}) + "\n")
    return Slot(root, fd, who, turn)


def is_held(root: Path) -> bool:
    return flock_held(lock_path(root))


def holder(root: Path) -> dict | None:
    try:
        return json.loads(holder_path(root).read_text()) if is_held(root) else None
    except (OSError, ValueError):
        return {"who": "unknown"} if is_held(root) else None


def marked(root: Path, turn: str | None = None, own: bool = False) -> list[int]:
    """Pids of live processes carrying a turn marker. In box scope (turn None, own False) any organism's marker counts,
    because it keeps the machine's one slot busy; own=True limits it to this organism (used before killing anything:
    box scope blocks other organisms, it never ends their sessions, review S7). Excludes this process."""
    pref = f"{MARK}={org_id(root)}/".encode()
    want = pref + turn.encode() if turn else None
    if turn is None and not own and box_scope(root):
        pref = f"{MARK}=".encode()      # per machine: a turn of any organism keeps the slot busy
    me = os.getpid()
    out = []
    # Windows: the console host Windows starts for every console program inherits that program's environment (the
    # marker too) but is bookkeeping, not work: never a turn's process (W4c run 52003861586; same rule as lib/win
    # winjobs for group membership), and only as the system's own System32 image
    conhost = os.path.normcase(os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "conhost.exe")) \
        if os.name == "nt" else None
    for n in proc.pids():
        if n == me:
            continue
        if conhost and os.path.normcase(proc.exe(n) or "") == conhost:
            continue
        env = proc.environ(n)
        if not env:
            continue
        for kv in env.split(b"\0"):
            if kv.startswith(pref) and (want is None or kv == want):
                if proc.state(n) != "Z":   # zombies have exited: they hold nothing
                    out.append(n)
                break
    return sorted(out)


def sweep(root: Path, turn: str, grace: float = 10.0) -> list[int]:
    """End every process still carrying this turn's marker: TERM, then KILL after grace. Returns the pids found."""
    found = marked(root, turn)
    if not found:
        return []
    for p in found:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    end = time.time() + grace
    while time.time() < end and marked(root, turn):
        time.sleep(0.2)
    for p in marked(root, turn):
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    end = time.time() + 5
    while time.time() < end and marked(root, turn):
        time.sleep(0.1)
    return found


def sweep_all(root: Path) -> list[int]:
    """End every process carrying any turn marker of this organism (used only when no one holds the slot)."""
    found = marked(root, own=True)
    for p in found:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(3)
    for p in marked(root, own=True):
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass
    return found


def busy_reason(root: Path) -> str | None:
    """Why a new session may not start now (None = free). Does not take the slot."""
    h = holder(root)
    if h:
        return f"the slot is held by {h.get('who', 'unknown')}"
    m = marked(root)
    if m:
        return f"{len(m)} process(es) from an earlier session still running (pid {m[0]})"
    import sessions
    live = sessions.alive_readonly(root)
    if live:
        return f"a session of {live[0].get('member')} is registered as live (pid {live[0].get('pid')})"
    return None


def instance(root: Path, who: str) -> tuple["Slot | None", dict, list[str], object]:
    """For a model session started outside the loop (the console's concierge, the Claude provider test) in a turtle
    organism: (slot or None if busy, env additions, command prefix, preexec_fn). The child runs with the turn marker,
    in the turn scope unit when systemd is reachable (so systemd itself refuses a concurrent turn), and dies with its
    parent (PR_SET_PDEATHSIG), so a console crash cannot leave it running unseen (review F2)."""
    import secrets
    tid = f"{who}-{secrets.token_hex(4)}"
    s = try_take(root, who, tid)
    if s is None:
        return None, {}, [], None
    env = {MARK: f"{org_id(root)}/{tid}"}
    prefix = []
    try:
        import subprocess
        if os.environ.get("ORGANISM_TURTLE_SCOPE", "auto") != "0" and proc.backend() == "linux" and subprocess.run(
                ["systemd-run", "--user", "--scope", "--quiet", "--collect", "true"], capture_output=True,
                timeout=10).returncode == 0:
            prefix = ["systemd-run", "--user", "--scope", "--quiet", "--collect",
                      f"--unit=organism-{org_id(root)}-turn", "--"]
    except Exception:
        prefix = []
    return s, env, prefix, proc.pdeathsig()     # None on macOS: no such call; the marker and the slot still hold


def is_turtle(root: Path) -> bool:
    try:
        return json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode") == "turtle"
    except (OSError, ValueError):
        return False


def run_model_session(root: Path, who: str, cmd: list[str], **kw):
    """subprocess.run for a model session started by the console (concierge, Claude provider test). Outside turtle
    mode: a plain run. In turtle mode: only if the one slot is free (else returns None and asks the loop to give the
    owner the next slot), with the turn marker, in the turn scope unit, dying with the console (review F2, F19)."""
    import subprocess
    # review S1: the mode flag lives in the organism tree (members can edit it); a running loop or a held machine
    # slot means one-at-a-time applies whatever the flag says (same rule as the water gate's "turtle active")
    if not (is_turtle(root) or loop_running(root) or (box_scope(root) and is_held(root))):
        return subprocess.run(cmd, **kw)
    s, env_add, prefix, pre = instance(root, who)
    if s is not None and _other_session(root):
        # review C9 (a)(b): the lock alone is not enough. An orphan agent whose starter died holds no lock, and the
        # owner's own open session holds none either; the loop refuses to launch in both cases, so must we.
        s.release()
        s = None
    if s is None:
        y = root / ".organism" / "turtle" / "yield.json"
        y.parent.mkdir(parents=True, exist_ok=True)
        until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + YIELD_SEC))
        oc.atomic_write(y, json.dumps({"until": until, "why": f"you asked for the {who}; it runs next"}) + "\n")
        return None
    env = dict(kw.pop("env", None) or os.environ)
    env.update(env_add)
    r, t0 = None, time.time()
    guard = None
    try:
        if pre is None:                 # macOS: no PR_SET_PDEATHSIG
            guard = _console_guard(root, s.turn)
        r = subprocess.run(prefix + cmd, env=env, preexec_fn=pre, **kw)
    finally:
        # review S8: record spend even on a timeout (cost unknown then: minutes only); end anything it left behind
        # BEFORE the slot is free, so the next session never shares a scope or a marker with it (S6)
        _ledger_add(root, who, s.turn, env, getattr(r, "stdout", None), minutes=(time.time() - t0) / 60,
                    timed_out=r is None)
        try:
            sweep(root, s.turn, grace=3)
            if prefix:
                subprocess.run(["systemctl", "--user", "stop", f"organism-{org_id(root)}-turn.scope"],
                               capture_output=True, timeout=30)
        except Exception:
            pass
        s.release()
        if guard is not None:
            try:
                os.write(guard, b"done")       # ended here: the guard leaves quietly
            except OSError:
                pass
            finally:
                try:
                    os.close(guard)
                except OSError:
                    pass
        try:
            (root / ".organism" / "turtle" / "yield.json").unlink()
        except OSError:
            pass
    return r


_GUARD = r"""
import os, sys
from pathlib import Path
fd, kit, root, turn = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
if os.name == "nt":                 # Windows passes the pipe's handle, not a descriptor number
    import msvcrt
    fd = msvcrt.open_osfhandle(fd, os.O_RDONLY | os.O_BINARY)
sys.path.insert(0, os.path.join(kit, "core", "turtle"))
import slot                         # now: an app update may replace the bundle before the console dies
got = b""
while True:
    try:
        b = os.read(fd, 64)
    except InterruptedError:
        continue
    except OSError:
        b = b""
    if not b:
        break
    got += b
if b"done" not in got:              # the console died before it ended the session: end the session now
    slot.sweep(Path(root), turn, grace=3)
"""


def _console_guard(root: Path, turn: str) -> "int | None":
    """Where a child cannot be made to die with its parent (macOS has no PR_SET_PDEATHSIG): a small watcher holding
    the read end of a pipe whose write end only the console holds. The console closes it with "done" after its own
    sweep; if the console dies first (killed, crashed) the kernel closes it without "done" and the watcher ends every
    process carrying this turn's marker, so the model session still dies with the console (review F2; test_turtle
    'its model session died with it' was red on every Mac run since 0.1.7). Returns the write end, or None."""
    import subprocess
    try:
        rfd, wfd = os.pipe()
    except OSError:
        return None
    try:
        os.set_inheritable(rfd, True)
        env = {k: v for k, v in os.environ.items() if k != MARK}      # the watcher is never itself marked
        arg, kw = str(rfd), {"pass_fds": (rfd,)}
        if os.name == "nt":             # no pass_fds on Windows: inherit exactly the pipe's handle
            import msvcrt
            h = msvcrt.get_osfhandle(rfd)
            si = subprocess.STARTUPINFO()
            si.lpAttributeList = {"handle_list": [h]}
            arg, kw = str(h), {"startupinfo": si}
        w = subprocess.Popen([sys.executable, "-I", "-B", "-c", _GUARD, arg, str(KIT), str(root), turn],
                             env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **kw)
        import threading
        threading.Thread(target=w.wait, daemon=True).start()      # reaped when it ends: no zombie, no warning
    except Exception:
        os.close(wfd)
        wfd = None
    finally:
        os.close(rfd)
    try:
        if wfd is not None:
            os.set_inheritable(wfd, False)      # the model session must not hold it open after the console dies
    except OSError:
        pass
    return wfd


YIELD_SEC = 120     # review C9 (d): a console request reserves the next slot briefly, not for 10 minutes


def yield_active(y: Path) -> dict | None:
    """The console's 'give me the next slot' request, if still valid. The file sits in the organism tree, so a member
    could write a far-future 'until': it is honoured for at most YIELD_SEC after it was written (review C9 (d))."""
    try:
        d = json.loads(y.read_text())
        age = time.time() - y.stat().st_mtime
    except (OSError, ValueError):
        return None
    try:      # review S2: UTC string -> epoch with timegm (mktime + timezone is an hour off under daylight saving)
        import calendar
        until = calendar.timegm(time.strptime(str(d.get("until")), "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, OverflowError):
        return None
    now = time.time()
    if until <= now or age > YIELD_SEC + 5 or age < -5:
        return None
    return d


def _other_session(root: Path) -> bool:
    """True when some other AI session is alive although we hold the lock: marked leftovers, a registered live session,
    or a harness root the watcher sees (the owner's own session; box scope counts every organism)."""
    try:
        if marked(root):
            return True
        import sessions
        if sessions.alive_readonly(root):
            return True
        import watch
        return bool(watch.foreign(root, org_id(root), box_scope(root)))
    except Exception:
        return True      # review S9: fail closed; the console asks for the next slot instead


def _ledger_add(root: Path, who: str, tid: str, env: dict, stdout, minutes: float | None = None,
                timed_out: bool = False) -> None:
    """Review C9 (c): the concierge and the provider test spend money too. Their reported cost goes into the loop's
    spend ledger (billing api only when an API key was in the session's environment; a signed-in account is a
    subscription and costs no money per call)."""
    usd = 0.0
    for line in reversed(str(stdout or "").splitlines()):
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if isinstance(j, dict) and j.get("type", "result") == "result":
            try:
                usd = float(j.get("total_cost_usd") or 0)
            except (TypeError, ValueError):
                usd = 0.0
            break
    if not (usd == usd) or usd < 0 or usd > 1000:      # NaN, negative or absurd -> ignore
        usd = 0.0
    billing = "api" if env.get("ANTHROPIC_API_KEY") else "subscription"
    rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "turn": tid, "member": who, "pipe": "claude",
           "credential": "claude-api-key" if billing == "api" else "claude-account", "billing": billing, "usd": usd,
           "source": "reported" if usd else ("timed_out" if timed_out else "none"),
           "minutes": round(minutes, 2) if minutes is not None else None, "console": True}
    try:
        with open(state_dir(root) / "ledger.jsonl", "a") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass
