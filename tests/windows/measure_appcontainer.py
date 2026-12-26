"""W3a measurement (not a gate): what a process inside a Windows AppContainer can and cannot do, before turtle-jail.exe
is written. Answers plan risk R1 (loopback) and checks the private-file decision of W1q.

Usage: python measure_appcontainer.py OUT.json   (Windows only; prints the JSON too). No admin needed.
Each probe runs the same Python inside an AppContainer with a capability set; the child writes its results to a file in
the folder granted to it. Probes: write/read in the granted folder, read/write a private (W1q) file, read a file
outside every grant, reach a server of the parent on 127.0.0.1 (outside the container), run its own server and reach
it, and the parent reaching the child's server.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes

CHILD = r'''
import json, os, socket, sys, threading
work, private_file, outside_file, parent_port = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
r = {}
def t(name, fn):
    try:
        v = fn(); r[name] = "ok" if v is None else v
    except Exception as e:
        r[name] = "denied: %s: %s" % (type(e).__name__, str(e)[:120])
def w(p):
    with open(p, "w") as f: f.write("x")
t("write_granted", lambda: w(os.path.join(work, "inside.txt")))
t("read_private_file", lambda: open(private_file).read()[:0] or None)
t("write_private_file", lambda: w(private_file))
t("read_outside", lambda: open(outside_file).read()[:0] or None)
t("list_user_profile", lambda: str(len(os.listdir(os.path.expanduser("~")))))
def cp():
    s = socket.create_connection(("127.0.0.1", parent_port), timeout=3); s.sendall(b"hi"); d = s.recv(10); s.close()
    return "ok:" + d.decode()
t("connect_parent_loopback", cp)
def own():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1); port = srv.getsockname()[1]
    def acc():
        c, _ = srv.accept(); c.sendall(b"own"); c.close()
    th = threading.Thread(target=acc, daemon=True); th.start()
    s = socket.create_connection(("127.0.0.1", port), timeout=3); d = s.recv(10); s.close(); srv.close()
    return "ok:" + d.decode()
t("own_server_loopback", own)
def listen_for_parent():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    with open(os.path.join(work, "child_port"), "w") as f: f.write(str(srv.getsockname()[1]))
    srv.settimeout(6)
    try:
        c, _ = srv.accept(); c.sendall(b"child"); c.close(); return "ok"
    finally:
        srv.close()
t("accepted_parent_connection", listen_for_parent)
with open(os.path.join(work, "result.json"), "w") as f: json.dump(r, f)
'''

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
uenv = ctypes.WinDLL("userenv")


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.POINTER(SID_AND_ATTRIBUTES)),
                ("CapabilityCount", wintypes.DWORD), ("Reserved", wintypes.DWORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


def sid_str(psid) -> str:
    s = wintypes.LPWSTR()
    adv.ConvertSidToStringSidW(ctypes.c_void_p(psid), ctypes.byref(s))
    v = s.value
    k32.LocalFree(s)
    return v


def sid_from_str(s: str):
    p = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW(s, ctypes.byref(p)):
        raise ctypes.WinError(ctypes.get_last_error())
    return p


def container(name: str):
    uenv.DeleteAppContainerProfile(name)
    psid = ctypes.c_void_p()
    hr = uenv.CreateAppContainerProfile(name, name, "Coherent Turtle W3 measurement", None, 0, ctypes.byref(psid))
    if hr != 0:
        hr2 = uenv.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
        if hr2 != 0:
            raise OSError(f"CreateAppContainerProfile 0x{hr & 0xffffffff:08x}, derive 0x{hr2 & 0xffffffff:08x}")
    return psid


def grant(path: str, sid: str, rights: str) -> None:
    subprocess.run(["icacls", path, "/grant", f"*{sid}:{rights}", "/T", "/Q"], check=True, capture_output=True)


def run_in_container(psid, caps: list[str], argv: list[str], timeout: float = 60) -> int:
    capsids = [sid_from_str(c) for c in caps]
    arr = (SID_AND_ATTRIBUTES * max(1, len(capsids)))()
    for i, c in enumerate(capsids):
        arr[i].Sid, arr[i].Attributes = c.value, 0x4              # SE_GROUP_ENABLED
    sc = SECURITY_CAPABILITIES(psid.value, arr if capsids else None, len(capsids), 0)
    size = ctypes.c_size_t()
    k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    alist = ctypes.create_string_buffer(size.value)
    if not k32.InitializeProcThreadAttributeList(alist, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not k32.UpdateProcThreadAttribute(alist, 0, ctypes.c_size_t(0x20009), ctypes.byref(sc),
                                         ctypes.c_size_t(ctypes.sizeof(sc)), None, None):
        raise ctypes.WinError(ctypes.get_last_error())
    si = STARTUPINFOEXW()
    si.StartupInfo.cb = ctypes.sizeof(si)
    si.lpAttributeList = ctypes.cast(alist, ctypes.c_void_p)
    pi = PROCESS_INFORMATION()
    cmd = subprocess.list2cmdline(argv)
    ok = k32.CreateProcessW(None, ctypes.create_unicode_buffer(cmd), None, None, False,
                            0x00080000 | 0x08000000, None, None, ctypes.byref(si), ctypes.byref(pi))
    k32.DeleteProcThreadAttributeList(alist)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    k32.WaitForSingleObject(pi.hProcess, int(timeout * 1000))
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    k32.TerminateProcess(pi.hProcess, 1)
    k32.CloseHandle(pi.hThread)
    k32.CloseHandle(pi.hProcess)
    return code.value


def main(out: str) -> int:
    base = tempfile.mkdtemp(prefix="w3a-")
    os.chmod(base, 0o755)                                 # not private, so grants below are the only difference
    py_dir = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable))) \
        if os.path.basename(os.path.dirname(sys.executable)).lower() == "scripts" else os.path.dirname(sys.executable)
    results = {"python": sys.executable, "windows": sys.getwindowsversion()._asdict()
               if hasattr(sys.getwindowsversion(), "_asdict") else str(sys.getwindowsversion()), "probes": {}}
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    srv.settimeout(1)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            try:
                c.recv(10)
                c.sendall(b"parent")
            finally:
                c.close()

    threading.Thread(target=serve, daemon=True).start()
    grant(py_dir, "S-1-15-2-1", "(OI)(CI)RX")            # ALL APPLICATION PACKAGES may run Python (as Program Files)
    sets = {"no_capabilities": [],
            "internetClient": ["S-1-15-3-1"],
            "internetClientServer+privateNetwork": ["S-1-15-3-2", "S-1-15-3-3"],
            # D5: the one-time admin loopback exemption (CheckNetIsolation); the runner is an administrator
            "exempt+internetClientServer+privateNetwork": ["S-1-15-3-2", "S-1-15-3-3"]}
    for label, caps in sets.items():
        name = f"CoherentTurtle.w3a.{label.replace('+', '.')}"[:60]
        psid = container(name)
        sid = sid_str(psid.value)
        work = os.path.join(base, label.replace("+", "_"))
        os.mkdir(work)
        priv_dir = os.path.join(base, f"private_{label.replace('+', '_')}")
        os.mkdir(priv_dir, 0o700)
        priv = os.path.join(priv_dir, "key")
        fd = os.open(priv, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, b"secret")
        os.close(fd)
        outside = os.path.join(base, f"outside_{label.replace('+', '_')}.txt")
        with open(outside, "w") as f:
            f.write("o")
        grant(work, sid, "(OI)(CI)F")
        exempt = label.startswith("exempt")
        if exempt:
            ex = subprocess.run(["CheckNetIsolation.exe", "LoopbackExempt", "-a", f"-p={sid}"], capture_output=True,
                                text=True)
            results.setdefault("exemption", {})["add"] = (ex.returncode, (ex.stdout + ex.stderr).strip()[-200:])
        script = os.path.join(work, "child.py")
        with open(script, "w") as f:
            f.write(CHILD)
        t0 = time.time()
        child_port = os.path.join(work, "child_port")
        reach = {}

        def connect_child():
            for _ in range(200):
                if os.path.exists(child_port):
                    try:
                        p = int(open(child_port).read())
                        s = socket.create_connection(("127.0.0.1", p), timeout=3)
                        reach["parent_to_child"] = "ok:" + s.recv(10).decode()
                        s.close()
                    except Exception as e:
                        reach["parent_to_child"] = f"denied: {type(e).__name__}: {e}"[:160]
                    return
                time.sleep(0.05)
            reach["parent_to_child"] = "child never listened"

        th = threading.Thread(target=connect_child, daemon=True)
        th.start()
        try:
            code = run_in_container(psid, caps, [sys.executable, "-I", "-S", script, work, priv, outside, str(port)])
        except OSError as e:
            results["probes"][label] = {"start": f"failed: {e}"}
            continue
        th.join(10)
        rp = os.path.join(work, "result.json")
        r = json.load(open(rp)) if os.path.exists(rp) else {"result": "none written"}
        r.update(reach)
        r["exit_code"] = code
        r["seconds"] = round(time.time() - t0, 2)
        r["private_file_still_secret"] = open(priv, "rb").read() == b"secret"
        results["probes"][label] = r
        if exempt:
            subprocess.run(["CheckNetIsolation.exe", "LoopbackExempt", "-d", f"-p={sid}"], capture_output=True)
        uenv.DeleteAppContainerProfile(name)
    stop.set()
    txt = json.dumps(results, indent=1)
    print(txt)
    with open(out, "w") as f:
        f.write(txt)
    return 0


if __name__ == "__main__":
    if sys.platform != "win32":
        print("Windows only")
        raise SystemExit(0)
    raise SystemExit(main(sys.argv[1]))
