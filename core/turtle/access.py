"""What the turtle may touch and do: folders the owner granted, and capabilities (web search, web pages, browser).

folders.json and capabilities.json live in the turtle's private state (owner-only). The turtle always may use its
own organism folder and temp folders; any other folder only when granted. Enforced twice:
  1. the open pipe's OpenCode config: file tools outside the allowed folders are refused (permission
     external_directory), see open_config.py;
  2. on macOS, every turn runs under the system sandbox (sandbox-exec, the mechanism Codex CLI and Claude Code use
     on macOS) with a profile written here: no writes outside allowed folders, no reads of the private folders
     (Desktop, Documents, Downloads, iCloud Drive, Mail, Messages, Photos, ...) unless granted.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sys
from pathlib import Path

HOME = Path.home()
# folders macOS protects (privacy prompts) or that hold the person's private data: never readable unless granted
PRIVATE = ["Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public",
           "Library/Mobile Documents", "Library/Mail", "Library/Messages", "Library/Calendars",
           "Library/Application Support", "Library/Safari", "Library/Cookies", "Library/Keychains",
           "Library/Containers", "Library/Group Containers", "Library/Photos", "Library/CloudStorage",
           ".ssh", ".gnupg", ".aws", ".config", ".docker", ".kube", ".azure", ".netrc", ".git-credentials", ".npmrc",
           ".pypirc", ".zsh_history", ".bash_history", ".python_history", ".psql_history", ".mysql_history"]
# inside PRIVATE folders, what the turtle's own tools must still read (their settings), never the person's data
PRIVATE_EXCEPT = [".config/opencode", "Library/Application Support/Coherent Turtle"]
# folders the toolkit's own tools write their data, caches and logs to (never the person's). Not the toolkit's data
# folder as a whole: it holds the model engines the turtle runs outside the sandbox (see sandbox_profile)
TOOL_WRITABLE = [".local/share/opencode", ".local/state", ".cache", ".config/opencode", ".npm", ".bun/install/cache",
                 "Library/Caches", "Library/Logs"]
# the same tools follow the XDG variables when they are set (OpenCode: $XDG_DATA_HOME/opencode, ...)
XDG_TOOL = [("XDG_DATA_HOME", "opencode"), ("XDG_STATE_HOME", "opencode"), ("XDG_CONFIG_HOME", "opencode"),
            ("XDG_CACHE_HOME", "opencode")]
NEVER_GRANT = ["/", "/System", "/Library", "/Applications", "/usr", "/bin", "/sbin", "/etc", "/private", "/var",
               "/dev", "/opt", "/Volumes"]
CAPS = ("files", "commands", "web_search", "web_fetch", "browser", "pictures", "own_browser", "own_browser_cloud",
        "notifications")
DEFAULT_ON = {"web_search": True, "web_fetch": True, "browser": True, "pictures": True}


@contextlib.contextmanager
def locked(state_dir: Path, name: str):
    """One writer at a time for a read-modify-write of a state file (the app's command and the turtle's loop)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(state_dir / f".{name}.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _rj(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def _wj(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(obj, indent=1) + "\n")
    os.replace(tmp, p)


# ------------------------------------------------------------------ folders
def folders(state_dir: Path) -> list[dict]:
    d = _rj(state_dir / "folders.json", {})
    return [f for f in d.get("folders", []) if isinstance(f, dict) and isinstance(f.get("path"), str)]


def check_grantable(raw: str, org_root: Path | None = None) -> Path:
    """The folder as it will be granted (symlinks resolved), or ValueError with a plain sentence."""
    p = Path(os.path.expanduser(raw or ""))
    if not raw or not p.is_absolute():
        raise ValueError("give the folder's full path (for example ~/Documents/Taxes)")
    try:
        r = p.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError(f"there is no folder at {raw}")
    if not r.is_dir():
        raise ValueError(f"{raw} is a file, not a folder; choose the folder that holds it")
    home = HOME.resolve()
    fold = (lambda x: str(x).casefold()) if sys.platform == "darwin" else str     # APFS: names match in any case
    if os.name == "nt":                                                              # NTFS too
        fold = (lambda x: os.path.normcase(str(x)))      # noqa: E731
    if r == home:
        raise ValueError("your whole home folder is too much; choose the folder Turtle should work in")
    if any(fold(a) == fold(r) for a in home.parents):     # by path parts: "/" never matched on Windows (r4 m8)
        raise ValueError(f"{r} holds your whole home folder; choose the folder Turtle should work in")
    if os.name == "nt":            # the Windows never-grant rules (drives, Windows/program folders, AppData, Start
        import winturn             # menu, Turtle's own folder), the same the turn's grants apply
        why = winturn.ungrantable(r, home, Path(__file__).resolve().parents[2])
        if why:
            raise ValueError(f"{r} is {why}; Turtle cannot be given it")
    try:
        rel = Path(fold(r)).relative_to(fold(home))
    except ValueError:
        rel = None
    if rel is not None and rel.parts and rel.parts[0].startswith("."):
        raise ValueError(f"{r} holds settings and keys of your apps; Turtle cannot be given it")
    for n in NEVER_GRANT:
        exact_only = n in ("/", "/Volumes")          # folders on another disk (/Volumes/<disk>/...) may be granted
        if r == Path(n) or (not exact_only and str(r).startswith(n + "/")):
            raise ValueError(f"{r} is a system folder; Turtle cannot be given it")
    lib = fold(home / "Library")
    if fold(r) == lib or (fold(r).startswith(lib + "/")
                          and not fold(r).startswith(fold(home / "Library/Mobile Documents") + "/")):
        raise ValueError(f"{r} is inside Library (app data); choose a folder of your own files")
    return r


def add_folder(state_dir: Path, raw: str, now: str) -> dict:
    r = check_grantable(raw)
    with locked(state_dir, "folders"):
        return _add_folder(state_dir, r, now)


def _add_folder(state_dir: Path, r: Path, now: str) -> dict:
    fs = folders(state_dir)
    if any(f["path"] == str(r) for f in fs):
        return next(f for f in fs if f["path"] == str(r))
    e = {"path": str(r), "label": r.name or str(r), "added_at": now, "access": "unknown"}
    fs.append(e)
    _wj(state_dir / "folders.json", {"v": 1, "folders": fs})
    return e


def remove_folder(state_dir: Path, raw: str) -> dict:
    with locked(state_dir, "folders"):
        return _remove_folder(state_dir, raw)


def _remove_folder(state_dir: Path, raw: str) -> dict:
    fs = folders(state_dir)
    want = {raw, os.path.expanduser(raw)}
    try:
        want.add(str(Path(os.path.expanduser(raw)).resolve()))
    except (OSError, RuntimeError):
        pass
    hit = [f for f in fs if f["path"] in want]
    if not hit:
        raise ValueError(f"{raw} is not one of the folders Turtle may use (organism turtle folders)")
    _wj(state_dir / "folders.json", {"v": 1, "folders": [f for f in fs if f not in hit]})
    return hit[0]


def probe(path: str) -> str:
    """'ok' when this process can list the folder, 'denied' when macOS refuses (privacy permission), 'missing'."""
    try:
        os.listdir(path)
        return "ok"
    except PermissionError:
        return "denied"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "denied"


def set_access(state_dir: Path, path: str, access: str, by: str | None = None, at: str | None = None) -> None:
    """Record whether a folder could be opened. by = 'turtle' (the background process that runs tasks; this is the
    answer that counts, macOS privacy permission is per process) or 'here' (no background process was running)."""
    with locked(state_dir, "folders"):
        fs = folders(state_dir)
        for f in fs:
            if f["path"] == path:
                f["access"] = access
                if by:
                    f["checked_by"], f["checked_at"] = by, at
        _wj(state_dir / "folders.json", {"v": 1, "folders": fs})


def request_check(state_dir: Path, at: str) -> None:
    """Ask the background process to open every granted folder (it serves this within ~15 s, see Loop._beat)."""
    (state_dir / "check_folders").write_text(at + "\n")


def check_requested(state_dir: Path) -> str | None:
    try:
        return (state_dir / "check_folders").read_text().strip() or "?"
    except OSError:
        return None


def check_done(state_dir: Path, asked: str | None) -> None:
    """Clear the request, unless a newer one arrived while checking."""
    with contextlib.suppress(OSError):
        if check_requested(state_dir) == asked:
            (state_dir / "check_folders").unlink()


TEMP_DIRS = ["/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp"]      # (tests replace this list)


def allowed_roots(state_dir: Path, org_root: Path) -> list[Path]:
    """Where the turtle may write: its organism folder, the granted folders, temp folders."""
    out = [org_root.resolve()]
    out += [Path(f["path"]) for f in folders(state_dir)]
    for t in {os.environ.get("TMPDIR", ""), *TEMP_DIRS}:
        if t and os.path.isdir(t):
            out.append(Path(t).resolve())
    return out


def allowed_forms(state_dir: Path, org_root: Path) -> list[str]:
    """allowed_roots as the paths a program may type: resolved and as given (macOS: /tmp is /private/tmp, TMPDIR is
    /var/folders/... = /private/var/folders/...), without duplicates."""
    out: list[str] = []
    raw = [str(org_root.absolute()), *[f["path"] for f in folders(state_dir)], os.environ.get("TMPDIR", ""), *TEMP_DIRS]
    for p in [str(x) for x in allowed_roots(state_dir, org_root)] + [x.rstrip("/") for x in raw if x]:
        if p and p not in out and os.path.isdir(p):
            out.append(p)
    return out


def which_folder(path: str, state_dir: Path, org_root: Path) -> str | None:
    """The private/home folder a refused path belongs to (for 'Allow <folder>'), or None when it is already allowed."""
    try:
        p = Path(path).resolve()
    except (OSError, RuntimeError):
        p = Path(path)
    for r in allowed_roots(state_dir, org_root):
        if p == r or str(p).startswith(str(r) + "/"):
            return None
    home = HOME.resolve()
    try:
        rel = p.relative_to(home)
    except ValueError:
        if str(p).startswith("/Volumes/") and len(p.parts) > 3:
            return str(Path(*p.parts[:4]))          # /Volumes/<disk>/<folder>
        return None                                 # system paths are never offered
    parts = rel.parts
    if not parts:
        return None
    if len(parts) >= 2 and parts[0] in ("Desktop", "Documents", "Downloads") and (home / parts[0] / parts[1]).is_dir():
        cand = str(home / parts[0] / parts[1])
    elif (home / parts[0]).is_dir():
        cand = str(home / parts[0])
    else:
        return None                                 # (a file in the home folder: nothing)
    try:                                            # never offer "Allow Library" etc.: it could not be granted
        check_grantable(cand, org_root)
    except (ValueError, OSError):
        return None
    return cand


# ------------------------------------------------------------------ macOS sandbox profile
def tool_dirs() -> list[Path]:
    """Folders the agent tools write their own data to: writable inside the sandbox."""
    home = HOME.resolve()
    out = [home / t for t in TOOL_WRITABLE]
    for var, sub in XDG_TOOL:
        v = os.environ.get(var, "")
        if v and os.path.isabs(v):
            out.append(Path(v).resolve() / sub)      # the sandbox checks real paths (/tmp is /private/tmp)
    return out


def agent_config_dirs() -> list[Path]:
    """The agent tools' config folders (where OpenCode reads its config, plugins, agents, commands, skills)."""
    out = [HOME.resolve() / ".config" / "opencode"]
    v = os.environ.get("XDG_CONFIG_HOME", "")
    if v and os.path.isabs(v):
        out.append(Path(os.path.realpath(v)) / "opencode")
    return list(dict.fromkeys(out))


def agent_config_forms() -> list[str]:
    """Every spelling of those folders a path check may see: as written (also via HOME / XDG_CONFIG_HOME unresolved)
    and resolved (/tmp is /private/tmp on macOS; links)."""
    forms = []
    v = os.environ.get("XDG_CONFIG_HOME", "")
    raw = [str(HOME / ".config" / "opencode")] + ([os.path.join(v.rstrip("/"), "opencode")] if v and
                                                   os.path.isabs(v) else [])
    for p in raw + [str(p) for p in agent_config_dirs()]:
        for f in (os.path.normpath(p), os.path.realpath(p)):
            if f not in forms:
                forms.append(f)
    return forms


def make_tool_dirs() -> None:
    """Create the tool folders before a sandboxed turn: the sandbox lets a tool write INSIDE them, not create their
    parents (a home without ~/.config or ~/.local/share made OpenCode stop at start with EPERM; bench v2 2026-12-21)."""
    for d in tool_dirs():
        if any(str(d).endswith(x) for x in (".bun/install/cache", "Library/Caches", "Library/Logs")):
            continue                     # writable if a tool makes them; never created in the person's home by us
        try:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            pass
    # 0.2 M4 (review recheck7): the one file a task in safe mode may write in OpenCode's config folder is its
    # .gitignore; a link left there would make the next turn's OpenCode write through it. Removed before every turn.
    for d in agent_config_dirs():
        g = d / ".gitignore"
        if g.is_symlink():
            try:
                g.unlink()
            except OSError:
                pass


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mesh_dirs(state_dir: Path, org_root: Path) -> list[str]:
    """The mesh folder a task may not touch: <private state>/mesh (core/mesh/mesh.py home) and the pre-test.6
    <turtle folder>/.organism/mesh, each as resolved and as typed (the sandbox checks real paths)."""
    out: list[str] = []
    for p in (state_dir.parent / "mesh", org_root / ".organism" / "mesh"):
        for f in (str(p.absolute()), str(p.resolve())):
            if f not in out:
                out.append(f)
    return out


# the Keychain's daemons (file keychains: SecurityServer; data-protection keychain: securityd.xpc). Denied to a turn
# (0.1.8-test.6): no program a task runs, however it was copied or built, can read or prompt for a Keychain item.
KEYCHAIN_SERVICES = ("com.apple.SecurityServer", "com.apple.securityd.xpc")


def _rx(p: str) -> str:
    """A path as a literal inside an SBPL regex."""
    return "".join("\\" + c if c in ".^$*+?()[]{}|\\" else c for c in p)


# private-state folders a task may neither read nor write, next to the mesh folder (0.2 M0 G0.1): received items wait
# in quarantine (M2) until the person promotes them; denied before M2 exists so a task cannot pre-plant or read them
SEALED = ("quarantine.noindex", "immune.noindex", "dna.noindex")   # immune: 0.2 M4 checks; dna: 0.2 M5 snapshots


def received_dirs(state_dir: Path) -> list[str]:
    """<private state>/<organism id>/received (core/turtle/quarantine.py use_in_task): readable by tainted turns only."""
    p = state_dir.parent / "received"
    return list(dict.fromkeys([str(p.absolute()), str(p.resolve())]))


def sealed_dirs(state_dir: Path) -> list[str]:
    out: list[str] = []
    for n in SEALED:
        p = state_dir.parent / n
        for f in (str(p.absolute()), str(p.resolve())):
            if f not in out:
                out.append(f)
    return out


def sandbox_profile(state_dir: Path, org_root: Path, kit: Path, keychain: bool = False, tainted: bool = False,
                    net_extra=()) -> str:
    """Seatbelt profile (SBPL) for a turn. Everything is allowed except: writing outside the allowed folders and the
    tools' own data folders; reading private folders that were not granted; the turtle's keys (mesh folders, app access
    codes), the quarantine and the Keychain. keychain=True only for a session whose own sign-in lives in the Keychain
    (Claude Code). tainted=True (core/turtle/taint.py): loopback-only network, no charter/roster/settings writes."""
    home = HOME.resolve()
    granted = [Path(f["path"]) for f in folders(state_dir)]
    writable = allowed_roots(state_dir, org_root) + tool_dirs() + [Path("/dev")]
    writable.append(Path("/private/var/folders"))      # per-user temp (TMPDIR lives here on macOS)
    w = " ".join(f"(subpath {_q(str(p))})" for p in writable)
    priv = []
    for rel in PRIVATE:
        p = home / rel
        keep = [g for g in granted if g == p or str(g).startswith(str(p) + "/") or str(p).startswith(str(g) + "/")]
        if any(str(p).startswith(str(g) + "/") or g == p for g in keep):
            continue                    # the whole private folder was granted
        keep += [home / e for e in PRIVATE_EXCEPT if (e + "/").startswith(rel + "/") and e != rel]
        if keep:
            priv.append("(require-all (subpath %s) %s)" % (_q(str(p)), " ".join(
                f"(require-not (subpath {_q(str(g))}))" for g in keep)))
        else:
            priv.append(f"(subpath {_q(str(p))})")
    # the turtle's own private state (folders granted, capabilities, loops, this profile, spend ledger) lives under
    # ~/.local/state/organism/<id>/turtle: a turn must never write it, or it could grant itself folders
    own_state = state_dir.resolve().parent.parent
    data = Path(os.environ.get("SEEDLING_DATA_HOME") or Path(os.environ.get("XDG_DATA_HOME") or home / ".local" /
                                                                      "share") / "seedling")
    import taint as taintmod
    lines = ["(version 1)", "(allow default)"]
    if tainted:                    # first: the later deny rules (mesh socket) still win over its loopback allow
        # unix sockets only in the organism and the folders the person gave (not /tmp, ~/.cache or the per-user temp
        # folder, where tmux, screen and ssh-agent listen: review 020 M5)
        lines += taintmod.net_rules([org_root.resolve(), *[Path(f["path"]) for f in folders(state_dir)]])
        # 0.2 M4: ports other programs already listen on (a local proxy or tunnel would carry data out) are shut;
        # Turtle's own (engine, tap, browser broker, its proxy) stay (core/turtle/netproxy.block_rules)
        lines += list(net_extra)
    lines += [
             f"(deny file-write* (require-not (require-any {w} (subpath {_q(str(data / 'browser'))}))))",
             f"(deny file-write* (subpath {_q(str(own_state))}))",
             # the access codes of the apps Turtle serves (core/runtime): a task may read the private state, not these
             f"(deny file-read* (subpath {_q(str(state_dir.resolve() / 'runtime' / 'keys'))}))"]
    # the mesh folder (identity seed, link secrets, links, project keys, turtle-net's transport key): neither read nor
    # written by a task (0.1.8-test.6). Its private home next to the turtle state, and the turtle-folder place it had
    # before test.6 (until the app's first mesh command moves it; and so a task cannot plant one there to be read)
    for q in sealed_dirs(state_dir) + received_dirs(state_dir):     # received: re-allowed for reading in safe mode
        lines.append(f"(deny file-read* file-write* (subpath {_q(q)}))")
    for m in mesh_dirs(state_dir, org_root):
        lines.append(f"(deny file-read* file-write* (subpath {_q(m)}))")
        # turtle-net's control socket lives there: connecting to a unix socket is checked as network-outbound
        lines.append(f"(deny network-outbound (subpath {_q(m)}))")
    # every organism's mesh folder and app access codes on this Mac (other turtles; a loop with another XDG_STATE_HOME)
    bases = []
    for b in (own_state, Path(os.environ.get("ORGANISM_MACHINE_DIR") or home / ".local" / "state" / "organism")):
        for f in (str(b), str(b.resolve())):
            if f not in bases:
                bases.append(f)
    for b in bases:
        if '"' in b:
            continue               # (cannot be written inside an SBPL string; the subpath rules above still hold)
        rx = _rx(b) + "/[^/]+/(mesh|mesh\\.old-[^/]*|turtle/runtime/keys|quarantine\\.noindex|immune\\.noindex|dna\\.noindex|received)(/|$)"
        lines.append(f'(deny file-read* file-write* (regex #"^{rx}"))')
        lines.append(f'(deny network-outbound (regex #"^{rx}"))')
    o = str(org_root.resolve() / ".organism")
    if '"' not in o:               # a pre-test.6 folder that could not be removed after the move (mesh._move_old)
        lines.append(f'(deny file-read* file-write* (regex #"^{_rx(o)}/mesh\\.moved-"))')
    # a terminal multiplexer's server runs OUTSIDE this sandbox: a task that drives it (tmux send-keys, screen -X
    # stuff) runs commands unsandboxed. Their sockets are shut to every turn (review 020 M5; pre-existing gap)
    lines.append('(deny network-outbound (regex #"^/private/tmp/tmux-[0-9]+/"))')
    lines.append('(deny network-outbound (regex #"^/private/tmp/(uscreens|screens)/"))')
    if '"' not in str(home):
        lines.append(f'(deny network-outbound (regex #"^{_rx(str(home))}/\\.screen/"))')
    # 0.2 M0 G0.2 (measured on macOS 15.8.3, 2026-12-24): a task may not signal anything outside itself (the app, the
    # loop, turtle-net, another task, its parent) and may still stop its own children in any process group (agent
    # shells start detached children; bash job control). Not covered: a grandchild in a new session, from above.
    lines.append("(deny signal (target others))")
    lines.append("(allow signal (target children))")
    # 0.2.1 (owner 2026-12-25: tasks could not stop the servers they started). Measured on the Mac (mac-app 51873325372,
    # tests/runtime/test_build_run_021.py): with the two rules above a server started by a script in its own session
    # (Python Popen start_new_session, dev tools, process managers) was reachable but could not be stopped (EPERM), and
    # `pkill -f python` stopped none of the task's servers. Every process of THIS turn's sandbox may be signalled;
    # outside it (the app, the loop, turtle-net, the engine, the live tap, the network proxy, the browser broker,
    # another task in a sandbox of its own, a program started in Terminal) stays refused (measured in the same run).
    # Stated limit: the turn's own runner and agent (organism water, run_session.py, OpenCode/Claude) run inside this
    # sandbox too, so a task can stop them; that ends its own turn early and skips the runner's session-end checks
    # (context guard, plan-gate end check); its time limit, cost meter, leftover sweep and safe-mode marks run outside.
    lines.append("(allow signal (target same-sandbox))")
    if not keychain:
        lines.append("(deny mach-lookup " + " ".join(f'(global-name "{n}")' for n in KEYCHAIN_SERVICES) + ")")
    # the machine dir (slot lock, the pinned organism ids that name the private state) is fixed from HOME and can
    # differ from the state base when XDG_STATE_HOME is set: denied too (review M10 recheck B1)
    mdir = Path(os.environ.get("ORGANISM_MACHINE_DIR") or home / ".local" / "state" / "organism").resolve()
    if mdir != own_state and own_state not in mdir.parents:
        lines.append(f"(deny file-write* (subpath {_q(str(mdir))}))")
    # 0.2 B: the own-browser broker's socket (the native host Chrome starts connects there): no task reaches it
    # Turtle x One: One for Mac's launcher file holds the per-launch check One proves itself with (R6): no task reads
    # it, so no task can pose as One after a crash and receive Turtle's key
    # The whole One data folder is denied: its database files, secrets and Postgres socket (trusted for this user) are
    # One's, never a task's; One moves the socket to the private temp folder when the path is long (one-local.mjs)
    import hashlib as _hl
    one_home = home / "Library" / "Application Support" / "One"
    one_dirs = {str(one_home)}
    tmp = os.environ.get("TMPDIR")
    if tmp:
        one_dirs.add(str(Path(tmp) / f"one-{os.getuid()}-{_hl.sha256(str(one_home).encode()).hexdigest()[:10]}"))
    for f in one_dirs:
        lines.append(f"(deny file-read* file-write* (subpath {_q(f)}))")
        lines.append(f"(deny network-outbound (subpath {_q(f)}))")
    # Turtle x One: the One broker's control socket (Turtle's window hands it One's key there): no task reaches it
    for f in {str(mdir / "browser_own"), str((mdir / "browser_own").absolute()), str(mdir / "one"),
              str((mdir / "one").absolute())}:
        lines.append(f"(deny file-read* file-write* (subpath {_q(f)}))")
        lines.append(f"(deny network-outbound (subpath {_q(f)}))")
    # a program started through launchd, Launch Services or AppleScript runs outside this sandbox and without the
    # task's markers, so it could act as the owner (M10 recheck 2): the usual tools for that are not run from a task
    # /usr/bin/security reads Keychain items whose access list trusts it (0.1.8-test.6): never from a task
    lines.append('(deny process-exec (require-any (literal "/bin/launchctl") (literal "/usr/bin/open") '
                 '(literal "/usr/bin/osascript") (literal "/usr/bin/at") (literal "/usr/bin/crontab") '
                 '(literal "/usr/bin/security")))')
    # review 020 RC B-B2: a COPY of those tools (or Python ctypes) reaches the same system services, so the services
    # are shut, whatever program asks: Launch Services opening an app, file or URL (lsopen: `open`, LSOpenCFURLRef),
    # Apple events to other apps (osascript driving Terminal), and new launchd jobs (launchctl submit/load). Every turn.
    lines.append("(deny lsopen)")
    lines.append("(deny appleevent-send)")
    lines.append("(deny job-creation)")
    if priv:
        lines.append(f"(deny file-read* file-write* (require-any {' '.join(priv)}))")
    # a denied folder must not be reachable under another name: a task that renames a WRITABLE ancestor (~/.local/state
    # is a tool folder) would read <new name>/organism/<id>/mesh. So no folder above a protected one may be renamed,
    # removed or replaced (writing inside it stays allowed: that checks the new file's own path). 0.1.8-test.6
    guarded = [own_state, state_dir.resolve() / "runtime" / "keys", *map(Path, mesh_dirs(state_dir, org_root)),
               *map(Path, sealed_dirs(state_dir))]
    anc: list[str] = []
    for g in guarded:
        for a in [g, *g.parents]:
            if str(a) != "/" and str(a) not in anc:
                anc.append(str(a))
    lines.append(f"(deny file-write* (require-any {' '.join(f'(literal {_q(a)})' for a in anc)}))")
    if tainted:
        lines += taintmod.profile_rules(org_root)
        # 0.2 M4 (review recheck5 S1b, recheck6): the agent tools' own config folders hold what they load at start
        # (OpenCode: config.json, opencode.json, plugins, agents, commands, tools, modes, skills, AGENTS.md): read-only
        # in safe mode as a whole, every spelling of the path, except the .gitignore OpenCode writes at start
        for d in agent_config_forms():
            if '"' not in d:
                rx = taintmod._ci(_rx(d.rstrip("/")))
                lines.append(f'(deny file-write* (require-all (regex #"^{rx}(/|$)") '
                             f'(require-not (regex #"^{rx}/\\.gitignore$"))))')
        # 0.2 M2: what the person gave a task from a received item (read-only copies next to the quarantine) is
        # readable only by a turn in safe mode, which is network-locked from its start; every other turn is denied
        # it above (with every organism's). Last, so it wins over that deny; reading only (own_state is write-denied).
        for f in received_dirs(state_dir):
            lines.append(f"(allow file-read* (subpath {_q(f)}))")
    return "\n".join(lines) + "\n"


def sandbox_prefix(state_dir: Path, org_root: Path, kit: Path, enabled: bool, keychain: bool = False,
                   tainted: bool = False, net_extra=()) -> list[str]:
    """['sandbox-exec', '-f', <profile>] on macOS when enabled and available, else []."""
    if not enabled or sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        return []
    p = state_dir / "sandbox.sb"
    state_dir.mkdir(parents=True, exist_ok=True)
    make_tool_dirs()
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(sandbox_profile(state_dir, org_root, kit, keychain=keychain, tainted=tainted, net_extra=net_extra))
    os.replace(tmp, p)
    return [shutil.which("sandbox-exec"), "-f", str(p)]


# ------------------------------------------------------------------ capabilities
def caps_on(state_dir: Path) -> dict:
    d = _rj(state_dir / "capabilities.json", {})
    on = dict(DEFAULT_ON)
    on.update({k: bool(v) for k, v in (d.get("on") or {}).items() if k in CAPS})
    return on


def set_cap(state_dir: Path, cap: str, on: bool) -> None:
    if cap not in ("web_search", "web_fetch", "browser", "pictures", "own_browser", "own_browser_cloud"):
        raise ValueError(f"'{cap}' cannot be turned on or off (organism turtle capabilities)")
    with locked(state_dir, "capabilities"):
        d = _rj(state_dir / "capabilities.json", {})
        d.setdefault("on", {})[cap] = bool(on)
        d["v"] = 1
        _wj(state_dir / "capabilities.json", d)


def capabilities(state_dir: Path, env: dict, browser_status: str | None = None,
                 image_status: str | None = None, sandbox_on: bool = True) -> list[dict]:
    """Rows for Settings > What Turtle can do: {id, name, on, can_switch, status, detail}.
    status: works | needs_setup | needs_key | not_on_this_mac | off."""
    on = caps_on(state_dir)
    mac = sys.platform == "darwin"
    # Windows: the person's browser needs network-locked turns, which need the installer's one administrator step
    # (the tasks account, lib/win/winlocked.py); fail closed on any doubt (winturn.locked_ready)
    win = sys.platform == "win32"
    own_ok = mac
    if win:
        try:
            import winturn
            own_ok = winturn.locked_ready()
        except Exception:      # noqa: BLE001
            own_ok = False
    own_off = "not_on_this_mac" if not win else "needs_setup"
    win_note = (" On Windows this needs the installer's one-time administrator step (tasks without internet); run "
                "the installer again to do it." if win and not own_ok else "")
    rows = [
        {"id": "files", "name": "Read and change files", "on": True, "can_switch": False, "status": "works",
         "detail": "In its own folder and the folders you add under Folders Turtle can use."},
        {"id": "commands", "name": "Run commands", "on": True, "can_switch": False, "status": "works",
         "detail": ("Kept to the same folders by the macOS sandbox." if mac and sandbox_on and shutil.which("sandbox-exec")
                    else "The sandbox is off: commands can reach any folder you can." if mac else
                    "No sandbox on this system: commands can reach any folder you can.")},
        {"id": "web_search", "name": "Search the web", "on": on["web_search"], "can_switch": True,
         "status": "works",
         "detail": "No account or key needed. Searches go to Exa's search service; the page text comes back to "
                   "your Mac." + (" Using your EXA_API_KEY." if env.get("EXA_API_KEY") else "") +
                   " This switch is for models on your Mac; Claude, Codex and Gemini use their own search."},
        {"id": "web_fetch", "name": "Read web pages", "on": on["web_fetch"], "can_switch": True, "status": "works",
         "detail": "Opens a page address and reads its text (models on your Mac; other AI programs use their own)."},
        {"id": "browser", "name": "Use a browser", "on": on["browser"], "can_switch": True,
         "status": browser_status or "needs_setup",
         "detail": "Its own headless Chromium (clicks, forms, screenshots); downloaded on first use (about 200 MB). "
                   "Separate from your own browser: no logins or cookies of yours. On a Mac it runs inside Turtle's "
                   "sandbox (instead of Chromium's own)."},
        {"id": "pictures", "name": "Make pictures", "on": on["pictures"], "can_switch": True,
         "status": image_status or "needs_setup", "detail": "With the picture model in Settings > Pictures."},
        {"id": "own_browser", "name": "Use your own browser", "on": bool(on.get("own_browser")) and own_ok,
         "can_switch": own_ok, "status": ("works" if on.get("own_browser") else "off") if own_ok else own_off,
         "detail": "Turtle uses your Chrome, with your logins, through the Turtle extension. It works only in its "
                   "own \"Turtle\" tab group, asks before each new site, and asks again before paying, sending, "
                   "posting, deleting, changing account settings or filling passwords. Chrome shows a bar while "
                   "Turtle drives; Stop ends it. Turtle never reads your saved passwords, cookies or history."
                   + win_note},
        {"id": "own_browser_cloud", "name": "Also with cloud models", "on": bool(on.get("own_browser_cloud")) and own_ok
         and bool(on.get("own_browser")), "can_switch": own_ok and bool(on.get("own_browser")),
         "status": ("works" if on.get("own_browser_cloud") and on.get("own_browser") else "off") if own_ok
         else own_off,
         "detail": "Off: only the model on your Mac uses your browser. On: Claude can use it too (Codex and Gemini "
                   "not yet). The pages it reads go to Anthropic with the rest of the task; while it uses your "
                   "browser the task can reach only Anthropic, and Claude's own web search is off. Turtle cannot see "
                   "inside that connection: a page could trick the task into sending what it read to someone else's "
                   "Anthropic account. Leave this off for banking, email and other sites where that would matter."},
        {"id": "notifications", "name": "Read your notifications", "on": False, "can_switch": False,
         "status": "not_on_this_mac",
         "detail": "macOS does not let apps read other apps' notifications. Turtle can read what you give it "
                   "access to instead: files in your folders, web pages, and its own results."},
    ]
    for r in rows:
        if r["can_switch"] and not r["on"]:
            r["status"] = "off"
    return rows
