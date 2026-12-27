"""turtle_setup.py — install, remove and report for the Windows test build of Coherent Turtle (W9-lite).

Shipped in the install folder as setup\\turtle_setup.py and started by the .cmd files next to it with the toolkit's
own pinned Python (kit\\.tools\\python\\python.exe -I -X utf8 -B). No admin, nothing outside the person's own account.

  install   <payload> [--to DIR] [--yes] [--no-start] [--no-shortcuts]
            Windows 11 24H2 or newer (build 26100+) only; an ARM PC is told plainly that this x64 build will not give
            good results there and may stop. Copies the payload (this folder) to %LOCALAPPDATA%\\Programs\\Coherent
            Turtle: the person's Desktop, Documents and Downloads are closed to Turtle's tasks on Windows, so the
            toolkit cannot run from there. Replaces an earlier copy (its programs are stopped first). Makes the Start
            menu folder "Coherent Turtle" and starts the app.
            A folder given with --to is replaced only when it holds INSTALLED.json (an installed copy). The installed
            copy gets INSTALLED.json (app, its own path): uninstall acts only on such a folder.
  uninstall <install dir> [--yes]
            Refuses unless <install dir> is the installed copy (INSTALLED.json naming that folder): the unzipped
            download has this script too. Stops the app, removes the start-at-sign-in entry (HKCU Run, value
            "Coherent Turtle"), stops the model engine, then ALWAYS runs `organism turtle uninstall` (whatever
            app.json says, whether or not the Turtle folder exists): the toolkit stops every Turtle loop and task on
            this PC itself and removes every access entry and label Turtle added. If that exits non-zero, nothing
            else is removed (exit 3): the toolkit must stay to try again; the person is told to restart the PC and
            run Uninstall again. Then: asks before deleting downloaded models; offers to delete the Turtle folder only
            when the app created it (as on the Mac), after the typed word DELETE (both to the Recycle Bin); removes
            Turtle's saved keys (Credential Manager items "Coherent Turtle*") EXCEPT the snapshot keys ("Coherent
            Turtle snapshot keys/<id>") of a Turtle folder that is kept: they go only with their folder (review M2:
            new keys would make every old snapshot unreadable); the Start menu folder and the app's own settings.
            The install folder itself is removed by the .cmd after this exits (a running program cannot delete its
            own folder).
            --yes (tests): answers yes to removing Turtle and NO to deleting the Turtle folder and the models.
            Exit: 0 done (the .cmd removes the folder), 2 cancelled, 1 not an installed copy / could not run,
            3 Turtle's access settings could not all be removed (the .cmd keeps the install folder).
  report    <install dir>
            `organism machine report` saved as "Coherent Turtle machine report.txt" on the Desktop, opened in Notepad.

The decisions are plain functions over an `ops` object (Windows calls in `WinOps`), so they are tested on any OS
(win/tools/test_package.py) and on the Windows runner for real (windows.yml, job app).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

APP = "Coherent Turtle"
EXE = "CoherentTurtle.exe"
MIN_BUILD = 26100                       # Windows 11 24H2 (owner D8: current Windows 11 only)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
RUN_VALUE = APP                         # the value the app writes for "Start at sign-in"
CRED_FILTER = APP + "*"                 # every Credential Manager item of Turtle's starts with "Coherent Turtle"
REPORT_NAME = "Coherent Turtle machine report.txt"
DELETE_WORD = "DELETE"
OFFLINE_WORDS = (
    "Some tasks must run with their internet off: a helper in safe mode after reading something another turtle sent, "
    "and work in your own browser. On Windows that needs one step with administrator rights: Turtle makes a hidden "
    "Windows account for those tasks only (\"Coherent Turtle tasks\", not on the sign-in screen) and a firewall rule "
    "that blocks its internet. Tasks under that account cannot reach the internet or your local network and cannot "
    "open the files in your user folder; Turtle lets them into your turtle's folder and the folders you add. They can still look up web addresses by name, because Windows does those "
    "lookups for them. Windows asks for administrator permission once. Without it, such tasks are refused.")
INSTALL_MARK = "INSTALLED.json"         # written by install into the folder it installs to (reviews m2, m5)
SNAPSHOT_KEYS = APP + " snapshot keys/"  # + the Turtle folder's id (win/TurtleCore/Snapshots.cs DnaRules.KeysService)
UNINSTALL_TIMEOUT = 1800                # stopping loops and undoing labels on big profile folders can take minutes


# ------------------------------------------------------------------ decisions (any OS)
def version_problem(build: int | None) -> str | None:
    if build is None or build >= MIN_BUILD:
        return None
    return (f"Coherent Turtle needs Windows 11 version 24H2 or newer. This PC runs Windows build {build}. "
            "Update Windows (Settings > Windows Update), then run this again.")


ARM_WORDS = ("This PC has an ARM processor (for example a Snapdragon laptop). This test build is made for x64 PCs "
             "(Intel or AMD). Windows can run it in emulation, but it is not supported there and will not give good "
             "results: the AI model runs slowly and may not fit in memory.")


def inside(p, top) -> bool:
    a = os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")
    b = os.path.normcase(os.path.abspath(str(top))).rstrip("\\/")
    return a == b or a.startswith(b + os.sep) or a.startswith(b + "/")


def app_record(ops) -> tuple[Path, dict]:
    p = Path(ops.local_appdata()) / APP / "app.json"
    try:
        return p, json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return p, {}


def data_home(ops) -> Path:
    """Where the toolkit keeps downloaded models and engines (core/model/model.py data_home)."""
    env = ops.env()
    d = env.get("SEEDLING_DATA_HOME") or str(Path(env.get("XDG_DATA_HOME") or Path(ops.home()) / ".local" / "share")
                                             / "seedling")
    return Path(d)


def folder_size(p: Path) -> int:
    n = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


def gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{max(1, round(n / 1e6))} MB"


def stop_programs_in(ops, folder: Path, say, only: str | None = None) -> list[str]:
    """End every program of this person's running from `folder` (the app first, so it does not start anything
    again), except this process; `only`: just the programs with that file name. Returns what could not be ended."""
    me = os.getpid()
    left = []
    procs = sorted(ops.processes(), key=lambda t: Path(t[1]).name.lower() != EXE.lower())
    for pid, exe in procs:
        if pid == me or not exe or not inside(exe, folder):
            continue
        if only and Path(exe).name.lower() != only.lower():
            continue
        if not ops.kill(pid):
            left.append(f"{Path(exe).name} (process {pid})")
    if left:
        say("Could not stop: " + ", ".join(left))
    return left


def organism_cmd(ops, install: Path, args: list[str], timeout: float = 300) -> tuple[int, str]:
    py = install / "kit" / ".tools" / "python" / "python.exe"
    org = install / "kit" / "bin" / "organism.py"
    return ops.run([str(py), "-B", str(org)] + args, timeout)


def install_mark(folder: Path) -> dict | None:
    """The record `install` writes into the folder it installs to; None when the folder is not an installed copy of
    Turtle (the unzipped download, a copy moved elsewhere, someone else's folder)."""
    try:
        m = json.loads((Path(folder) / INSTALL_MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or m.get("app") != APP or not m.get("path"):
        return None
    return m if same_place(m["path"], folder) else None


def same_place(a, b) -> bool:
    return inside(a, b) and inside(b, a)


def turtle_id(org: Path) -> str | None:
    """The Turtle folder's id (.organism/organism.json "id"): its snapshot keys are "Coherent Turtle snapshot keys/<id>"."""
    try:
        i = json.loads((org / ".organism" / "organism.json").read_text(encoding="utf-8")).get("id")
    except (OSError, ValueError, AttributeError):
        return None
    return i if isinstance(i, str) and i and not any(c in i for c in "/\\") else None


def uninstall(ops, install: Path, yes: bool = False) -> int:
    say, ask = ops.say, ops.ask
    install = Path(install)
    if install_mark(install) is None:
        # review m2: the unzipped download has this script too; it must never act on (or under) the installed copy
        dflt = Path(ops.user_programs()) / APP
        if install_mark(dflt) is not None and not same_place(dflt, install):
            say(f"This is the downloaded copy of {APP}, not the installed one (that is in {dflt}). To remove {APP}, use "
                f"Start menu > {APP} > Uninstall {APP}. You can simply delete this downloaded folder. Nothing was changed.")
        else:
            say(f"{APP} is not installed from this folder ({install}), so there is nothing to remove here. Nothing was "
                "changed.")
        return 1
    if not (install / "kit" / "bin" / "organism.py").is_file():
        say(f"{APP}'s own programs are missing from {install}, so the access settings Turtle put on your folders "
            f"cannot be removed from here. Install this test build again (Install {APP} from the zip), then run "
            f"Uninstall {APP} again. Nothing was changed.")
        return 1
    say(f"This removes {APP} from this PC: the app in {install}, its start at sign-in, the access settings it put on "
        "your folders, its saved keys and its Start menu entries.")
    rec_path, rec = app_record(ops)
    org = rec.get("organismPath")
    org = Path(org) if org else None
    if org is not None:
        say(f"Your Turtle folder {org} is kept unless you choose to delete it below. Its snapshot keys (in Credential "
            "Manager) are kept with it: without them its snapshots cannot be opened.")
    if not yes and not ask(f"Remove {APP}? Type y and press Enter to remove, or just press Enter to cancel: "):
        say("Nothing was removed.")
        return 2
    problems: list[str] = []

    say("Stopping Turtle...")
    stop_programs_in(ops, install, say, only=EXE)   # the app first, so it starts nothing again
    # no start at sign-in from here on: if the next step fails, a restart then leaves nothing of Turtle running
    for key in (RUN_KEY, APPROVED_KEY):
        try:
            ops.reg_delete_value(key, RUN_VALUE)
        except OSError as e:
            problems.append(f"The start-at-sign-in entry could not be removed ({e}).")
    code, out = organism_cmd(ops, install, ["model", "stop"], 120)
    if code != 0:
        say("The AI model engine may still be running: " + last_line(out))
    # B1/M1: always, whatever app.json says and whether or not the Turtle folder still exists. The toolkit stops every
    # Turtle loop and task on this PC itself, then removes every access entry and label Turtle added, for every
    # Turtle folder; non-zero = something it added is still there, so the toolkit (the only thing that can remove
    # it) must stay installed.
    code, out = organism_cmd(ops, install, ["turtle", "uninstall"], UNINSTALL_TIMEOUT)
    if code != 0:
        say(f"Turtle could not remove all the access settings it put on your folders (it said: {last_line(out)}).")
        say(f"{APP} is NOT removed: the app, its saved keys, your Turtle folder and the models are all still here, "
            "so it can try again. It will no longer start by itself when you sign in.")
        say(f"What to do: restart this PC, then run Uninstall {APP} again (Start menu > {APP} > Uninstall {APP}). "
            "If it stops here again, send us the text in this window.")
        return 3
    # the tasks account's entries on the person's folders (attributes above the Turtle folders, grants a crashed
    # turn left): taken off as the person before anything is deleted (the journal lives in the settings folder) and
    # before the account goes (its SID names them); if that fails, nothing is removed, as above (review r3 D4)
    if ops.offline_tasks_account():
        ok_f, left_f = ops.forget_offline_entries()
        if not ok_f:
            say(f"Turtle could not take its tasks account off some of your folders ({left_f}).")
            say(f"{APP} is NOT removed: the app, its saved keys, your Turtle folder and the models are all still here, "
                "so it can try again. It will no longer start by itself when you sign in.")
            say(f"What to do: restart this PC, then run Uninstall {APP} again (Start menu > {APP} > Uninstall {APP}). "
                "If it stops here again, send us the text in this window.")
            return 3
    say("Turtle's loops are stopped, and the access settings it put on your folders are removed.")

    data = data_home(ops)
    models, engines = data / "models", data / "engines"
    size = sum(folder_size(d) for d in (models, engines) if d.is_dir())
    if size:
        if not yes and ask(f"Also delete the downloaded AI models and the program that runs them ({gb(size)} in "
                           f"{data})? They can be downloaded again. y = delete, Enter = keep: "):
            for d in (models, engines):
                if d.is_dir() and not ops.recycle(d):
                    problems.append(f"{d} could not be deleted.")
        else:
            say(f"Downloaded models kept in {data}.")

    gone: set[str] = set()          # Turtle folders deleted here: only their snapshot keys go too (review M2)
    if org is not None and org.is_dir():
        if rec.get("createdByApp") and not yes:
            oid = turtle_id(org)
            if ask(f"Also delete your Turtle folder {org}? It holds your tasks, their results, settings and snapshots. "
                   "It goes to the Recycle Bin (files too big for it are deleted for good), and its snapshot keys are "
                   f"deleted with it. Type {DELETE_WORD} to delete it, or just press Enter to keep it: ",
                   word=DELETE_WORD):
                if ops.recycle(org):
                    if oid:
                        gone.add(oid)
                    else:
                        say("Its snapshot keys are kept: Turtle could not read which keys belong to it.")
                else:
                    problems.append(f"Your Turtle folder {org} could not be deleted; its snapshot keys are kept.")
            else:
                say(f"Your Turtle folder is kept: {org}")
        else:
            say(f"Your Turtle folder is kept: {org}")

    # the tasks account for tasks without internet (made by the installer's administrator step), if there is one
    if ops.offline_tasks_account():
        if yes or ask("Also remove the hidden Windows account Turtle made for tasks without internet, and its firewall "
                      "rule? Windows asks for administrator permission. y = remove, Enter = keep it (unused): "):
            ok, why = ops.remove_offline_tasks(install)
            if ok:
                say("The tasks account and its firewall rule are removed.")
            else:
                problems.append(f"The hidden Windows account \"Coherent Turtle tasks\" is still there ({why}); it is not "
                                "used once Turtle is gone. To remove it later: run Uninstall again, or, as an "
                                "administrator, Command Prompt: net user CoherentTurtleTasks /delete")
        else:
            say("The tasks account is kept (unused without Turtle).")

    try:
        items = ops.creds(CRED_FILTER)
        n = kept = 0
        for target, ctype in items:
            if not target.startswith(APP):          # never anything else, whatever the filter returned
                continue
            if target.startswith(SNAPSHOT_KEYS) and target[len(SNAPSHOT_KEYS):] not in gone:
                kept += 1                           # its Turtle folder is kept (or unknown here): never deleted
                continue
            try:
                n += 1 if ops.cred_delete(target, ctype) else 0
            except OSError as e:
                problems.append(f"Saved key {target!r} could not be removed ({e}).")
        say(f"Saved keys removed: {n}." + (f" Snapshot keys kept with their Turtle folder: {kept} (they stay in "
                                           "Credential Manager; a reinstall uses them again)." if kept else ""))
    except OSError as e:
        problems.append(f"Turtle's saved keys could not be listed ({e}).")

    menu = Path(ops.start_menu()) / APP
    if menu.is_dir():
        shutil.rmtree(menu, ignore_errors=True)
    settings = rec_path.parent
    if settings.is_dir() and not inside(settings, install):
        shutil.rmtree(settings, ignore_errors=True)
    left = stop_programs_in(ops, install, say)   # anything the toolkit started from the install folder meanwhile
    if left:
        problems.append("Some of Turtle's programs are still running; restart Windows, then delete " + str(install))
    for p in problems:
        say("Note: " + p)
    say(f"{APP} is removed" + (" (see the notes above)." if problems else ".")
        + " The install folder is deleted next.")
    return 0


def last_line(out: str) -> str:
    lines = [ln.strip() for ln in (out or "").replace("\r\n", "\n").split("\n") if ln.strip()]
    s = lines[-1] if lines else "no details"
    for p in ("[organism] error: ", "[organism] "):
        if s.startswith(p):
            s = s[len(p):]
    return s


def copy_payload(src: Path, dst: Path) -> int:
    """Copy the payload's files (content only: a file's other streams, such as the downloaded-from-the-internet mark,
    are not copied, as an installer writes new files). Returns the number of files."""
    n = 0
    for root, dirs, files in os.walk(src):
        dirs.sort()
        rel = Path(root).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in sorted(files):
            s = Path(root) / f
            if s.is_symlink():
                raise OSError(f"refused: {s} is a link")
            shutil.copyfile(s, dst / rel / f)
            n += 1
    return n


def install(ops, payload: Path, to: Path | None = None, yes: bool = False, start: bool = True,
            shortcuts: bool = True, offline: str = "ask") -> int:
    say, ask = ops.say, ops.ask
    payload = Path(payload)
    prob = version_problem(ops.windows_build())
    if prob:
        say(prob)
        return 1
    if ops.native_arm64():
        say(ARM_WORDS)
        if yes or not ask("Install anyway? y = install, Enter = stop: "):
            say("Nothing was installed.")
            return 2
    if not (payload / EXE).is_file() or not (payload / "kit" / "bin" / "organism.py").is_file():
        say(f"This folder is not a complete {APP} package: {payload}")
        return 1
    chosen = to is not None
    to = Path(to or Path(ops.user_programs()) / APP)
    if inside(payload, to) or inside(to, payload):
        say(f"{APP} is already installed in {to}. Open it from the Start menu.")
        return 1
    if chosen and to.exists() and install_mark(to) is None:
        # review m5: a folder given with --to is replaced only when it is an installed copy of Turtle
        say(f"{to} already exists and is not an installed copy of {APP}; it is not replaced. Choose a new folder. "
            "Nothing was changed.")
        return 1
    if to.exists():
        if not yes and not ask(f"{APP} is already installed in {to}. Replace it with this test build? Your Turtle "
                               "folder, tasks and models are not touched. y = replace, Enter = stop: "):
            say("Nothing was changed.")
            return 2
        say("Stopping the installed Turtle...")
        if stop_programs_in(ops, to, say):
            say("Close Coherent Turtle (right-click the turtle near the clock > Quit), then run this again.")
            return 1
    say(f"Copying {APP} to {to} ...")
    new, old = to.with_name(to.name + ".new"), to.with_name(to.name + ".old")
    for d in (new, old):
        if d.exists():
            shutil.rmtree(d)
    n = copy_payload(payload, new)
    (new / INSTALL_MARK).write_text(json.dumps({"app": APP, "path": str(to), "installed_at": time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=1) + "\n", encoding="utf-8")
    if to.exists():
        os.replace(to, old)
    os.replace(new, to)
    shutil.rmtree(old, ignore_errors=True)
    say(f"Copied {n} files.")
    if shortcuts:
        menu = Path(ops.start_menu()) / APP
        menu.mkdir(parents=True, exist_ok=True)
        icon = to / "Assets" / "turtle.ico"
        for name, target, args in ((APP, to / EXE, ""),
                                   ("Make machine report", to / "Make machine report.cmd", ""),
                                   ("Uninstall Coherent Turtle", to / "Uninstall Coherent Turtle.cmd", ""),
                                   ("Read me (beta)", to / "README-BETA.txt", "")):
            ops.shortcut(menu / f"{name}.lnk", target, args, to, icon)
        say(f'Start menu: "{APP}" folder (the app, Make machine report, Uninstall, Read me).')
    # the one administrator step (owner 2026-12-26): tasks without internet run as their own account (winlocked.py).
    # offline: "ask" (the person decides; --yes runs never answer it for them), "yes" (CI and scripted installs), "no"
    if offline != "no":
        say("")
        say(OFFLINE_WORDS)
        if offline == "yes" or (not yes and ask("Allow tasks without internet now? y = allow (Windows asks for "
                                                  "administrator permission), Enter = not now: ")):
            ok, why = ops.allow_offline_tasks(to)
            say("Tasks without internet are allowed." if ok else f"Not done: {why} Such tasks stay refused; you can "
                "run the installer again later to allow them.")
        else:
            say("Not now: tasks that must run without internet are refused. Run the installer again to allow them.")
    if start:
        ops.start(to / EXE)
        say(f"{APP} is starting: its window opens; afterwards the turtle sits near the clock (look under ^ if you "
            "do not see it).")
    return 0


def report(ops, install: Path) -> int:
    code, out = organism_cmd(ops, Path(install), ["machine", "report"], 1800)   # the self-check walks private places; a killed check is undone later (journal)
    text = (out or "").replace("\r\n", "\n").rstrip() + "\n"
    if code != 0:
        text = ("The machine report could not be made completely. What it said:\n\n" + text)
    dest = Path(ops.desktop()) / REPORT_NAME
    dest.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))      # Notepad's line ends, on any OS
    ops.say(f"Saved on your Desktop: {REPORT_NAME}. Read it (it holds no names, file names or serial numbers), then "
            "send it back as the test checklist says.")
    ops.open_text(dest)
    return 0 if code == 0 else 1


# ------------------------------------------------------------------ Windows
class WinOps:
    """The Windows calls behind the decisions above (ctypes, winreg, the toolkit's lib/win helpers)."""

    def __init__(self, kit: Path):
        sys.path.insert(0, str(Path(kit) / "lib" / "win"))

    # places
    def env(self) -> dict:
        return dict(os.environ)

    def home(self) -> str:
        return os.environ.get("USERPROFILE") or str(Path.home())

    def local_appdata(self) -> str:
        return os.environ.get("LOCALAPPDATA") or str(Path(self.home()) / "AppData" / "Local")

    def _known(self, guid: str, fallback: str) -> str:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("b", ctypes.c_ubyte * 16)]
        g = GUID()
        ctypes.memmove(g.b, uuid.UUID(guid).bytes_le, 16)
        p = ctypes.c_wchar_p()
        f = ctypes.windll.shell32.SHGetKnownFolderPath
        f.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        try:
            if f(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0 and p.value:
                return p.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(p)
        return fallback

    def user_programs(self) -> str:      # FOLDERID_UserProgramFiles = %LOCALAPPDATA%\Programs
        return self._known("5CD7AEE2-2219-4A67-B85D-6C9CE15660CB", str(Path(self.local_appdata()) / "Programs"))

    def start_menu(self) -> str:         # FOLDERID_Programs (the person's Start menu programs)
        return self._known("A77F5D77-2E2B-44C3-A6A2-ABA601054A51",
                           str(Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"))

    def desktop(self) -> str:            # FOLDERID_Desktop (also when OneDrive moved it)
        return self._known("B4BFCC3A-DB2C-424C-B029-7FE99A87C641", str(Path(self.home()) / "Desktop"))

    # the machine
    def windows_build(self) -> int | None:
        try:
            return int(sys.getwindowsversion().build)
        except AttributeError:
            return None

    def native_arm64(self) -> bool:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        f = getattr(k, "IsWow64Process2", None)
        if f is not None:
            f.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
            pm, nm = wintypes.USHORT(), wintypes.USHORT()
            if f(k.GetCurrentProcess(), ctypes.byref(pm), ctypes.byref(nm)):
                return nm.value == 0xAA64                  # IMAGE_FILE_MACHINE_ARM64
        return "ARM" in (os.environ.get("PROCESSOR_IDENTIFIER", "") + os.environ.get("PROCESSOR_ARCHITEW6432", "")
                         + os.environ.get("PROCESSOR_ARCHITECTURE", "")).upper()

    # processes
    def processes(self) -> list[tuple[int, str]]:
        import winproc
        out = []
        for pid in winproc.snapshot():
            e = winproc.exe(pid)
            if e:
                out.append((pid, e))
        return out

    def kill(self, pid: int) -> bool:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.OpenProcess(0x0001 | 0x00100000, False, int(pid))      # PROCESS_TERMINATE | SYNCHRONIZE
        if not h:
            return ctypes.get_last_error() == 87                      # ERROR_INVALID_PARAMETER: already gone
        try:
            k.TerminateProcess(h, 1)
            return k.WaitForSingleObject(h, 10000) == 0
        finally:
            k.CloseHandle(h)

    def run(self, argv: list[str], timeout: float) -> tuple[int, str]:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        try:
            r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, stdin=subprocess.DEVNULL, env=env, cwd=self.home(),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.returncode, (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            return 124, f"no answer within {int(timeout)} seconds"
        except OSError as e:
            return 127, str(e)

    def start(self, exe: Path) -> None:
        subprocess.Popen([str(exe)], cwd=str(exe.parent), close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

    def open_text(self, p: Path) -> None:
        subprocess.Popen(["notepad.exe", str(p)], close_fds=True)

    # registry and saved keys
    def reg_delete_value(self, key: str, name: str) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
                return True
        except FileNotFoundError:
            return False

    def creds(self, flt: str) -> list[tuple[str, int]]:
        import ctypes
        from ctypes import wintypes
        import winsecret
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        PC = ctypes.POINTER(winsecret.CREDENTIALW)
        adv.CredEnumerateW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                       ctypes.POINTER(ctypes.POINTER(PC))]
        adv.CredFree.argtypes = [ctypes.c_void_p]
        n, arr = wintypes.DWORD(), ctypes.POINTER(PC)()
        if not adv.CredEnumerateW(flt, 0, ctypes.byref(n), ctypes.byref(arr)):
            if ctypes.get_last_error() == 1168:                    # ERROR_NOT_FOUND: none
                return []
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return [(arr[i].contents.TargetName, int(arr[i].contents.Type)) for i in range(n.value)]
        finally:
            adv.CredFree(arr)

    def cred_delete(self, target: str, ctype: int) -> bool:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        if adv.CredDeleteW(target, ctype, 0):
            return True
        if ctypes.get_last_error() == 1168:
            return False
        raise ctypes.WinError(ctypes.get_last_error())

    # files
    def recycle(self, p: Path) -> bool:
        """Move to the Recycle Bin without any dialog (Windows deletes what is too big for it)."""
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        op = SHFILEOPSTRUCTW()
        op.wFunc = 3                                               # FO_DELETE
        op.pFrom = str(Path(p).resolve()) + "\0"                   # double-NUL terminated (ctypes adds one)
        op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400              # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return rc == 0 and not op.fAnyOperationsAborted and not Path(p).exists()

    def shortcut(self, lnk: Path, target: Path, args: str, workdir: Path, icon: Path) -> None:
        """A .lnk through Windows' own shell object; every value goes in as an environment variable, never inside
        the script text (names with spaces or quotes cannot break it)."""
        ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:TT_LNK); $s.TargetPath = $env:TT_TARGET; "
              "$s.Arguments = $env:TT_ARGS; $s.WorkingDirectory = $env:TT_DIR; "
              "if (Test-Path -LiteralPath $env:TT_ICON) { $s.IconLocation = $env:TT_ICON + ',0' }; $s.Save()")
        env = dict(os.environ, TT_LNK=str(lnk), TT_TARGET=str(target), TT_ARGS=args, TT_DIR=str(workdir),
                   TT_ICON=str(icon))
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], env=env, check=True,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    # the one administrator step: the tasks account and its firewall rule (lib/win/winlocked.py, elevated)
    def _elevated_winlocked(self, install: Path, args: list[str]) -> dict:
        """Run winlocked.py elevated (Windows asks for administrator permission) and read its answer file."""
        import ctypes
        import json as _json
        from ctypes import wintypes
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP / "setup"
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)                                  # private: the person (and administrators) only
        res = d / "offline-tasks.json"
        res.unlink(missing_ok=True)

        class SEI(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                        ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                        ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                        ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                        ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
        kit = Path(install) / "kit"
        py = kit / ".tools" / "python" / "python.exe"
        params = subprocess.list2cmdline(["-X", "utf8", "-B", str(kit / "lib" / "win" / "winlocked.py"), *args,
                                          "--out", str(res)])
        sei = SEI(cbSize=ctypes.sizeof(SEI), fMask=0x40, lpVerb="runas", lpFile=str(py), lpParameters=params,
                  lpDirectory=str(kit), nShow=0)                # SEE_MASK_NOCLOSEPROCESS, hidden window
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        if not shell.ShellExecuteExW(ctypes.byref(sei)):
            e = ctypes.get_last_error()
            return {"ok": False, "error": "administrator permission was not given." if e == 1223 else f"Windows error {e}."}
        k32 = ctypes.WinDLL("kernel32")
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.WaitForSingleObject(sei.hProcess, 180000)
        k32.CloseHandle(sei.hProcess)
        try:
            return _json.loads(res.read_text())
        except (OSError, ValueError):
            return {"ok": False, "error": "the administrator step did not report back."}
        finally:
            res.unlink(missing_ok=True)

    def allow_offline_tasks(self, install: Path) -> tuple[bool, str]:
        import winlocked
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP / "setup"
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        pwf = winlocked.new_password(d)
        try:
            out = self._elevated_winlocked(install, ["setup", str(pwf)])
        finally:
            pwf.unlink(missing_ok=True)
        if not out.get("ok"):
            return False, str(out.get("error") or "the administrator step failed.")
        st = winlocked.status()
        return (True, "") if st.get("ready") else (False, str(st.get("why", "it is not in place")) + ".")

    def offline_tasks_account(self) -> bool:
        import winlocked
        return winlocked.account_sid() is not None

    def forget_offline_entries(self) -> tuple[bool, str]:
        """The tasks account's entries on the person's folders (attributes above the turtle folders, grants a crashed
        turn left): taken off as the person, before the account goes (its SID names them)."""
        import winlocked
        r = winlocked.forget_entries()
        return bool(r.get("ok")), "; ".join(r.get("left") or [])

    def remove_offline_tasks(self, install: Path) -> tuple[bool, str]:
        out = self._elevated_winlocked(install, ["remove"])
        return bool(out.get("ok")), str(out.get("error") or "")

    # talking to the person
    def say(self, s: str) -> None:
        print(s, flush=True)

    def ask(self, q: str, word: str | None = None) -> bool:
        try:
            a = input(q).strip()
        except EOFError:
            return False
        return a == word if word else a.lower() in ("y", "yes")


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("install", "uninstall", "report"):
        print(__doc__)
        return 1
    cmd, where = argv[0], Path(argv[1])
    flags = argv[2:]
    to = None
    if "--to" in flags:
        i = flags.index("--to")
        to = Path(flags[i + 1])
    kit = where / "kit"
    ops = WinOps(kit)
    try:
        if cmd == "install":
            off = "yes" if "--allow-offline-tasks" in flags else "no" if "--no-offline-tasks" in flags else "ask"
            return install(ops, where, to, yes="--yes" in flags, start="--no-start" not in flags,
                           shortcuts="--no-shortcuts" not in flags, offline=off)
        if cmd == "uninstall":
            return uninstall(ops, where, yes="--yes" in flags)
        return report(ops, where)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 2
    except OSError as e:
        print(f"Could not finish: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
