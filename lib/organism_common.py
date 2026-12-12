"""organism_common — Python twin of lib/common.sh (same names, snake_case). Stdlib only.
Import from a toolkit script:  sys.path.insert(0, str(Path(__file__).resolve().parents[N] / "lib"))
"""
from __future__ import annotations
import json, os, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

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
    die("not inside an organism (run 'organism init <dir>' or set ORGANISM_ROOT)")
    raise SystemExit(1)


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
