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

    def __init__(self, jail, proc, rfd: int | None, ports: dict):
        self.jail, self._p, self.pid, self.ports = jail, proc, proc.pid, ports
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
            if getattr(self, "drives", None):
                self.drives.close()
            try:
                if self.stdout:
                    self.stdout.close()
            except OSError:
                pass


def start(root: Path, state_dir: Path, kit: Path, org_id: str, cmd: list[str], env: dict, folders: list[str],
          ports: list[int], internet: bool, prepare=None, out_fd: int | None = None, cwd: str | None = None) -> Turn:
    """Start a command in a new jail made for this organism's turns. ports: loopback ports outside the jail must
    reach (forwarded). prepare(env, mapping): last changes to the environment once the inside ports are known.
    out_fd: where its output goes (default: a pipe, read through Turn.stdout)."""
    import winjail as wj
    records = state_dir / "jails"
    try:
        wj.sweep(records)                 # profiles a crashed loop left behind
    except OSError:
        pass
    caps = grants(wj, org_id, root, kit, folders)
    if internet:
        caps.append(wj.CAP_INTERNET_CLIENT)
    jail = wj.Jail(f"turn.{org_id}", caps, records=records, inner_breakaway=True)
    try:
        want = {int(p): 0 for p in ports if p}
        mapping = jail.bridge(str(kit / ".tools" / "python" / "python.exe"), forwards=want) if want else {}
        e = {k: v for k, v in env.items() if v is not None}
        for k in wj.PROFILE_ENV:
            if k in os.environ and k not in e:
                e[k] = os.environ[k]
        e.update(TEMP=jail.temp, TMP=jail.temp, TMPDIR=jail.temp, ORGANISM_JAILED="1",
                 ORGANISM_JAIL_PORTS=json.dumps({str(o): i for o, i in mapping.items()}))
        if prepare:
            prepare(e, mapping)
        if out_fd is not None:
            return Turn(jail, jail.spawn(cmd, cwd=cwd or str(root), env=e, stdout=out_fd, stderr=out_fd), None, mapping)
        rfd, wfd = os.pipe()
        try:
            p = jail.spawn(cmd, cwd=cwd or str(root), env=e, stdout=wfd, stderr=wfd)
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


SPEC_ENV = "ORGANISM_WIN_JAIL"     # set by the turtle for a turn's runner: where the agent's jail comes from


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


def _rewrite_config(e: dict, mapping: dict) -> None:
    """OpenCode's provider address (built outside the jail) -> the forwarded port inside (model_probe.inside)."""
    raw = e.get("OPENCODE_CONFIG_CONTENT")
    if not raw or not mapping:
        return
    sys.path.insert(0, str(KIT / "lib"))
    import model_probe
    try:
        cfg = json.loads(raw)
    except ValueError:
        return
    old = os.environ.get("ORGANISM_JAIL_PORTS")
    os.environ["ORGANISM_JAIL_PORTS"] = json.dumps(mapping)      # model_probe.inside reads the map from here
    try:
        for prov in (cfg.get("provider") or {}).values():
            opts = prov.get("options") or {}
            if isinstance(opts.get("baseURL"), str):
                opts["baseURL"] = model_probe.inside(opts["baseURL"])
    finally:
        if old is None:
            os.environ.pop("ORGANISM_JAIL_PORTS", None)
        else:
            os.environ["ORGANISM_JAIL_PORTS"] = old
    e["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg)


def _free_letter() -> str | None:
    used = {ln[:2].upper() for ln in __import__("subprocess").run(["subst"], capture_output=True, text=True,
                                                                  creationflags=0x08000000).stdout.splitlines()}
    for c in "TUVWXYZSRQPONMLKJIH":
        if f"{c}:" not in used and not os.path.exists(f"{c}:\\"):
            return c
    return None


def _subst(letter: str, path: str | None) -> bool:
    import subprocess as sp
    a = ["subst", f"{letter}:", path] if path else ["subst", f"{letter}:", "/D"]
    return sp.run(a, capture_output=True, text=True, creationflags=0x08000000).returncode == 0


class _Drives:
    """Measured (run 52007730959): OpenCode in a jail stops at start reading the drive's root ("EPERM lstat C:\\":
    an AppContainer may not read a drive's root folder, on a person's PC either). Started from a drive whose root IS
    the organism (subst: per user, no admin), with its own folders on that drive, it runs. So for the agent the
    organism and the toolkit each get a drive letter for the turn; every path naming them is rewritten."""

    def __init__(self, root: Path, kit: Path):
        self.maps: list[tuple[str, str]] = []           # (C:-form prefix, drive root)
        for d in (root, kit):
            letter = _free_letter()
            if not letter or not _subst(letter, str(d)):
                self.close()
                raise OSError(f"no drive letter could be given to {d}")
            # both spellings of the folder: as given and its long final form (8.3 short names such as RUNNER~1 and
            # links differ from what os.getcwd() says; run 52009153676)
            for form in dict.fromkeys([str(d), os.path.realpath(d)]):
                self.maps.append((os.path.normcase(form).rstrip("\\"), f"{letter}:\\"))

    def path(self, v: str) -> str:
        n = os.path.normcase(v)
        for pre, drv in self.maps:
            if n == pre or n.startswith(pre + "\\"):
                return drv + v[len(pre):].lstrip("\\/")
        return v

    def text(self, v: str) -> str:
        """Paths inside a longer text (OpenCode's config: plugin file URLs, folders)."""
        for pre, drv in self.maps:
            for form, to in (("file:///" + pre.replace("\\", "/"), "file:///" + drv.rstrip("\\")),
                             (pre.replace("\\", "\\\\"), drv.rstrip("\\")),       # JSON-escaped
                             (pre, drv.rstrip("\\")), (pre.replace("\\", "/"), drv.rstrip("\\"))):
                v = _ireplace(v, form, to)
        return v

    def close(self) -> None:
        for letter in dict.fromkeys(drv[0] for _pre, drv in self.maps):
            _subst(letter, None)
        self.maps = []


def _ireplace(text: str, old: str, new: str) -> str:
    import re
    return re.sub(re.escape(old), lambda _m: new, text, flags=re.I) if old else text


def agent(cmd: list[str], spec_json: str, out_fd: int) -> Turn:
    """The agent of a turn (OpenCode and every program it runs) in the turn's jail, started by the runner
    (core/water/run_session.py), which stays outside: the toolkit's bash scripts need Git for Windows' bash, which
    cannot run in a jail (measured), while the agent's own shell is busybox-w32, which can."""
    sp = json.loads(spec_json)
    extra, argv = _split_env(cmd)
    bb = KIT / ".tools" / "busybox"
    env = dict(os.environ)
    env.update(extra)
    root = Path(sp["root"])
    home = root / ".organism" / "agent-home"          # OpenCode's data, state, cache and config for this organism
    for sub in ("data", "state", "cache", "config"):
        (home / sub / "opencode").mkdir(parents=True, exist_ok=True)
    env.update(XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"),
               XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"),
               HOME=str(home), USERPROFILE=str(home))
    sysroot = os.environ.get("SYSTEMROOT", r"C:\Windows")
    env["PATH"] = os.pathsep.join([str(bb), str(KIT / ".tools" / "python"), str(Path(sysroot) / "System32"), sysroot])
    env["OPENCODE_GIT_BASH_PATH"] = str(bb / "bash.exe")
    env.pop(SPEC_ENV, None)

    drives = _Drives(root, KIT)

    def prepare(e: dict, mapping: dict) -> None:
        e["ORGANISM_JAIL_PORTS"] = json.dumps({str(o): i for o, i in mapping.items()})
        _rewrite_config(e, {str(o): i for o, i in mapping.items()})
        for k in list(e):
            if k == "OPENCODE_CONFIG_CONTENT":
                e[k] = drives.text(e[k])
            elif k not in ("PATH",) and ("\\" in e[k] or "/" in e[k]) and len(e[k]) < 4096:
                e[k] = drives.text(e[k]) if (e[k].startswith("[") or e[k].startswith("{")) else drives.path(e[k])
        e["PATH"] = os.pathsep.join(drives.path(x) for x in e["PATH"].split(os.pathsep))
        for k in ("PWD", "OLDPWD", "SHELL"):          # bash's own (MSYS forms like /c/Users/...): never the agent's
            e.pop(k, None)
        if os.environ.get("ORGANISM_OPENCODE_DEBUG"):   # diagnosis: what still names another drive
            import re
            left = sorted(k for k, v in e.items() if k != "PATH" and re.search(r"(^|[^A-Za-z])[A-Za-z]:[\\/]", v)
                          and not any(v.upper().startswith(d[:2]) for _p, d in drives.maps))
            print(f"winturn: agent from {cwd_in}; values naming other drives: {left}", file=sys.stderr, flush=True)

    cwd_in = drives.path(os.getcwd())
    try:
        t = start(root, Path(sp["state_dir"]), KIT, sp["org_id"], [drives.path(argv[0]), *[drives.text(x) for x in
                                                                                           argv[1:]]],
                  env, list(sp.get("folders") or []), [int(x) for x in sp.get("ports") or []], bool(sp.get("internet")),
                  prepare=prepare, out_fd=out_fd, cwd=cwd_in)
    except BaseException:
        drives.close()
        raise
    t.drives = drives
    return t
