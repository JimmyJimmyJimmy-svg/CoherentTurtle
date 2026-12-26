"""organism_common — Python twin of lib/common.sh (same names, snake_case). Stdlib only.
Import from a toolkit script:  sys.path.insert(0, str(Path(__file__).resolve().parents[N] / "lib"))
"""
from __future__ import annotations
import json, os, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

if os.name == "nt":
    # Windows port: the toolkit refuses to run without its Windows layer (binary descriptors, O_NOFOLLOW, atomic
    # append; lib/win/seedling_win.py). The pinned Python loads it at start; any other start loads it here, then checks.
    sys.path.append(str(Path(__file__).resolve().parent / "win"))
    import seedling_win  # noqa: E402
    seedling_win.check()

KIT = Path(__file__).resolve().parents[1]
RESERVED_IDS = {"root", "owner", "kit", "organism", "walls", "patches", "surprises", "archive", "logs", "stewards",
                "sub-roots", "templates", "all", "none"}


def log(msg: str) -> None:
    print(f"[organism] {msg}", file=sys.stderr)


# macOS ships placeholder programs for the Command Line Developer Tools: /usr/bin/git, python3, make, ... exist, but
# running one opens an "install the developer tools" dialog when the tools are not installed. They count as absent.
CLT_STUBS = {"git", "python3", "pip3", "make", "cc", "gcc", "clang", "c++", "g++", "lldb", "svn", "xcrun"}
_CLT: dict = {}


def real_tool(name: str) -> str | None:
    """shutil.which(name), except a macOS developer-tools placeholder when those tools are not installed (never run)."""
    import shutil
    import subprocess
    p = shutil.which(name)
    if not p or sys.platform != "darwin" or name not in CLT_STUBS or os.path.dirname(os.path.realpath(p)) != "/usr/bin":
        return p
    if "ok" not in _CLT:
        try:   # xcode-select -p only prints where the tools are (exit 2 when they are not); it never opens the dialog
            _CLT["ok"] = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _CLT["ok"] = False
    return p if _CLT["ok"] else None


def die(msg: str, code: int = 1) -> None:
    print(f"[organism] error: {msg}", file=sys.stderr)
    sys.exit(code)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")


def org_root() -> Path:
    env = os.environ.get("ORGANISM_ROOT")
    if env:
        p = Path(env)
        if not (p / ".organism" / "organism.json").is_file():
            die(f"ORGANISM_ROOT={env} is not an organism (no .organism/organism.json)")
        return p
    d = Path.cwd().resolve()
    for cand in [d, *d.parents]:
        if (cand / ".organism" / "organism.json").is_file():
            os.environ["ORGANISM_ROOT"] = str(cand)
            return cand
    die("not inside an organism (run 'organism init <dir>', cd into one, or set ORGANISM_ROOT; turtle status|install|uninstall, urgent and doctor also take --org DIR)")
    raise SystemExit(1)


def known_organisms() -> list[Path]:
    """Organisms registered on this machine for this user: the ones whose turtle service is installed (launchd agents
    ~/Library/LaunchAgents/to.organism.turtle.<id>.plist, systemd user units organism-turtle-<id>.service). Used by
    commands run outside any organism (organism turtle uninstall from the home folder)."""
    import glob
    import plistlib
    found: list[Path] = []
    for f in sorted(glob.glob(str(Path.home() / "Library" / "LaunchAgents" / "to.organism.turtle.*.plist"))):
        if f.endswith(".ensure.plist"):
            continue
        try:
            with open(f, "rb") as fh:
                d = plistlib.load(fh)
            r = (d.get("EnvironmentVariables") or {}).get("ORGANISM_ROOT") or d.get("WorkingDirectory")
        except Exception:
            continue
        if r:
            found.append(Path(r))
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    for f in sorted(glob.glob(str(cfg / "organism-turtle-*.service"))):
        try:
            for line in Path(f).read_text(errors="replace").splitlines():
                if line.startswith("Environment=ORGANISM_ROOT="):
                    found.append(Path(line.split("=", 2)[2].strip()))
        except OSError:
            continue
    out: list[Path] = []
    for r in found:
        if (r / ".organism" / "organism.json").is_file() and r not in out:
            out.append(r)
    return out


def registry_path() -> Path:
    return org_root() / ".organism" / "registry.json"


_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def load_env() -> None:
    """Export KEY=VALUE from ORGANISM_ROOT/.env into os.environ (existing vars win). Never prints values."""
    f = org_root() / ".env"
    if not f.is_file():
        return
    # Same rule as lib/common.sh: environment wins; else the LAST non-empty .env line wins; empty = unset.
    found: dict[str, str] = {}
    for line in f.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _ENV_LINE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if val:
            found[key] = val
    for key, val in found.items():
        if not os.environ.get(key):
            os.environ[key] = val


def json_get(path: Path, dotted: str, default=None):
    try:
        obj = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
    for part in [p for p in dotted.strip(".").split(".") if p]:
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return default
    return obj


def atomic_write(path: Path, text: str) -> None:
    path = Path(path)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import organism_events
    organism_events.unlink_dir_links(path)      # never into a folder link a task left in walls/, logs/ ... (M10)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{os.urandom(3).hex()}")
    with open(tmp, "w") as fh:   # fsync file then directory: a power cut leaves the old or the new file, never empty
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    try:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    _settings_written(path)


# 0.2 M4: the organism settings the turtle's safety checks watch (core/turtle/immune.py DNA_SETTINGS). When the kit
# writes one outside a task (the person's model choice, rename, `turtle on`, `organism pipe`), the checks record it as
# the person's change instead of alerting (review 020 test.6 N2). Inside a task: nothing (the task's end counts it).
_WATCHED_SETTINGS = ("registry.json", "organism.json", "open_endpoints.json")


def _settings_written(path: Path) -> None:
    if path.name not in _WATCHED_SETTINGS or path.parent.name != ".organism":
        return
    try:
        if os.environ.get("ORGANISM_TURN") or member_session():
            return
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "turtle"))
        import immune
        root = path.parent.parent
        if immune.store_exists(root):
            immune.accept_paths(root, [f".organism/{path.name}"], "your settings")
    except Exception:      # noqa: BLE001 -- the checks never stop a write
        pass


def slug_ok(s: str) -> bool:
    return bool(re.fullmatch(r"[a-z][a-z0-9-]{1,23}", s)) and not s.endswith("-") and "--" not in s \
        and s not in RESERVED_IDS


def require_cmd(*cmds: str) -> None:
    import shutil
    missing = [c for c in cmds if shutil.which(c) is None]
    if missing:
        die(f"missing command(s): {' '.join(missing)}")


SESSION_MARKERS = ("ORGANISM_MEMBER", "WATERING_DOMAIN", "ORGANISM_PIPE_USED")


def member_session() -> str | None:
    """The member whose agent session this process runs in, or None for the owner's own shell.
    Two signals: the variables `organism water` exports, and (harder to shed) an ancestor process that is the session
    runner core/water/run_session.py. A session that detaches itself from its runner and clears its environment is not
    caught; owner-only gates built on this are a strong default, not a sandbox (see docs/CONSOLE.md)."""
    for k in SESSION_MARKERS:
        if os.environ.get(k):
            return os.environ[k]
    import organism_proc as proc
    pid = os.getpid()
    for _ in range(64):
        ppid = proc.ppid(pid)
        if ppid is None or ppid <= 1:
            return None
        av = proc.argv(ppid)
        if av is None:
            return None
        cmd = [a.encode() for a in av]
        if any(c.endswith(b"core/water/run_session.py") for c in cmd):
            i = next(n for n, c in enumerate(cmd) if c.endswith(b"core/water/run_session.py"))
            return cmd[i + 1].decode(errors="replace") if len(cmd) > i + 1 else "unknown-member"
        pid = ppid
    return None


def refuse_in_member_session(what: str) -> None:
    m = member_session()
    if m:
        why = next((f"${k} is set" for k in SESSION_MARKERS if os.environ.get(k)), "its session runner is an ancestor")
        die(f"{what} is owner-only: this shell is member '{m}'s agent session ({why}). A member can explain and recommend, "
            "never decide (F-CT-6). Run it from your own shell or the console.", 3)


def stale_registrations() -> list[str]:
    """Turtle services whose organism folder is gone (review M2): one line each with the commands that remove them,
    since organism commands need the organism itself."""
    import glob
    import plistlib
    out: list[str] = []
    for f in sorted(glob.glob(str(Path.home() / "Library" / "LaunchAgents" / "to.organism.turtle.*.plist"))):
        if f.endswith(".ensure.plist"):
            continue
        try:
            with open(f, "rb") as fh:
                d = plistlib.load(fh)
        except Exception:
            continue
        r = (d.get("EnvironmentVariables") or {}).get("ORGANISM_ROOT") or d.get("WorkingDirectory") or ""
        if r and not (Path(r) / ".organism" / "organism.json").is_file():
            lab = d.get("Label") or Path(f).stem
            ens = f[:-len(".plist")] + ".ensure.plist"
            out.append(f"{r} (gone): launchctl bootout gui/$(id -u)/{lab}; launchctl bootout gui/$(id -u)/{lab}.ensure; "
                       f"rm -f '{f}' '{ens}'")
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    for f in sorted(glob.glob(str(cfg / "organism-turtle-*.service"))):
        try:
            r = next((ln.split("=", 2)[2].strip() for ln in Path(f).read_text(errors="replace").splitlines()
                      if ln.startswith("Environment=ORGANISM_ROOT=")), "")
        except OSError:
            continue
        if r and not (Path(r) / ".organism" / "organism.json").is_file():
            u = Path(f).name
            out.append(f"{r} (gone): systemctl --user disable --now {u}; rm -f '{f}'; systemctl --user daemon-reload")
    return out


if __name__ == "__main__" and sys.argv[1:] == ["known"]:
    for _r in known_organisms():
        print(_r)
if __name__ == "__main__" and sys.argv[1:] == ["stale"]:
    for _r in stale_registrations():
        print(_r)


def open_append(path, mode: int = 0o644):
    """Append to a file in an organism folder without following a link a task left there (organism_events.open_append)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import organism_events
    return organism_events.open_append(path, mode)
