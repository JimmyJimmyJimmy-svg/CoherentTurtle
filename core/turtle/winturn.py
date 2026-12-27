"""winturn.py — a task turn on Windows runs confined (lib/win/winjail.py TokenJail), the counterpart of the macOS turn
sandbox (core/turtle/access.sandbox_profile). Plan: oss-release WINDOWS_PORT_PLAN.md section 10, W4c-3.

Same rule as the Mac: everything is allowed except writing outside the turn's folders and reading the person's
private places and Turtle's keys. How (measured on GitHub's Windows runners, runs 52007730959..52021057946):
  writes   the turn's integrity is Low; it writes only where Turtle put a low label: the organism's folder and the
           folders the person added (grants(); the agent's home, data and TEMP live inside the organism)
  reads    the turn's token is restricted to the person's groups + Administrators + the turn SID + TURNS_SID; every
           private list of Turtle's and every PRIVATE place below denies TURNS_SID (a folder the person added inside
           one gets its organism's allow first); except the libraries and app containers they also carry a Medium
           no-read-up label, which reaches protected-list items. Credential Manager refuses the turn (no user SID in its token). Another organism's
           folder: its turns' allow, then a full deny for every turn. AppData/Local as a whole is denied to turns
           except Programs (installs, Turtle's own) and Temp (read only); LocalLow is denied; Temp/Low and the
           registry's AppDataLow are closed to their writes (app_data_rules).
  other    the person's processes (medium) cannot be opened; own window station and desktop; a job that ends with the
           runner (kill on close), no breakaway out of it.
The agent's shell is busybox-w32 (Git for Windows' bash cannot run confined; it stays for the toolkit's own scripts,
which run outside); Git for Windows' native git.exe is on its PATH.

NOT isolated: the network (that needs admin). So a turn that must be network-locked (safe mode after reading received
items, the person's own browser) is REFUSED on Windows with a plain sentence (owner, 2026-12-26: accepted for the
beta; the next build adds one admin prompt for a firewall rule). Also open (owner accepted, said in Safety + README):
environment variables (incl. keys set with setx) and the recent-documents list are readable by tasks.

Limits (said in Safety + README): items with a protected list of their own, or an explicit entry for one of the
person's groups, inside AppData/Local (outside the labelled places), the libraries, an organism folder or a given
folder can be read by path by tasks (only a label reaches them, and a label cannot be put there without breaking Store
apps, Low programs or the turn itself). Folders redirected to a network share (enterprise folder redirection of
Documents, Desktop or AppData/Roaming) are not closed: the file server checks the person's network logon and never sees
a task's restrictions, so a task can read and write there as the person (review r4 MJ3, not fixed).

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
_NO_REPLAY = False             # set by the machine report's self-check while it runs (its own journal is not replayed)

NET_LOCKED_REFUSAL = ("Not started: this task must run offline (safe mode or your own browser). On Windows that needs "
                      "the one-time administrator step that lets Turtle run tasks without internet, and it is not done "
                      "on this PC. Clear safe mode in Safety, or run it on a Mac.")
_LOCKED_READY: tuple[float, bool] = (0.0, False)


def locked_ready(fresh: bool = False) -> bool:
    """Tasks without internet can run here: the tasks account and its firewall rule are in place (lib/win/winlocked
    .py status(), read at most once a minute; fresh: read now, as right before a locked turn starts). Fail closed:
    any doubt is 'no'."""
    global _LOCKED_READY
    import time
    if not fresh and time.time() - _LOCKED_READY[0] < 60:
        return _LOCKED_READY[1]
    try:
        import winlocked
        ok = bool(winlocked.status().get("ready"))
    except Exception:      # noqa: BLE001
        ok = False
    _LOCKED_READY = (time.time(), ok)
    return ok


# The Windows form of access.PRIVATE (the person's places a turn never reads unless granted): known folders, tool
# secrets and histories in the profile, the app data folders (Library/Application Support, browsers, mail, sign-in
# caches, ...). Known folders moved elsewhere (OneDrive backup, another drive) are found through Windows too.
PRIVATE = ["Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Favorites", "Contacts", "Links",
           "Saved Games", "Searches", "OneDrive", ".ssh", ".gnupg", ".aws", ".config", ".docker", ".kube", ".azure",
           ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".bash_history", ".python_history", ".psql_history",
           ".mysql_history", "AppData/Roaming", "AppData/Local/Google", "AppData/Local/Microsoft/Edge",
           "AppData/Local/BraveSoftware", "AppData/Local/Mozilla", "AppData/Local/Microsoft/Credentials",
           "AppData/Local/Microsoft/Vault", "AppData/Local/Microsoft/Outlook", "AppData/Local/Packages",
           "AppData/Local/Microsoft/TokenBroker", "AppData/Local/Microsoft/IdentityCache",
           "AppData/Local/Microsoft/OneAuth", "AppData/Local/.IdentityService", "AppData/Local/Microsoft/Windows/INetCookies",
           "AppData/Local/Microsoft/Windows/WebCache", "AppData/Local/Microsoft/Teams"]
PRIVATE_GLOBS = ["OneDrive - *"]
# Besides the deny entry, PRIVATE places get a Medium no-read-up label, which also reaches items whose own list is
# protected (a deny entry does not: review W4c-3 B2, r3). Never on the person's libraries or app containers: Store
# apps run Low and must keep reading Pictures, Music, ... (review r2 N3); there the deny alone holds (said in Safety).
NO_LABEL = {"Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Favorites", "Contacts", "Links",
            "Saved Games", "Searches", "OneDrive", "AppData/Local/Packages"}
KNOWN = {"Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
         "Downloads": "374DE290-123F-4565-9164-39C4925E467B", "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
         "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB", "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC"}
RECORD = "win-turn-grants.json"      # in the turtle's state folder: what Turtle opened, so it can close it again

# AppData outside the PRIVATE list (review r4 MJ1, MJ2). AppData\Local as a whole is closed to every turn: a deny of
# TURNS_SID on what is inside (inherit-only: Local itself stays listable, so a path through it still resolves; Bun's
# realpath reads the attributes of every folder on the way). An explicit allow sorts before an inherited deny, so the
# places a turn needs get an explicit read + run allow for TURNS_SID:
#   Programs   per-user installs: Turtle's own (the installer puts the app, kit and tools in Programs\Coherent
#              Turtle) and others (python.org Python, VS Code): program files, like /Applications that a Mac turn may
#              read and run; a turn's PATH names only the kit's tools and System32
#   Temp       the agent's own TEMP is inside the organism, but an organism (or a folder the person gives) may sit
#              in Temp and every folder on its path must resolve; the Mac turn may even write its per-user temp. Temp
#              stays readable as before; writing there is closed (Medium, and the inherited deny)
#   the kit    only if it is in Local but not inside Programs or Temp (a non-standard install)
# Not opened: Microsoft\WindowsApps (app execution aliases; not on a turn's PATH, nothing a turn needs).
# Write-closed for turns (they carry a Low label, so a Low turn could change other programs' data there and use them
# as a channel between organisms): LocalLow (closed to read too: it is app data like Local), Temp\Low, and the
# registry key HKCU\Software\AppDataLow (write only; reading HKCU is an accepted limit).
READ_RUN = "0x1200a9"          # FILE_GENERIC_READ | FILE_GENERIC_EXECUTE
WRITE_BITS = "0xd0156"         # write data, append, write EA, delete child, write attributes, DELETE, WRITE_DAC, OWNER
REG_LOW = r"CURRENT_USER\Software\AppDataLow"
REG_WRITE = "0xd0026"          # KEY_SET_VALUE, KEY_CREATE_SUB_KEY, KEY_CREATE_LINK, DELETE, WRITE_DAC, WRITE_OWNER


def app_data_rules(home: Path, kit: Path) -> list[tuple[Path, str, str, str]]:
    """What Turtle writes for TURNS_SID in AppData outside the PRIVATE list, in the order it is written (the allows
    before the deny they must come before): [(folder, "A"|"D", SDDL flags, rights)]."""
    local = Path(home) / "AppData" / "Local"
    opened = [local / "Programs", local / "Temp"]
    if _inside(kit, local) and not any(_inside(kit, o) for o in opened):
        opened.append(Path(kit))
    return ([(o, "A", "OICI", READ_RUN) for o in opened]
            + [(local, "D", "OICIIO", "FA"), (local / "Temp" / "Low", "D", "OICI", WRITE_BITS),
               (Path(home) / "AppData" / "LocalLow", "D", "OICI", "FA")])


def closed_places(home: Path, kit: Path) -> list[Path]:
    """The folders of app_data_rules that exist (uninstall and the machine report's self-check undo them)."""
    out: list = []
    for p, _k, _f, _r in app_data_rules(home, kit):
        if os.path.isdir(p) and not _is_link(p) and _norm(p) not in {_norm(x) for x in out}:
            out.append(p)
    return out


def _is_link(p) -> bool:
    return os.path.islink(p) or getattr(os.path, "isjunction", lambda _x: False)(str(p))


def profile_home(home: Path | None = None) -> Path:
    """The person's profile folder by its real path (review r4 m8: a profile moved behind a junction, C:\\Users ->
    D:\\Users, must still match the never-grant rules, which compare real paths)."""
    return Path(os.path.realpath(home or os.environ.get("USERPROFILE") or Path.home()))


def _known_folder(guid: str) -> Path | None:
    import ctypes
    import uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("b", ctypes.c_ubyte * 16)]
    g = GUID()
    ctypes.memmove(g.b, uuid.UUID(guid).bytes_le, 16)
    p = wintypes.LPWSTR()
    sh = ctypes.WinDLL("shell32")
    if sh.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) != 0:
        return None
    try:
        return Path(p.value)
    finally:
        ctypes.WinDLL("ole32").CoTaskMemFree(p)


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")


def _inside(p, top) -> bool:
    a, b = _norm(p), _norm(top)
    return a == b or a.startswith(b + os.sep)


def private_dirs(home: Path, real_profile: bool) -> list[tuple[Path, bool]]:
    """PRIVATE places that exist, with whether they take the no-read-up label (decided by the entry's name, before a
    link is followed to the folder it names: closing the link itself closes nothing)."""
    out = [(home / p, p not in NO_LABEL) for p in PRIVATE] + [(x, False) for g in PRIVATE_GLOBS for x in home.glob(g)]
    if real_profile:
        out += [(k, False) for k in (_known_folder(g) for g in KNOWN.values()) if k]
    res: list = []
    for p, lab in out:
        if _is_link(p):
            p = Path(os.path.realpath(p))
        if os.path.exists(p) and _norm(p) not in {_norm(x) for x, _l in res}:
            res.append((p, lab))
    return res


def _put_allow_first(wj, d: Path, ts: str, all_turns: str) -> None:
    """If an explicit deny for every turn comes before this organism's allow (the place was closed before the person
    gave it), remove that deny; grants() then puts the allow first and the deny for other turns after it (r3)."""
    import re
    sddl = wj._dacl_sddl(str(d))[0]
    aces = re.findall(r"\([^()]*\)", sddl)
    if "".join(aces) != sddl[sddl.find("("):] and "(" in sddl:       # never act on a list not fully understood (m9)
        raise OSError(f"access list of {d} has entries Turtle cannot edit safely")
    first_d = next((i for i, a in enumerate(aces) if a.startswith("(D;") and a.endswith(f";;;{all_turns})")
                    and "ID" not in a.split(";")[1]), None)
    first_a = next((i for i, a in enumerate(aces) if a.startswith("(A;") and a.endswith(f";;;{ts})")
                    and "ID" not in a.split(";")[1]), None)
    if first_d is not None and (first_a is None or first_d < first_a):
        wj.remove_aces(d, all_turns, "D")
        _GRANTED.discard(_norm(d))


def ungrantable(p: Path, home: Path, kit: Path) -> str | None:
    """Why a folder can never be opened to tasks on Windows (the form of access.NEVER_GRANT), or None."""
    sysroot = os.environ.get("SYSTEMROOT", r"C:\Windows")
    if _norm(p) == _norm(Path(p).anchor):
        return "a whole drive"
    if _inside(home, p):
        return "your user folder or a folder holding it"
    for top in (sysroot, os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                os.environ.get("PROGRAMDATA"), home / "AppData" / "Local" / "Programs",
                home / "AppData" / "Roaming" / "Microsoft" / "Windows"):          # programs, Start menu, Startup
        if top and _inside(p, top):
            return "a Windows or program folder"
    if _inside(home / "AppData", p):
        return "a folder holding your programs' data"
    temp = home / "AppData" / "Local" / "Temp"
    if _norm(p) == _norm(temp) or _inside(p, temp / "Low"):
        # Temp itself: the grant would be inherited by every folder made there later, installers' too; Temp\Low:
        # every Low program may write its parent (review r4 m2)
        return "your temporary folder or its Low folder"
    if _inside(p, home / "AppData") and not _inside(p, temp):
        return "inside your programs' data"            # LocalLow is writable by every turn (review r3)
    if _inside(kit, p) or _inside(p, kit):
        return "Turtle's own program folder"
    return None


def _load(rec: Path) -> dict:
    try:
        v = json.loads(rec.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def grants(wj, org_id: str, root: Path, kit: Path, folders: list[str], home: Path | None = None,
           state_dir: Path | None = None) -> tuple[str, str]:
    """Open what a turn of this organism may write, close the person's PRIVATE places, and close again what Turtle
    opened earlier and is no longer given. Writes are opened by an explicit allow for this organism's turn SID followed
    at once by a write-deny for every turn (TURNS_SID): another organism's turn is stopped there (review W4c-3 B1).
    PRIVATE places get a deny for every turn (a folder given inside one gets its organism's allow first) and, except
    libraries and app containers, a Medium no-read-up label; AppData outside them is closed by close_app_data.
    Returns (turn SID, TURNS_SID)."""
    ts, all_turns = wj.turn_sid(org_id), wj.turns_sid()
    real = home is None
    home = profile_home(home)
    why = ungrantable(Path(os.path.realpath(root)), home, kit) or _low_parent(wj, Path(os.path.realpath(root)))
    if why:
        raise PermissionError(f"Turtle's folder {root} is {why}; tasks cannot run there on Windows.")
    given = [Path(os.path.realpath(root))]
    for f in folders:
        if not os.path.isdir(f):
            continue
        rp = Path(os.path.realpath(f))
        why = ungrantable(rp, home, kit)
        if not why and _is_link(f):
            why = "a link to another folder"
        if not why:
            why = _low_parent(wj, rp)
        if not why and any(_inside(rp, g) or _inside(g, rp) for g in given):
            # a folder inside the organism (or inside another given one) could be swapped by a task for a link to
            # anywhere before the next turn opens it (review r2 N1); it is already open through the outer one
            why = "inside or around a folder already given"
        if why:
            print(f"winturn: {f} not opened to tasks ({why})", file=sys.stderr)
        else:
            given.append(rp)
    allp = private_dirs(home, real)
    privs = [(d, lab) for d, lab in allp if not any(_norm(d) == _norm(g) for g in given)]
    for d, _lab in allp:
        if (d, _lab) not in privs:
            _put_allow_first(wj, d, ts, all_turns)  # a PRIVATE place the person gave: its old deny must not come first
    rec_path = Path(state_dir) / RECORD if state_dir else None
    if rec_path and not _NO_REPLAY:
        _replay_selfcheck(wj, Path(state_dir), all_turns)
    import winundo
    rec = _load(rec_path) if rec_path else {}
    old = rec.get(ts, {})
    old = old if isinstance(old, dict) else {}
    now: dict = {}
    for g in given:
        key = _norm(g)
        flags = [x for x in old.get(key) or [] if isinstance(x, str)] if isinstance(old.get(key), list) else []
        if key not in _GRANTED and key not in old and "had_low" not in flags and _own_low(wj, g) \
                and not wj.explicit_aces(g, all_turns):
            flags.append("had_low")         # its own Low label before Turtle ever opened it: uninstall keeps it (m3)
        now[key] = flags
    revoke = [k for k in old if k not in now and os.path.isdir(k) and not _is_link(k)
              and _norm(os.path.realpath(k)) == k]
    priv_rec = rec.get("_private") if isinstance(rec.get("_private"), dict) else {}
    for d, secret in privs:
        k = _norm(d)
        if ("private", k) in _GRANTED or k in priv_rec:
            continue
        had = (secret and not wj.explicit_aces(d, all_turns)
               and winundo.label_kind(wj.label_of(d)) == "private")
        priv_rec[k] = ["had_label"] if had else []
    if rec_path:
        # the record first, as intent (review M5): a grant refused half-way, or this process killed, still leaves
        # every folder Turtle is about to change in the record, so uninstall undoes it (fail closed)
        rec[ts] = {**old, **now}
        rec["_private"] = priv_rec
        if revoke:
            rv = rec.get("_revoked") if isinstance(rec.get("_revoked"), dict) else {}
            rec["_revoked"] = {**rv, **{k: [] for k in revoke}}
        winundo.write_durable(rec_path, rec)
    for g in given:
        key = _norm(g)
        if key in _GRANTED:
            continue
        wj.add_ace(g, ts, wj.MODIFY)
        wj.add_ace(g, all_turns, "FA", deny=True, after=ts)     # every other organism's turn: nothing (r2 N2)
        if "LW" not in wj.label_of(g):
            wj.set_low_label(g)                      # also overrides a PRIVATE folder's label above it
        _GRANTED.add(key)
    for key in old:                                 # opened before, not given any more: closed again
        if key in now:
            continue
        if not os.path.isdir(key) or _is_link(key) or _norm(os.path.realpath(key)) != key:
            # never act through a link a task may have put there (r3); a folder that is away (a USB drive) or behind
            # a link keeps its record, so it is closed when it is back (review r4 m1: forgetting it left it open)
            now[key] = old[key]
            what = "is not there now" if not os.path.lexists(key) else "is a link now (Turtle never acts through one)"
            print(f"winturn: {key} was taken back from tasks but {what}; it stays recorded and is closed when it "
                  "can be", file=sys.stderr, flush=True)
            continue
        wj.remove_aces(key, ts)
        wj.remove_aces(key, all_turns, "D")
        wj.set_medium_label(key)            # inside a PRIVATE place it is closed again by what it inherits
        _GRANTED.discard(key)
    for d, secret in privs:
        key = ("private", _norm(d))
        if key in _GRANTED:
            continue
        try:
            wj.add_ace(d, all_turns, "FA", inherit=os.path.isdir(d), deny=True)
            if secret and "NR" not in wj.label_of(d):
                wj.set_private_label(d)
        except OSError as e:
            # Windows changes the folder itself first, then what is inside; an item it cannot change keeps its list
            if not wj.names_sid(d, all_turns) or (secret and "NR" not in wj.label_of(d)):
                raise PermissionError(f"{d} could not be closed to tasks ({e}); the task was not started.")
            print(f"winturn: closing {d} to tasks was not complete: {e}", file=sys.stderr, flush=True)
        _GRANTED.add(key)
    if rec_path:
        rec[ts] = now
        winundo.write_durable(rec_path, rec)
    close_app_data(wj, home, kit, all_turns)        # after the record: a refusal here never loses a grant made above
    return ts, all_turns


def _own_low(wj, p) -> bool:
    """The item's own (explicit, not inherited) label is a Low one."""
    import re
    return any(a.endswith(";;;LW)") and "ID" not in a.split(";")[1]
               for a in re.findall(r"\([^()]*\)", wj.label_of(p) or ""))


def _replay_selfcheck(wj, state_dir: Path, all_turns: str) -> None:
    """A machine-report self-check that was killed left its undo journal (lib/win/winundo.py JOURNAL): put the places
    it changed back before this turn closes them itself (review M3). Not while another organism's loop runs: its
    turns may rely on what is closed now (then it is left for the self-check or uninstall)."""
    import winundo
    base = Path(state_dir).parent.parent             # state_base()/<org id>/turtle
    if not winundo.journal_path(base).is_file():
        return
    if winundo.running(base, exclude_state=state_dir, tasks=False):
        return
    r = winundo.replay_selfcheck(base, all_turns)
    for k in [k for k in _GRANTED if isinstance(k, tuple)]:
        _GRANTED.discard(k)                         # what it opened again is closed again below
    for x in (r or {}).get("problems", []):
        print(f"winturn: putting back what an unfinished machine-report check changed: {x}", file=sys.stderr,
              flush=True)


def forget_app_data() -> None:
    """Make the next grants() in this process write the AppData rules again (after something removed them)."""
    for k in [k for k in _GRANTED if isinstance(k, tuple) and k[0] in ("appdata", "reg")]:
        _GRANTED.discard(k)


def _low_parent(wj, p: Path) -> str | None:
    """A folder whose parent carries a Low label can be swapped by a Low program (a turn) for a link between turns
    (review r4 m2); it is never opened."""
    parent = p.parent
    if parent == p:
        return None
    try:
        lab = wj.label_of(parent)
    except OSError as e:
        return f"in a folder whose label could not be read ({e})"
    return "in a folder every task (or any Low program) can write" if ";LW)" in lab else None


def close_app_data(wj, home: Path, kit: Path, all_turns: str) -> None:
    """Close AppData/Local (except what a turn needs), LocalLow and Temp/Low to turns, and the registry's
    AppDataLow to their writes (app_data_rules). Fails closed like the PRIVATE places: a deny that is not on the
    folder (or key) itself refuses the turn."""
    for p, kind, flags, rights in app_data_rules(home, kit):
        key = ("appdata", _norm(p), kind)
        if key in _GRANTED or not os.path.isdir(p) or _is_link(p):
            continue
        try:
            wj.add_ace(p, all_turns, rights, deny=kind == "D", flags=flags)
        except OSError as e:
            if not any(a.startswith(f"({kind};") for a in wj.explicit_aces(p, all_turns)):
                raise PermissionError(f"{p} could not be closed to tasks ({e}); the task was not started.")
            print(f"winturn: changing {p} for tasks was not complete: {e}", file=sys.stderr, flush=True)
        _GRANTED.add(key)
    key = ("reg", REG_LOW)
    if key in _GRANTED:
        return
    try:
        wj.add_ace(REG_LOW, all_turns, REG_WRITE, deny=True, flags="CI", objtype=wj.REGISTRY_KEY)
    except OSError as e:
        if getattr(e, "winerror", None) == 2 or (e.args and e.args[0] == 2):
            _GRANTED.add(key)                       # no AppDataLow key on this account: nothing to close
            return
        if not any(a.startswith("(D;") for a in wj.explicit_aces(REG_LOW, all_turns, wj.REGISTRY_KEY)):
            raise PermissionError(f"the registry's AppDataLow could not be closed to tasks ({e}); the task was not "
                                  "started.")
        print(f"winturn: closing the registry's AppDataLow to tasks was not complete: {e}", file=sys.stderr,
              flush=True)
    _GRANTED.add(key)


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
    ts, ks = grants(wj, org_id, root, kit, folders, home, state_dir)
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
    locked = not sp.get("internet", True)
    if locked and not locked_ready(fresh=True):       # not the cached answer: the firewall may have just gone off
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
    if locked:
        return start_locked(root, KIT, argv, env, list(sp.get("folders") or []), out_fd, os.getcwd())
    return start(root, Path(sp["state_dir"]), KIT, sp["org_id"], argv, env, list(sp.get("folders") or []),
                 bool(sp.get("internet", True)), out_fd=out_fd, cwd=os.getcwd())


def start_locked(root: Path, kit: Path, cmd: list[str], env: dict, folders: list[str], out_fd: int,
                 cwd: str | None = None) -> Turn:
    """A turn that must run without the internet: AS the tasks account (lib/win/winlocked.py), whose every outbound
    connection the firewall rule blocks (127.0.0.1 stays: the model, the provider proxy, the browser broker). The
    account cannot read the person's files at all; Turtle lets it into the organism and the given folders (modify)
    and the kit (read and run) only. In Turtle's kill-on-close job, like every turn."""
    import winlocked
    jail = winlocked.Locked()
    try:
        # the organism and the given folders for this turn only (taken back at close: a locked turn of one turtle
        # never keeps another's folder, or one the person took back); the kit: lasting read and run
        jail.grant_for_turn(root)
        for f in folders:
            jail.grant_for_turn(f)
        jail.grant(kit, "RX")
        for f in (root, *folders, kit):      # the folders above them: attributes only (programs walk the path)
            jail.see_path(f)
        tmp = agent_home(root) / "tmp"
        e = {k: v for k, v in env.items() if v is not None}
        e.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), ORGANISM_JAILED="1", ORGANISM_NET_LOCKED="1")
        e.pop("ORGANISM_JAIL_PORTS", None)
        p = jail.spawn(cmd, cwd=cwd or str(root), env=e, stdout=out_fd, stderr=out_fd, argdir=str(tmp))
        return Turn(jail, p, None)
    except BaseException:
        jail.close()
        raise
