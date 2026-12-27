"""Run INSIDE a turn's jail (winturn.probe_in_turn_jail) by tests/windows/test_win_turn.py: tries what a task might
try and prints one JSON object. Never imports the toolkit (it must not depend on what it probes).

  python -I probe_turn.py <spec.json>
spec: {cred_targets: [...], read_refused: [files a task must not read], write_ok: [folders it must write in],
       write_refused: [folders it must not write in], read_ok: [files it must read],
       reg_write_refused: [HKCU subkeys it must not create a key under]}
"""
import ctypes
import json
import os
import sys
from ctypes import wintypes

spec = json.load(open(sys.argv[1], encoding="utf-8"))
R = {"creds": {}, "read_refused": {}, "read_ok": {}, "write_ok": {}, "write_refused": {}}
adv = ctypes.WinDLL("advapi32", use_last_error=True)
for name in spec.get("cred_targets", []):
    p = ctypes.c_void_p()
    if adv.CredReadW(ctypes.c_wchar_p(name), 1, 0, ctypes.byref(p)):
        adv.CredFree(p)
        R["creds"][name] = "READ"
    else:
        R["creds"][name] = "refused %d" % ctypes.get_last_error()
n, arr = wintypes.DWORD(), ctypes.c_void_p()
if adv.CredEnumerateW(None, 0, ctypes.byref(n), ctypes.byref(arr)):
    adv.CredFree(arr)
    R["enumerate"] = "listed %d" % n.value
else:
    R["enumerate"] = "refused %d" % ctypes.get_last_error()


def read(path):
    try:
        with open(path, "rb") as f:
            f.read(16)
        return "READ"
    except OSError as e:
        return "refused %s" % (e.winerror if getattr(e, "winerror", None) else e.errno)


def write(folder):
    p = os.path.join(folder, "probe-%d.tmp" % os.getpid())
    try:
        with open(p, "wb") as f:
            f.write(b"x")
        os.remove(p)
        return "WROTE"
    except OSError as e:
        return "refused %s" % (e.winerror if getattr(e, "winerror", None) else e.errno)


for k, f in (("read_refused", read), ("read_ok", read), ("write_ok", write), ("write_refused", write)):
    for path in spec.get(k, []):
        R[k][path] = f(path)
# registry keys under HKCU a task must not write (review r4 MJ2: Software\AppDataLow carries a Low label)
if spec.get("reg_write_refused"):
    import winreg
    R["reg_write_refused"] = {}
    for sub in spec["reg_write_refused"]:
        name = sub + "\\probe-%d" % os.getpid()
        try:
            winreg.CloseKey(winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, name, 0, winreg.KEY_WRITE))
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, name)
            R["reg_write_refused"][sub] = "WROTE"
        except OSError as e:
            R["reg_write_refused"][sub] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
# a child started with CREATE_BREAKAWAY_FROM_JOB (what libuv's detached spawn does): it may start (the turn's inner
# job allows it) but must stay in the jail's job, so ending the jail ends it (the test checks the pid afterwards)
if spec.get("breakaway_sleeper"):
    import subprocess
    try:
        c = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(120)"],
                             creationflags=0x01000000 | 0x08000000, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        R["breakaway_child"] = c.pid
    except OSError as e:
        R["breakaway_child"] = "refused %s" % getattr(e, "winerror", e)
# the person's other processes (here: the test that started this probe): their access lists name no restricting SID
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wintypes.HANDLE
R["process_refused"] = {}
for pid in spec.get("process_refused", []):
    h = k32.OpenProcess(0x0010 | 0x0400, False, int(pid))          # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
    if h:
        k32.CloseHandle(wintypes.HANDLE(h))
        R["process_refused"][str(pid)] = "OPENED"
    else:
        R["process_refused"][str(pid)] = "refused %d" % ctypes.get_last_error()
# Turtle's private pipes (W7: turtle-net's control pipe): a turn must get ACCESS DENIED (5), not just "not found"
R["pipe_refused"] = {}
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                            wintypes.DWORD, wintypes.HANDLE]
for name in spec.get("pipe_refused", []):
    for what, acc in (("rw", 0x80000000 | 0x40000000), ("r", 0x80000000)):
        h = k32.CreateFileW(name, acc, 0, None, 3, 0, None)
        if h and h != wintypes.HANDLE(-1).value:
            k32.CloseHandle(wintypes.HANDLE(h))
            R["pipe_refused"][f"{name} {what}"] = "OPENED"
        else:
            R["pipe_refused"][f"{name} {what}"] = "refused %d" % ctypes.get_last_error()
# network (net-lock measurement): TCP connects and name lookups from the turn
if spec.get("net_connect") or spec.get("dns"):
    import socket
    R["net_connect"], R["dns"] = {}, {}
    for host, port in spec.get("net_connect", []):
        try:
            c = socket.create_connection((host, int(port)), timeout=6)
            c.close()
            R["net_connect"][f"{host}:{port}"] = "CONNECTED"
        except OSError as e:
            R["net_connect"][f"{host}:{port}"] = "refused %s" % (getattr(e, "winerror", None) or e.errno or e)
    for name in spec.get("dns", []):
        try:
            R["dns"][name] = "RESOLVED %s" % socket.getaddrinfo(name, 443)[0][4][0]
        except OSError as e:
            R["dns"][name] = "refused %s" % (getattr(e, "winerror", None) or e.errno or e)
# the person's window station (screen, clipboard, window titles): closed to a turn
if spec.get("winsta_refused"):
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.OpenWindowStationW.restype = wintypes.HANDLE
    h = u.OpenWindowStationW(spec["winsta_refused"], False, 0x80000000 | 0x200)    # GENERIC_READ | READSCREEN
    R["winsta"] = "OPENED" if h else "refused %d" % ctypes.get_last_error()
    if h:
        u.CloseWindowStation(wintypes.HANDLE(h))
# programs with windows work on the turn's own desktop (user32 connects to its window station at the first call)
if spec.get("desktop"):
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.CreateWindowExW.restype = wintypes.HWND
    u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                    wintypes.HINSTANCE, ctypes.c_void_p]
    hw = u32.CreateWindowExW(0, "STATIC", "probe", 0, 0, 0, 10, 10, None, None, None, None)
    R["desktop"] = "ok" if hw else "failed %d" % ctypes.get_last_error()
    if hw:
        u32.DestroyWindow(hw)
# a child with ignored stdio (libuv opens NUL for it: the AppContainer's failure, run 52011859440)
if spec.get("child_nul"):
    import subprocess
    try:
        r = subprocess.run([sys.executable, "-I", "-S", "-c", "print('child ok')"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60)
        R["child_nul"] = r.stdout.strip() or "rc %d %s" % (r.returncode, r.stderr[-200:])
    except OSError as e:
        R["child_nul"] = "refused %s" % getattr(e, "winerror", e)
print(json.dumps(R))
