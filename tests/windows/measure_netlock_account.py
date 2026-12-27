"""Measurement (not a gate): network-locked tasks on Windows as a SEPARATE Windows account (the admin step at install).

measure_netlock.py measured (run 52099122471) that a firewall rule keyed by -LocalUser to a SID the turn token only
RESTRICTS with (TURNS_SID, the organism's turn SID) does not stop the turn: Windows matches the rule against the
token's normal groups, and a restricted token can only ever pass less than the person's own, so no SID-keyed rule can
tell a restricted turn from the person. A different account has its own user SID. This measures, on the elevated
runner (as the install's one admin prompt would be):
  1. make a local account (random password), hidden from the sign-in screen, and one outbound BLOCK rule for its SID;
  2. a probe started AS that account (CreateProcessWithLogonW, the secondary logon service, no admin needed at use
     time) tries the internet by address and by name, a listener on 127.0.0.1, the person's Documents and a file the
     person keeps private; the same probe as the person is the control;
  3. without the rule (control): the account reaches the internet.
Everything is removed afterwards (account, profile, rule, registry value). Results: printed and $NETLOCK_ACCOUNT_OUT.
"""
from __future__ import annotations

import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

RULE = "Coherent Turtle net-lock account measurement"
USER = "CTNetLockProbe"
PROBE = r'''
import json, socket, sys
spec = json.load(open(sys.argv[1], encoding="utf-8"))
R = {"net": {}, "dns": {}, "read": {}}
for h, p in spec["net"]:
    try:
        socket.create_connection((h, p), timeout=6).close(); R["net"][f"{h}:{p}"] = "CONNECTED"
    except OSError as e:
        R["net"][f"{h}:{p}"] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
for n in spec["dns"]:
    try:
        R["dns"][n] = "RESOLVED " + socket.getaddrinfo(n, 443)[0][4][0]
    except OSError as e:
        R["dns"][n] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
for f in spec["read"]:
    try:
        open(f, "rb").read(10); R["read"][f] = "READ"
    except OSError as e:
        R["read"][f] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
open(spec["out"], "w", encoding="utf-8").write(json.dumps(R))
'''


def ps(cmd: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                       text=True, timeout=180)
    return (r.stdout + r.stderr).strip()[-600:]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


def run_as(user: str, password: str, cmdline: str, cwd: str) -> str:
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    si = STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    pi = PROCESS_INFORMATION()
    buf = ctypes.create_unicode_buffer(cmdline)
    LOGON_WITH_PROFILE, CREATE_NO_WINDOW = 1, 0x08000000
    ok = adv.CreateProcessWithLogonW(user, ".", password, LOGON_WITH_PROFILE, None, buf, CREATE_NO_WINDOW, None, cwd,
                                     ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        return f"CreateProcessWithLogonW failed: {ctypes.get_last_error()}"
    k32.WaitForSingleObject(pi.hProcess, 90000)
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.CloseHandle(pi.hProcess)
    k32.CloseHandle(pi.hThread)
    return f"exit {code.value}"


def main() -> int:
    if sys.platform != "win32":
        print("Windows only")
        return 0
    out: dict = {}
    work = Path(tempfile.gettempdir()) / f"nla-{os.urandom(3).hex()}"
    work.mkdir()
    pw = "Ct!9" + secrets.token_hex(5)    # 14 characters: upper, lower, digit, symbol; net user asks (on the console, not stdin) above 14
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(16)
    lport = srv.getsockname()[1]
    threading.Thread(target=lambda: [c.close() for c in iter(lambda: srv.accept()[0], None)], daemon=True).start()
    docs = Path(os.environ["USERPROFILE"]) / "Documents"
    docs.mkdir(exist_ok=True)
    mine = docs / f"nla-private-{os.urandom(3).hex()}.txt"
    mine.write_text("the person's file")
    probe = work / "probe.py"
    probe.write_text(PROBE, encoding="utf-8")
    # the account needs to read the probe and Python, and write its answer (the work folder)
    py = sys.executable
    try:
        r = subprocess.run(["net", "user", USER, pw, "/add", "/active:yes", "/expires:never",
                            "/comment:Coherent Turtle measurement"], capture_output=True, text=True, timeout=120,
                           input="Y\n")             # net user asks before taking a password longer than 14 characters
        out["make_account"] = (r.stdout + r.stderr).strip()[-300:] + "\n" + ps(
            f"(New-Object System.Security.Principal.NTAccount('{USER}'))"
            ".Translate([System.Security.Principal.SecurityIdentifier]).Value")
        sid = out["make_account"].splitlines()[-1].strip()
        out["hide_from_sign_in"] = ps(
            "New-Item -Force 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon\\SpecialAccounts\\UserList' "
            f"| Out-Null; New-ItemProperty -Force -Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon\\SpecialAccounts\\UserList' -Name {USER} -Value 0 -PropertyType DWord | Out-Null; 'ok'")
        out["grants"] = ps(f"icacls '{work}' /grant '{USER}:(OI)(CI)M' | Out-Null; "
                           f"icacls '{Path(py).parent.parent}' /grant '{USER}:(OI)(CI)RX' /T /C /Q | Out-Null; 'ok'")
        for variant in ("no rule", "block rule for the account's SID"):
            if variant != "no rule":
                out["rule"] = ps(f"New-NetFirewallRule -DisplayName '{RULE}' -Direction Outbound -Action Block "
                                 f"-LocalUser 'D:(A;;CC;;;{sid})' | Out-Null; 'ok'")
            res = {}
            for who in ("account", "person"):
                o = work / f"{who}-{len(out)}.json"
                spec = work / f"spec-{who}.json"
                spec.write_text(json.dumps({"net": [["1.1.1.1", 443], ["github.com", 443], ["127.0.0.1", lport]],
                                            "dns": ["github.com"], "read": [str(mine)], "out": str(o)}))
                cmd = f'"{py}" -I -S "{probe}" "{spec}"'
                if who == "account":
                    how = run_as(USER, pw, cmd, str(work))
                else:
                    how = f"exit {subprocess.run(cmd, shell=False).returncode}"
                res[who] = {"ran": how, **(json.loads(o.read_text()) if o.exists() else {"error": "no answer"})}
            out[variant] = res
    finally:
        subprocess.run(["net", "user", USER, "/delete"], capture_output=True, timeout=120)
        out["cleanup"] = ps(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue; "
                            "Remove-ItemProperty -Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon\\SpecialAccounts\\UserList' "
                            f"-Name {USER} -ErrorAction SilentlyContinue; "
                            f"Get-CimInstance Win32_UserProfile | Where-Object {{ $_.LocalPath -like '*\\{USER}*' }} | Remove-CimInstance; 'ok'")
        try:
            mine.unlink()
        except OSError:
            pass
    text = json.dumps(out, indent=1)
    print("NET-LOCK ACCOUNT MEASUREMENT\n" + text)
    if os.environ.get("NETLOCK_ACCOUNT_OUT"):
        Path(os.environ["NETLOCK_ACCOUNT_OUT"]).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
