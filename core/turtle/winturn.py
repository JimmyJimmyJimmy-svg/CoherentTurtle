"""winturn.py — a task turn on Windows runs inside a jail (lib/win/winjail.py), the counterpart of the macOS turn
sandbox (core/turtle/access.sandbox_profile). Plan: oss-release WINDOWS_PORT_PLAN.md, W4c.

What the turn may use (granted once per folder to capability SIDs, never per task):
  kit_sid()        the toolkit (read + run): its Python, Git for Windows' bash, OpenCode, the scripts
  files_sid(org)   modify: the organism's folder, the folders the person added (access.folders), and the agent tools'
                   own folders (OpenCode's data, state, cache and config; never the turtle's own state)
  internetClient   only when the turn's network is open (not for a tainted / browser turn, as on the Mac)
Everything else is closed by the AppContainer: the person's other files, Turtle's private files (W1q lists name no
container), Credential Manager (W5: refused from inside a jail), the second-secret file. The PC's loopback servers the
turn needs (the model engine, the live tap, the network proxy) are forwarded to ports inside the jail through the
pipe bridge; the turn is told which in ORGANISM_JAIL_PORTS and lib/model_probe.inside() rewrites its addresses.

Known open (the owner accepted it, 2026-12-26): a plain AppContainer reads parts of the person's registry (environment
variables incl. keys set with setx, the recent-documents list). Said plainly in Safety and the README.

  start(root, state_dir, kit, cmd, env, ports, internet) -> Turn   (Popen-like: pid, stdout, poll, wait, kill, close)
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

# OpenCode's own folders under the person's home (xdg-basedir defaults on Windows) and under the XDG variables
OPENCODE_DIRS = (".local/share/opencode", ".local/state/opencode", ".cache/opencode", ".config/opencode")
XDG = ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME")
_GRANTED: set = set()          # (path, sid, rights) done by this process: icacls is read once per folder per loop


def tool_dirs(home: Path | None = None) -> list[Path]:
    """The agent tools' own folders a turn writes (made here first: a jailed process cannot create their parents)."""
    h = Path(home or os.environ.get("USERPROFILE") or Path.home())
    out = [h / d for d in OPENCODE_DIRS]
    for v in XDG:
        x = os.environ.get(v, "")
        if x and os.path.isabs(x):
            out.append(Path(x) / "opencode")
    return list(dict.fromkeys(out))


def _ensure(wj, path: Path, sid: str, rights: str) -> None:
    key = (str(path), sid, rights)
    if key in _GRANTED:
        return
    wj.ensure_grant(path, sid, rights)
    _GRANTED.add(key)


def grants(wj, org_id: str, root: Path, kit: Path, folders: list[str]) -> list[str]:
    """Grant what a turn of this organism may use; returns the capability SIDs its jail carries."""
    fs, ks = wj.files_sid(org_id), wj.kit_sid()
    _ensure(wj, kit, ks, "RX")
    _ensure(wj, root, fs, "M")
    for f in folders:
        if os.path.isdir(f):
            _ensure(wj, Path(f), fs, "M")
    for d in tool_dirs():
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        _ensure(wj, d, fs, "M")
    return [fs, ks]


class Turn:
    """A jailed turn, used where turtle.py used the turn's Popen: pid, stdout (bytes), poll(), wait(), kill()."""

    def __init__(self, jail, proc, rfd: int, ports: dict):
        self.jail, self._p, self.pid, self.ports = jail, proc, proc.pid, ports
        self.stdout = os.fdopen(rfd, "rb")
        self.returncode = None

    def poll(self):
        self.returncode = self._p.poll()
        return self.returncode

    def wait(self, timeout: float | None = None):
        self.returncode = self._p.wait(timeout)
        return self.returncode

    def kill(self) -> None:
        """Stop the whole turn at once (every process in its job, its own servers too)."""
        self.jail.terminate(1)

    def pids(self) -> list[int]:
        return self.jail.pids()

    def close(self) -> None:
        try:
            self.jail.close()
        finally:
            self._p.close()
            try:
                self.stdout.close()
            except OSError:
                pass


def start(root: Path, state_dir: Path, kit: Path, org_id: str, cmd: list[str], env: dict, folders: list[str],
          ports: list[int], internet: bool) -> Turn:
    """Start the turn's command in a new jail. ports: loopback ports outside the turn must reach (forwarded)."""
    import winjail as wj
    records = state_dir / "jails"
    try:
        wj.sweep(records)                 # profiles a crashed loop left behind
    except OSError:
        pass
    caps = grants(wj, org_id, root, kit, folders)
    if internet:
        caps.append(wj.CAP_INTERNET_CLIENT)
    jail = wj.Jail(f"turn.{org_id}", caps, records=records)
    try:
        want = {int(p): 0 for p in ports if p}
        mapping = jail.bridge(str(kit / ".tools" / "python" / "python.exe"), forwards=want) if want else {}
        e = {k: v for k, v in env.items() if v is not None}
        for k in wj.PROFILE_ENV:
            if k in os.environ and k not in e:
                e[k] = os.environ[k]
        e.update(TEMP=jail.temp, TMP=jail.temp, TMPDIR=jail.temp, ORGANISM_JAILED="1",
                 ORGANISM_JAIL_PORTS=json.dumps({str(o): i for o, i in mapping.items()}))
        rfd, wfd = os.pipe()
        try:
            p = jail.spawn(cmd, cwd=str(root), env=e, stdout=wfd, stderr=wfd)
        except BaseException:
            os.close(rfd)
            raise
        finally:
            os.close(wfd)
        return Turn(jail, p, rfd, mapping)
    except BaseException:
        jail.close()
        raise


def probe_in_turn_jail(root: Path, state_dir: Path, kit: Path, org_id: str, argv: list[str], folders: list[str],
                       timeout: float = 120) -> tuple[int, str]:
    """Run argv in a jail made exactly as start() makes a turn's (same grants and capabilities, network closed):
    the W4 gate's way to prove what a task can and cannot read without depending on a model's choices."""
    t = start(root, state_dir, kit, org_id, argv, dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), folders, [], False)
    out: list[bytes] = []
    th = threading.Thread(target=lambda: out.append(t.stdout.read()), daemon=True)
    th.start()
    try:
        rc = t.wait(timeout)
    finally:
        t.close()
    th.join(5)
    return rc, b"".join(out).decode("utf-8", "replace")
