"""service.py — run the turtle loop as a user service that survives crashes and reboots.

Linux: a systemd user unit organism-turtle-<org-id>.service (Restart=always, WatchdogSec fed by the loop), enabled
and started; reboot survival needs "linger" for the user (checked; the one command to turn it on is printed).
macOS: a launchd agent ~/Library/LaunchAgents/to.organism.turtle.<org-id>.plist (KeepAlive, RunAtLoad).
Neither available: prints a crontab @reboot line and the foreground command.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
import slot as slotmod  # noqa: E402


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


def main(root: Path, cmd: str, a: list[str]) -> int:
    _cron(root, cmd == "install")
    if platform.system() == "Darwin":
        return _launchd(root, cmd)
    if not shutil.which("systemctl") or subprocess.run(["systemctl", "--user", "show-environment"],
                                                        capture_output=True).returncode != 0:
        print("turtle: no systemd user manager here. Run it in the foreground (organism turtle run) or add to your "
              f"crontab:\n  @reboot cd {root} && ORGANISM_ROOT={root} {KIT / 'bin' / 'organism'} turtle run "
              f">>{root / 'logs' / 'turtle.log'} 2>&1")
        return 1
    d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    u = d / unit_name(root)
    if cmd == "uninstall":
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


def _launchd(root: Path, cmd: str) -> int:
    label = f"to.organism.turtle.{slotmod.org_id(root)}"
    p = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if cmd == "uninstall":
        subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
        if p.exists():
            p.unlink()
        print(f"turtle: launchd agent removed ({label})")
        return 0
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{label}</string>
<key>ProgramArguments</key><array><string>{KIT / 'bin' / 'organism'}</string><string>turtle</string><string>run</string></array>
<key>EnvironmentVariables</key><dict><key>ORGANISM_ROOT</key><string>{root}</string>
<key>PATH</key><string>{KIT / 'bin'}:/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin</string></dict>
<key>WorkingDirectory</key><string>{root}</string>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>{root / 'logs' / 'turtle.log'}</string>
<key>StandardErrorPath</key><string>{root / 'logs' / 'turtle.log'}</string>
</dict></plist>
""")
    subprocess.run(["launchctl", "load", "-w", str(p)], check=False)
    print(f"turtle: launchd agent {label} loaded")
    return 0
