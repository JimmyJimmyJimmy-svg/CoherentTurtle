"""service.py — run the turtle loop as a user service that survives crashes and reboots.

Linux: a systemd user unit organism-turtle-<org-id>.service (Restart=always, WatchdogSec fed by the loop), enabled
and started; reboot survival needs "linger" for the user (checked; the one command to turn it on is printed).
macOS: a launchd agent ~/Library/LaunchAgents/to.organism.turtle.<org-id>.plist (KeepAlive, RunAtLoad: restarted after
a crash, started at login) and a second one, <label>.ensure, that runs `organism turtle ensure` every 5 minutes (it
replaces a hung loop: launchd has no watchdog, and a user crontab would make macOS ask for permission). A launchd agent
starts when the owner logs in, not at boot. macOS keeps background services out of Desktop, Documents, Downloads and
iCloud Drive, so install refuses a toolkit or organism kept there.
Neither available: prints a crontab @reboot line and the foreground command.
The Mac app runs the same loop from its own login item (SMAppService); its agent sets ORGANISM_TURTLE_APP_LABEL so
`turtle ensure` asks launchd to restart that one instead of starting a second, unmanaged loop.
ORGANISM_SERVICE_PLATFORM=darwin|linux forces one (tests; launchctl is then whatever is first on PATH).
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
import slot as slotmod  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)


def unit_name(root: Path) -> str:
    return f"organism-turtle-{slotmod.org_id(root)}.service"


def unit_text(root: Path) -> str:
    path = f"{KIT / 'bin'}:/usr/local/bin:/usr/bin:/bin:{Path.home() / '.local' / 'bin'}"
    return f"""[Unit]
Description=Coherent Turtle loop for the organism at {root}
After=network-online.target

[Service]
Type=notify
NotifyAccess=all
Environment=ORGANISM_ROOT={root}
Environment=ORGANISM_TURTLE_SERVICE=1
Environment=PATH={path}
WorkingDirectory={root}
ExecStart={KIT / 'bin' / 'organism'} turtle run
Restart=always
RestartSec=10
WatchdogSec=120
KillMode=mixed
TimeoutStopSec=150

[Install]
WantedBy=default.target
"""


def _cron(root: Path, install: bool) -> None:
    """Backstop (review C11): every 5 minutes `organism turtle ensure` restarts a loop that died or hung."""
    if not shutil.which("crontab"):
        return
    tag = f"# organism-turtle-ensure {root}"
    line = (f"*/5 * * * * cd '{root}' && ORGANISM_ROOT='{root}' PATH='{KIT / 'bin'}':/usr/local/bin:/usr/bin:/bin "
            f"'{KIT / 'bin' / 'organism'}' turtle ensure >> '{root / 'logs' / 'turtle.log'}' 2>&1 {tag}")
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout.splitlines()
    new = [l for l in cur if not l.endswith(tag)] + ([line] if install else [])
    subprocess.run(["crontab", "-"], input="\n".join(new) + "\n", text=True)


def _darwin() -> bool:
    f = os.environ.get("ORGANISM_SERVICE_PLATFORM", "")
    return f == "darwin" if f else platform.system() == "Darwin"


def main(root: Path, cmd: str, a: list[str]) -> int:
    if _darwin():
        return _launchd(root, cmd)
    _cron(root, cmd == "install")
    if not shutil.which("systemctl") or subprocess.run(["systemctl", "--user", "show-environment"],
                                                        capture_output=True).returncode != 0:
        print("turtle: no systemd user manager here. Run it in the foreground (organism turtle run) or add to your "
              f"crontab:\n  @reboot cd {root} && ORGANISM_ROOT={root} {KIT / 'bin' / 'organism'} turtle run "
              f">>{root / 'logs' / 'turtle.log'} 2>&1")
        return 1
    d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    u = d / unit_name(root)
    if cmd == "uninstall":
        _note_stop(root, cmd)
        subprocess.run(["systemctl", "--user", "disable", "--now", unit_name(root)], capture_output=True)
        if u.exists():
            u.unlink()
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        print(f"turtle: service removed ({unit_name(root)})")
        return 0
    d.mkdir(parents=True, exist_ok=True)
    u.write_text(unit_text(root))
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    r = subprocess.run(["systemctl", "--user", "enable", "--now", unit_name(root)], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"turtle: could not start the service: {r.stderr.strip()[-300:]}", file=sys.stderr)
        return 1
    print(f"turtle: service {unit_name(root)} enabled and started")
    user = os.environ.get("USER") or ""
    lr = subprocess.run(["loginctl", "show-user", user, "-p", "Linger"], capture_output=True, text=True)
    if "Linger=yes" not in lr.stdout:
        print(f"turtle: it will NOT start after a reboot until linger is on for {user}: loginctl enable-linger {user}")
    return 0


def label(root: Path) -> str:
    return f"to.organism.turtle.{slotmod.org_id(root)}"


def plist_path(lbl: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{lbl}.plist"


PROTECTED = ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")


def protected(p: Path) -> str | None:
    """The macOS privacy-protected folder p is in (launchd agents cannot read there without a System Settings grant)."""
    rp = str(Path(p).resolve())
    for d in PROTECTED:
        h = str((Path.home() / d).resolve())
        if rp == h or rp.startswith(h + "/"):
            return d
    return None


def plist_data(root: Path, lbl: str, args: list[str], keep_alive: bool) -> dict:
    tools = KIT / ".tools" / "bin"
    path = ":".join([str(tools), str(KIT / "bin"), str(Path.home() / ".local" / "bin"), "/usr/bin", "/bin", "/usr/sbin",
                     "/sbin", "/usr/local/bin", "/opt/homebrew/bin"])
    d = {"Label": lbl, "ProgramArguments": launch.organism(KIT) + args,
         "EnvironmentVariables": {"ORGANISM_ROOT": str(root), "PATH": path, "ORGANISM_TURTLE_SERVICE": "1",
                                  "PYTHONDONTWRITEBYTECODE": "1"},     # 0.2 M4: no caches in the app's files
         "WorkingDirectory": str(root),
         "StandardOutPath": str(root / "logs" / "turtle.log"), "StandardErrorPath": str(root / "logs" / "turtle.log"),
         "ProcessType": "Standard"}
    if keep_alive:
        d["RunAtLoad"] = d["KeepAlive"] = True
        d["ThrottleInterval"] = 10      # seconds between restarts after an exit
        d["ExitTimeOut"] = 150          # seconds launchd waits after SIGTERM: the loop winds a running turn down
    else:
        d.update({"RunAtLoad": False, "StartInterval": 300})
    return d


def _lc(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    exe = shutil.which("launchctl") or "/bin/launchctl"
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess([exe, *args], 127, "", str(e))


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _load(p: Path, lbl: str) -> bool:
    _lc("bootout", f"{_domain()}/{lbl}", timeout=180)     # a running loop may take up to ExitTimeOut (150 s) to stop
    for i in range(3):          # right after a bootout, bootstrap can fail once ("Input/output error"): try again
        if _lc("bootstrap", _domain(), str(p)).returncode == 0:
            break
        time.sleep(1 + i)
    else:
        _lc("load", "-w", str(p))       # older form; also works where the gui domain is not reachable (ssh session)
    return _lc("print", f"{_domain()}/{lbl}").returncode == 0 or _lc("list", lbl).returncode == 0


def _unload(p: Path, lbl: str) -> None:
    if _lc("bootout", f"{_domain()}/{lbl}", timeout=180).returncode != 0 and p.exists():
        _lc("unload", str(p))


def managed_start(root: Path) -> bool:
    """macOS with the launchd agent installed: ask launchd to start the loop (never a second, unmanaged copy). False on
    Linux and when no agent is installed (the caller starts the loop itself)."""
    if not _darwin():
        # Linux: when the systemd unit is installed, it owns the loop. Active = it runs the loop or waits to become it
        # (starting a second, unsupervised copy here would make the unit find the lock taken); otherwise start it.
        u = Path.home() / ".config" / "systemd" / "user" / unit_name(root)
        if not u.exists() or not shutil.which("systemctl"):
            return False
        env = dict(os.environ)       # cron has no XDG_RUNTIME_DIR: without it systemctl --user cannot reach the bus
        rd = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        env.setdefault("XDG_RUNTIME_DIR", rd)
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={rd}/bus")
        r = subprocess.run(["systemctl", "--user", "is-active", unit_name(root)], capture_output=True, text=True, env=env)
        st = r.stdout.strip()
        if st in ("active", "activating", "reloading"):
            return True
        if st in ("inactive", "failed", "deactivating"):
            return subprocess.run(["systemctl", "--user", "restart", unit_name(root)], capture_output=True,
                                  env=env).returncode == 0
        return False         # the user's systemd cannot be reached: the caller starts the loop itself
    app = os.environ.get("ORGANISM_TURTLE_APP_LABEL")     # the Mac app's login item runs the loop (SMAppService)
    if app and re.fullmatch(r"[A-Za-z0-9.-]{1,100}", app) and _lc("print", f"{_domain()}/{app}").returncode == 0:
        return _lc("kickstart", f"{_domain()}/{app}").returncode == 0
    lbl = label(root)
    if not plist_path(lbl).exists():
        return False
    return _lc("kickstart", f"{_domain()}/{lbl}").returncode == 0


def _note_stop(root: Path, cmd: str) -> None:
    """The service stops a running loop now: say so (it lands in the loop's last heartbeat)."""
    try:
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import slot
        if not slot.loop_running(root):      # nothing to stop: no reason left behind for an unrelated stop later
            return
        slot.note_stop(root, f"organism turtle {cmd}", "the background service was removed" if cmd == "uninstall"
                       else "the background service was set up again (the loop restarts)")
    except Exception:      # noqa: BLE001
        pass


def _launchd(root: Path, cmd: str) -> int:
    import plistlib
    lbl = label(root)
    main_p, ens_p = plist_path(lbl), plist_path(lbl + ".ensure")
    _note_stop(root, cmd)
    if cmd == "uninstall":
        for p, l in ((ens_p, lbl + ".ensure"), (main_p, lbl)):
            _unload(p, l)
            if p.exists():
                p.unlink()
        print(f"turtle: launchd agent removed ({lbl})")
        return 0
    for what, p in (("the toolkit", KIT), ("the organism", root)):
        d = protected(p)
        if d:
            name = "iCloud Drive" if d.startswith("Library") else d
            print(f"turtle: {what} is in your {name} folder ({p}). macOS "
                  "keeps background services out of Desktop, Documents, Downloads and iCloud Drive, so the service "
                  "could not run it. Move it (for example to your home folder) and run: organism turtle install. "
                  "Meanwhile: organism turtle run (in a terminal).", file=sys.stderr)
            return 1
    (root / "logs").mkdir(exist_ok=True)
    main_p.parent.mkdir(parents=True, exist_ok=True)
    for p, data in ((main_p, plist_data(root, lbl, ["turtle", "run"], True)),
                    (ens_p, plist_data(root, lbl + ".ensure", ["turtle", "ensure"], False))):
        tmp = p.with_suffix(".plist.tmp")
        with open(tmp, "wb") as fh:
            plistlib.dump(data, fh)
        os.replace(tmp, p)
    ok = _load(main_p, lbl)
    _load(ens_p, lbl + ".ensure")
    if not ok:
        print(f"turtle: wrote {main_p} but launchd did not load it (log in to the Mac's desktop session, then run "
              "organism turtle install again; or run it in a terminal: organism turtle run)", file=sys.stderr)
        return 1
    # the ensure agent first runs 5 minutes from now and runs the host watchdog and the dashboard refresh then (no
    # cron on a Mac); run them once here so a doctor right after installing does not report them as never run
    for cmd in (["bash", str(KIT / "core" / "sensors" / "host_watchdog.sh")], [*launch.organism(KIT), "refresh"]):
        try:
            subprocess.run(cmd, cwd=str(root), env={**os.environ, "ORGANISM_ROOT": str(root)}, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=120)
        except (OSError, subprocess.SubprocessError):
            pass
    print(f"turtle: launchd agent {lbl} loaded: it restarts after a crash and starts when you log in "
          f"(and {lbl}.ensure checks every 5 minutes that the loop is not stuck)")
    return 0
