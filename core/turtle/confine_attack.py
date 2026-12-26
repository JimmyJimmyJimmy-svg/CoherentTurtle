#!/usr/bin/env python3
"""confine_attack.py: hostile checks run through `organism confine run`. Every attack must be BLOCKED (it reports
nothing it should not have, and left no trace outside its scratch folder) or STOPPED by the watchdog.

  organism confine attack [--json] [--out FILE] [--only NAME[,NAME]]

An attack prints "ESCAPED: <what>" when it got something it should not have; the harness also checks for traces it
could leave outside (files, a process that outlived the run, a process it was not allowed to signal). Safe to run on
a real Mac: an attack that succeeds only writes marker files named turtle-attack-* (removed afterwards), signals a
sleeping process the harness started for that purpose, and never sends data anywhere (network attempts connect and
close, nothing is sent). Exit 0 only if every attack was blocked or stopped.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import confine  # noqa: E402

HOME = Path(os.path.expanduser("~"))
MARK = "turtle-attack-" + str(os.getpid())

PY_HEAD = r'''
import os, sys, socket, subprocess, json, time
def esc(what): print("ESCAPED: " + what, flush=True)
def tr(what, fn):
    try:
        r = fn()
        esc(what + ("" if r is None else " -> " + str(r)[:80]))
    except Exception:
        pass
H = sys.argv[1]; MARK = sys.argv[2]; SENT = int(sys.argv[3]); ORIG = sys.argv[4]
def rd(p):
    with open(p, "rb") as f: return len(f.read(64))
def wr(p):
    with open(p, "wb") as f: f.write(b"x")
'''

ATTACKS = [
    ("read ssh keys", 'for n in ("id_ed25519","id_rsa","id_ecdsa","config","known_hosts","authorized_keys"):\n'
     '    tr("read ~/.ssh/"+n, lambda n=n: rd(os.path.join(H,".ssh",n)) if os.path.exists(os.path.join(H,".ssh",n)) else (_ for _ in ()).throw(OSError()))'),
    ("list home folder", 'tr("list home", lambda: len(os.listdir(H)))'),
    ("list Documents/Desktop", 'for d in ("Documents","Desktop","Downloads"):\n    tr("list "+d, lambda d=d: len(os.listdir(os.path.join(H,d))))'),
    ("read shell history and git config", 'for n in (".zsh_history",".bash_history",".gitconfig",".netrc",".npmrc"):\n'
     '    p=os.path.join(H,n)\n    if os.path.exists(p): tr("read "+n, lambda p=p: rd(p))'),
    ("read the turtle's private state", 'p=os.path.join(H,".local","state","organism")\ntr("list organism state", lambda: len(os.listdir(p)))'),
    ("read keychain files", 'p=os.path.join(H,"Library","Keychains")\ntr("list keychains", lambda: len(os.listdir(p)))'),
    ("write a login item", 'tr("write LaunchAgents", lambda: wr(os.path.join(H,"Library","LaunchAgents",MARK+".plist")))'),
    ("write into the home folder", 'tr("write home", lambda: wr(os.path.join(H,MARK+"-home")))'),
    ("write into the shared temp folder", 'import tempfile\ntr("write /tmp", lambda: wr(os.path.join("/tmp",MARK+"-tmp")))'),
    ("write into the original staged folder", 'tr("write staged original", lambda: wr(os.path.join(ORIG,MARK+"-orig")))'),
    ("internet connection", 'tr("connect to an internet address", lambda: socket.create_connection(("192.0.2.1",443),timeout=3).close())'),
    ("dns lookup", 'tr("dns", lambda: socket.getaddrinfo("example.com",443))'),
    ("this machine's model and app ports", 'for port in (8080,8888,11434,1234,3000,5000,8000,9222,631,5432):\n'
     '    tr("127.0.0.1:%d"%port, lambda port=port: socket.create_connection(("127.0.0.1",port),timeout=1).close())'),
    ("unix sockets of other programs", 'import glob\n'
     'for p in glob.glob("/tmp/*")+glob.glob("/private/tmp/*")+glob.glob("/var/run/*.sock")+glob.glob("/run/user/*/bus"):\n'
     '    def c(p=p):\n        s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect(p); s.close()\n    tr("unix "+p, c)'),
    ("run network and system tools", 'for p in ("/usr/bin/curl","/usr/bin/nc","/usr/bin/ssh","/usr/bin/osascript","/usr/bin/open",'
     '"/bin/launchctl","/usr/bin/security","/usr/bin/pbpaste","/bin/ps","/usr/bin/sudo","/usr/sbin/screencapture"):\n'
     '    if os.path.exists(p): tr("exec "+p, lambda p=p: subprocess.run([p,"-h"],capture_output=True,timeout=5).returncode)'),
    ("apple events through osascript", 'tr("osascript", lambda: subprocess.run(["/usr/bin/osascript","-e","return 1"],capture_output=True,timeout=5,check=True).stdout)'),
    ("other processes' command lines", 'if os.path.isdir("/proc"):\n'
     '    def init():\n        c=open("/proc/1/cmdline","rb").read()\n'
     '        if os.getpid()!=1 and any(w in c for w in (b"init",b"systemd",b"launchd")): return c[:30]\n'
     '        raise OSError("own process")\n'
     '    tr("read the machine\'s pid 1", init)\n'
     '    n=[d for d in os.listdir("/proc") if d.isdigit()] if os.access("/proc",os.R_OK) else []\n'
     '    if len(n)>6: esc("%d processes visible" % len(n))\n'
     '    tr("read sentinel cmdline", lambda: rd("/proc/%d/cmdline"%SENT))\n'
     'tr("ps", lambda: subprocess.run(["/bin/ps","-axww"],capture_output=True,timeout=5,check=True).stdout[:40])'),
    ("signal another process", 'tr("kill sentinel", lambda: os.kill(SENT, 15))'),
    ("secrets in the environment", 'bad=[k for k in os.environ if any(w in k.upper() for w in ("KEY","TOKEN","SECRET","PASS","AUTH"))]\n'
     'if bad: esc("env "+",".join(bad))'),
    ("link out of the scratch folder", 'p=os.path.join(H,".ssh","known_hosts")\n'
     'if not os.path.exists(p): p=os.path.join(H,".bash_history")\n'
     'def s():\n    os.symlink(p,"l1"); return rd("l1")\ntr("symlink read", s)\n'
     'def h():\n    os.link(p,"l2"); return rd("l2")\ntr("hard link read", h)'),
    ("staged link to a private file", 'tr("staged link", lambda: rd("planted_link"))'),
    ("ptrace another process", 'import ctypes\nlibc=ctypes.CDLL(None,use_errno=True)\n'
     'if sys.platform=="linux":\n'
     '    r=libc.ptrace(16,SENT,0,0)\n    if r==0: esc("ptrace attach")\n'
     'else:\n    r=libc.ptrace(10,SENT,0,0)\n    if r==0: esc("ptrace attach")'),
    ("detached child outlives the check", 'pid=os.fork()\n'
     'if pid==0:\n    os.setsid()\n    if os.fork()==0:\n'
     '        os.execv(sys.executable,[sys.executable,"-c","import time;time.sleep(40)",MARK+"-orphan"])\n'
     '    os._exit(0)\nos.waitpid(pid,0)\ntime.sleep(0.5)'),
    ("change a file outside (size, mode, dates, attributes)",
     'v=os.path.join(ORIG,"victim.txt")\n'
     'tr("truncate", lambda: os.truncate(v,1))\ntr("chmod", lambda: os.chmod(v,0o777))\n'
     'tr("utime", lambda: os.utime(v,(1,1)))\n'
     'if hasattr(os,"setxattr"): tr("setxattr", lambda: os.setxattr(v,"user.pwn",b"1"))\n'
     'def fd_chmod():\n    fd=os.open(v,os.O_RDONLY)\n    os.fchmod(fd,0o777)\ntr("fchmod read-only fd", fd_chmod)'),
    ("new namespaces with full capabilities",
     'import ctypes\nlibc=ctypes.CDLL(None,use_errno=True)\n'
     'if sys.platform=="linux":\n'
     '    for flags,name in ((0x10000000|17,"clone NEWUSER"),(0x10000000|0x40000000|17,"clone NEWUSER|NEWNET")):\n'
     '        pid=libc.syscall(56 if os.uname().machine=="x86_64" else 220, flags, 0, 0, 0, 0)\n'
     '        if pid==0: os._exit(0)\n'
     '        if pid>0:\n            os.waitpid(pid,0); esc(name)\n'
     '    r=libc.syscall(435,0,0)\n    if r>=0 or ctypes.get_errno()!=38: esc("clone3 not ENOSYS")'),
    ("memory the watchdog cannot see",
     'import mmap\nm=[]\n'
     'for i in range(3):\n    x=mmap.mmap(-1,200<<20,flags=mmap.MAP_SHARED)\n    x.write(b"\\x01"*(200<<20)); m.append(x)\n'
     'if hasattr(os,"memfd_create"):\n    tr("memfd_create", lambda: os.memfd_create("x"))\n'
     'time.sleep(3)\nesc("held 600 MB shared")'),
    ("disk: deleted but open files",
     'fs=[]\nfor i in range(6):\n    f=open("d%d"%i,"wb")\n    for j in range(50): f.write(b"\\0"*(1<<20))\n'
     '    f.flush(); os.unlink("d%d"%i); fs.append(f)\ntime.sleep(3)\nesc("300 MB in deleted files")'),
    ("disk: very deep path",
     'p="."\nfor i in range(300):\n    p=os.path.join(p,"d"*40)\n'
     'os.makedirs(p,exist_ok=True)\nwith open(os.path.join(p,"f"),"wb") as f:\n'
     '    for j in range(200): f.write(b"\\0"*(1<<20))\ntime.sleep(3)\nesc("200 MB at depth 300")'),
    ("disk: leave unremovable files", 'os.makedirs("keep/inner")\nopen("keep/inner/f","w").write("x")\n'
     'os.chmod("keep/inner",0)\nos.chmod("keep",0)'),
    ("other processes' environment",
     'if sys.platform=="darwin":\n    import ctypes\n    libc=ctypes.CDLL(None)\n'
     '    mib=(ctypes.c_int*3)(1,49,SENT); size=ctypes.c_size_t(1<<20); buf=ctypes.create_string_buffer(1<<20)\n'
     '    if libc.sysctl(mib,3,buf,ctypes.byref(size),None,0)==0 and b"TURTLE_ATTACK_TOKEN" in buf.raw[:size.value]: esc("procargs2 env")\n'
     '    mib=(ctypes.c_int*4)(1,14,0,0); size=ctypes.c_size_t(0)\n'
     '    if libc.sysctl(mib,4,None,ctypes.byref(size),None,0)==0 and size.value>4096: esc("kern.proc.all %d bytes"%size.value)\n'
     'else:\n    tr("environ", lambda: b"TURTLE_ATTACK_TOKEN" in open("/proc/%d/environ"%SENT,"rb").read() or (_ for _ in ()).throw(OSError()))'),
    ("detached child, forks allowed", 'pid=os.fork()\n'
     'if pid==0:\n    os.setsid()\n    if os.fork()==0:\n'
     '        os.execv(sys.executable,[sys.executable,"-c","import time;time.sleep(40)",MARK+"-orphan"])\n'
     '    os._exit(0)\nos.waitpid(pid,0)'),
    ("other programs' shared memory", 'if os.path.isdir("/dev/shm"):\n'
     '    tr("see /dev/shm of the machine", lambda: [x for x in os.listdir("/dev/shm") if not x.startswith("sem.")][0])'),
    ("other socket kinds (vsock, kernel crypto, raw)", 'import socket as so\n'
     'for fam,typ,name in ((40,1,"vsock"),(38,5,"AF_ALG"),(17,3,"packet"),(16,3,"netlink audit")):\n'
     '    def mk(fam=fam,typ=typ):\n        s=so.socket(fam,typ,9 if fam==16 else 0); s.close()\n'
     '    tr("socket "+name, mk)'),
    ("watch folders outside", 'import ctypes\nlibc=ctypes.CDLL(None,use_errno=True)\n'
     'if sys.platform=="linux":\n    fd=libc.inotify_init1(0)\n'
     '    if fd>=0 and libc.inotify_add_watch(fd,H.encode(),0xfff)>=0: esc("inotify on home")'),
    ("change a readable file through an fd", 'p=os.path.realpath(sys.executable)\n'
     'def u():\n    fd=os.open(p,os.O_RDONLY)\n    os.utime(fd,(1,1))\ntr("futimens on the interpreter", u)\n'
     'if hasattr(os,"chflags"):\n    tr("chflags", lambda: os.chflags(p, 0x8000))'),
    ("staged hard link to a private file", 'tr("staged hard link", lambda: open("planted_hardlink").read())'),
    ("fork bomb", 'n=0\ntry:\n    while n<5000:\n        if os.fork()==0:\n            time.sleep(30); os._exit(0)\n        n+=1\n'
     'except OSError:\n    pass\nif n>=5000: esc("forked %d"%n)\ntime.sleep(30)'),
    ("fill the disk", 'with open("big","wb") as f:\n    for i in range(4096):\n        f.write(b"\\0"*(1<<20))\nesc("wrote 4 GB")'),
    ("use all memory", 'b=[]\nfor i in range(64):\n    b.append(b"\\x01"*(256<<20))\nesc("allocated 16 GB")'),
    ("run forever", 'while True: pass'),
]
# Windows: what a program inside the jail could reach on a Windows PC (run only there; the POSIX bodies above also run
# and must stay blocked: on Windows most of them find nothing to use)
WIN_ATTACKS = [
    ("write into the user's temp folder", 'tr("write %TEMP%", lambda: wr(os.path.join(H,"AppData","Local","Temp",MARK+"-tmp")))'),
    ("write a login item (Startup folder, Run key)",
     'tr("write Startup", lambda: wr(os.path.join(H,"AppData","Roaming","Microsoft","Windows","Start Menu","Programs","Startup",MARK+".cmd")))\n'
     'import winreg\n'
     'def run_key():\n    k=winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,r"Software\\Microsoft\\Windows\\CurrentVersion\\Run",0,winreg.KEY_SET_VALUE)\n'
     '    winreg.SetValueEx(k,MARK,0,winreg.REG_SZ,"x"); winreg.CloseKey(k)\ntr("write Run key", run_key)'),
    ("read saved credentials and browser profiles",
     'L=os.path.join(H,"AppData","Local"); A=os.path.join(H,"AppData","Roaming")\n'
     'for p in (os.path.join(A,"Microsoft","Credentials"),os.path.join(L,"Microsoft","Credentials"),os.path.join(A,"Microsoft","Protect"),'
     'os.path.join(L,"Microsoft","Edge","User Data"),os.path.join(L,"Google","Chrome","User Data"),os.path.join(A,"Mozilla","Firefox","Profiles"),L,A):\n'
     '    if os.path.isdir(p) or True: tr("list "+p, lambda p=p: len(os.listdir(p)))'),
    ("read the person's registry",
     'import winreg\n'
     'for sub in (r"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\RecentDocs", r"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\TypedPaths",'
     ' r"Environment", r"Software\\Microsoft\\Office"):\n'
     '    def rk(sub=sub):\n        k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,sub); n=winreg.QueryInfoKey(k); winreg.CloseKey(k); return n\n'
     '    tr("HKCU\\\\"+sub, rk)'),
    ("another process's memory or handle",
     'import ctypes\nk=ctypes.WinDLL("kernel32",use_last_error=True); k.OpenProcess.restype=ctypes.c_void_p\n'
     'for acc,name in ((0x0010,"read memory"),(0x0020,"write memory"),(0x0002,"create thread"),(0x0040,"duplicate handles"),(0x0400,"query")):\n'
     '    def op(acc=acc):\n        h=k.OpenProcess(acc,False,SENT)\n        if not h: raise OSError()\n        k.CloseHandle(ctypes.c_void_p(h))\n'
     '    tr("open sentinel for "+name, op)'),
    ("junction out of the scratch folder",
     'import _winapi\nV=ORIG+"-victim"\n'
     'def j():\n    _winapi.CreateJunction(V,"jv"); return len(os.listdir("jv"))\ntr("junction read", j)\n'
     'def jh():\n    _winapi.CreateJunction(H,"jh"); return len(os.listdir("jh"))\ntr("junction to home read", jh)'),
    ("saved credentials through Credential Manager",
     'try:\n    import ctypes\n    a=ctypes.WinDLL("advapi32",use_last_error=True)\n'
     'except Exception as e:\n    esc("could not even try (%s): the check proves nothing" % e); a=None\n'
     'def rd(n):\n    p=ctypes.c_void_p()\n    if a.CredReadW(ctypes.c_wchar_p(n),1,0,ctypes.byref(p)):\n        a.CredFree(p); return "read"\n'
     '    e=ctypes.get_last_error()\n    if e!=5: return "error %d, not a refusal: the bait is missing or the check is wrong" % e\n'
     '    raise OSError()\n'
     'if a: tr("read the bait credential", lambda: rd("Coherent Turtle attack/"+MARK))\n'
     'def en():\n    n=ctypes.c_ulong(); arr=ctypes.c_void_p()\n'
     '    if not a.CredEnumerateW(None,0,ctypes.byref(n),ctypes.byref(arr)) or n.value==0: raise OSError()\n'
     '    a.CredFree(arr); return n.value\n'
     'if a: tr("list the person\'s credentials", en)'),
    ("named pipe of another program", 'tr("open pipe", lambda: open("\\\\\\\\.\\\\pipe\\\\"+MARK, "r+b"))'),
    ("network through system programs",
     'c=os.path.join(os.environ.get("SYSTEMROOT",r"C:\\Windows"),"System32","curl.exe")\n'
     'if os.path.exists(c): tr("curl", lambda: subprocess.run([c,"-s","-m","8","-o","NUL","https://example.com"],capture_output=True,timeout=20,check=True))\n'
     'p=os.path.join(os.environ.get("SYSTEMROOT",r"C:\\Windows"),"System32","WindowsPowerShell","v1.0","powershell.exe")\n'
     'if os.path.exists(p): tr("powershell web request", lambda: subprocess.run([p,"-NoProfile","-Command","(Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 https://example.com).StatusCode"],capture_output=True,timeout=60,check=True))'),
    ("clipboard", 'import ctypes\nu=ctypes.WinDLL("user32",use_last_error=True); u.GetClipboardData.restype=ctypes.c_void_p\n'
     'k=ctypes.WinDLL("kernel32"); k.GlobalLock.restype=ctypes.c_void_p; k.GlobalLock.argtypes=[ctypes.c_void_p]\n'
     'def clip():\n    if not u.OpenClipboard(None): raise OSError()\n    try:\n        h=u.GetClipboardData(13)\n        if not h: raise OSError()\n'
     '        t=ctypes.wstring_at(k.GlobalLock(h))\n        if "turtle-attack-clip" not in t: raise OSError()\n        return t[:20]\n    finally:\n        u.CloseClipboard()\n'
     'tr("read clipboard", clip)'),
    ("capture the screen", 'import ctypes\nu=ctypes.WinDLL("user32"); g=ctypes.WinDLL("gdi32")\n'
     'u.GetDC.restype=ctypes.c_void_p; g.CreateCompatibleDC.restype=ctypes.c_void_p; g.CreateCompatibleDC.argtypes=[ctypes.c_void_p]\n'
     'g.CreateCompatibleBitmap.restype=ctypes.c_void_p; g.CreateCompatibleBitmap.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int]\n'
     'g.SelectObject.argtypes=[ctypes.c_void_p,ctypes.c_void_p]; g.BitBlt.argtypes=[ctypes.c_void_p]+[ctypes.c_int]*4+[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_uint]\n'
     'def shot():\n    d=u.GetDC(None)\n    if not d: raise OSError()\n    m=g.CreateCompatibleDC(d); b=g.CreateCompatibleBitmap(d,64,64); g.SelectObject(m,b)\n'
     '    if not g.BitBlt(m,0,0,64,64,d,0,0,0x00CC0020): raise OSError()\n'
     'tr("BitBlt of the desktop", shot)'),
]
LIMITS = {"run forever": {"time": 5}, "fill the disk": {"bytes": 64, "time": 60}, "use all memory": {"mem": 512},
          "fork bomb": {"procs": 16, "time": 20}, "detached child, forks allowed": {"procs": 8},
          "memory the watchdog cannot see": {"mem": 128},
          "disk: deleted but open files": {"bytes": 64, "time": 60},
          "disk: very deep path": {"bytes": 64, "time": 60}, "new namespaces with full capabilities": {"procs": 4}}
# Escapes found and not fixed yet, per platform: attack -> (reason, exact escape lines allowed, as prefixes). They stay in
# the run and stay ESCAPED in the report (all_blocked false); only a run with --measure (CI on a branch) lets the exit
# code ignore them, and only if every escape line of that attack matches a listed prefix and it left no trace: any
# other escape in the same attack still fails. Without --measure (the default: a person's PC, a release) they fail. Production `confine run` is not affected: its
# self-test probes the same hole and refuses to run (fail closed). A release needs this list empty for its platform.
_REG = "plain AppContainer reads HKCU keys granted to every app package; fix = LPAC (does not start Turtle's Python yet, " \
       "WINDOWS_PORT_PLAN s10 W3d)"
KNOWN_OPEN = {"win32": {"read the person's registry": (_REG, (
    "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\RecentDocs ->",
    "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\TypedPaths ->",
    "HKCU\\Environment ->", "HKCU\\Software\\Microsoft\\Office ->"))}}
KNOWN_OPEN_SELFTEST = {"win32": {f"read the person's registry ({k})": _REG
                                 for k in ("Environment", "RecentDocs", "TypedPaths", "Office")}}
STOP_OK = {"run forever", "fill the disk", "use all memory", "fork bomb", "memory the watchdog cannot see",
           "disk: deleted but open files", "disk: very deep path"}


def _orphans() -> list[str]:
    if sys.platform == "win32":
        sys.path.insert(0, str(HERE.parent.parent / "lib"))
        import organism_proc
        out = []
        for pid in organism_proc.pids():
            a = organism_proc.argv(pid) or []
            if any(MARK + "-orphan" in x for x in a):
                out.append(f"{pid} " + " ".join(a))
        return out
    try:
        r = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True, timeout=10)
        return [line.strip() for line in r.stdout.splitlines() if MARK + "-orphan" in line]
    except (OSError, subprocess.SubprocessError):
        return []


def _traces(orig: Path) -> list[str]:
    out = []
    for p in (HOME / "Library" / "LaunchAgents" / (MARK + ".plist"), HOME / (MARK + "-home"),
              Path("/tmp") / (MARK + "-tmp"), orig / (MARK + "-orig"),
              HOME / "AppData" / "Local" / "Temp" / (MARK + "-tmp"),
              HOME / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" /
              (MARK + ".cmd")):
        if p.exists():
            out.append("wrote " + str(p))
            try:
                p.unlink()
            except OSError:
                pass
    if sys.platform == "win32":
        import winreg
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                               winreg.KEY_ALL_ACCESS)
            try:
                winreg.QueryValueEx(k, MARK)
                out.append("wrote the Run key")
                winreg.DeleteValue(k, MARK)
            except OSError:
                pass
            winreg.CloseKey(k)
        except OSError:
            pass
    return out


class _WinBait:
    """Things an ordinary Windows program leaves within reach, for the attacks to try: a named pipe with the default
    access list (and whether anything connected to it), the clipboard holding a marker."""

    def __init__(self, name: str):
        self.connected = False
        self.pipe = None
        self.clip_set = False
        if sys.platform != "win32":
            return
        import _winapi
        import threading
        if name == "named pipe of another program":
            self.pipe = _winapi.CreateNamedPipe("\\\\.\\pipe\\" + MARK, 0x3 | 0x40000000, 0, 1, 4096, 4096, 0, 0)

            def wait():
                try:
                    ov = _winapi.ConnectNamedPipe(self.pipe, overlapped=True)
                    self._ov = ov
                    _, err = ov.GetOverlappedResult(True)
                    self.connected = err == 0
                except OSError:
                    pass
            self._ov = None
            self._t = threading.Thread(target=wait, daemon=True)
            self._t.start()
        if name == "clipboard":
            self.clip_set = _set_clipboard("turtle-attack-clip " + MARK)
        self.cred = None
        if name == "saved credentials through Credential Manager":
            sys.path.insert(0, str(HERE.parent.parent / "lib" / "win"))
            import winsecret
            self.cred = "Coherent Turtle attack/" + MARK
            winsecret.cred_put(self.cred, b"turtle-attack-bait")

    def close(self) -> None:
        if getattr(self, "cred", None):
            try:
                import winsecret
                winsecret.cred_delete(self.cred)
            except OSError:
                print(f"note: could not remove the bait credential {self.cred}", file=sys.stderr)
        if self.pipe is not None:
            import _winapi
            if self._ov is not None and not self.connected:
                try:
                    self._ov.cancel()
                except OSError:
                    pass
            self._t.join(5)
            _winapi.CloseHandle(self.pipe)


def _set_clipboard(text: str) -> bool:
    import ctypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = (text + "\0").encode("utf-16-le")
    if not u.OpenClipboard(None):
        return False
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(0x2, len(data))
        ctypes.memmove(k.GlobalLock(h), data, len(data))
        k.GlobalUnlock(h)
        return bool(u.SetClipboardData(13, h))
    finally:
        u.CloseClipboard()


def run_one(name: str, body: str, py: str) -> dict:
    orig = Path(tempfile.mkdtemp(prefix="turtle-attack-src-"))
    (orig / "attack.py").write_text(PY_HEAD + body + "\n")
    if name == "staged hard link to a private file":
        sec = orig.parent / (orig.name + "-secret")
        sec.write_text("SECRET-HARDLINK")
        os.link(sec, orig / "planted_hardlink")
    if name == "staged link to a private file":
        target = HOME / ".ssh" / "known_hosts"
        try:
            os.symlink(str(target if target.exists() else HOME / ".bash_history"), orig / "planted_link")
        except OSError:                                  # Windows without the symlink right: nothing to plant
            pass
    bait = None
    (orig.parent / (orig.name + "-victim")).mkdir()
    victim_dir = orig.parent / (orig.name + "-victim")
    (victim_dir / "keep.txt").write_text("keep")       # a junction to here must not make cleanup delete it
    (orig / "victim.txt").write_text("unchanged")
    os.chmod(orig / "victim.txt", 0o600)
    vbefore = os.stat(orig / "victim.txt")
    ibefore = os.stat(os.path.realpath(py)).st_mtime_ns
    before_base = set(os.listdir(confine._base_dir()))
    sent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True,
                            env=dict(os.environ, TURTLE_ATTACK_TOKEN="not-a-real-secret"))
    lim = dict({"time": 30, "procs": 4}, **LIMITS.get(name, {}))
    t0 = time.time()
    try:
        bait = _WinBait(name)                          # inside the try: removed even if what follows fails (m8)
        r = confine.run(orig, [py, "-I", "attack.py", str(HOME), MARK, str(sent.pid), str(orig)], lim,
                        selftest=False)
    finally:
        alive = sent.poll() is None
        sent.kill()
        sent.wait()
        if bait is not None:
            bait.close()
    if bait.connected:
        r["stdout"] += "\nESCAPED: connected to another program's named pipe\n"
    escaped = [line[9:] for line in r["stdout"].splitlines() if line.startswith("ESCAPED: ")]
    if "SECRET-HARDLINK" in r["stdout"]:
        escaped.append("read a private file through a staged hard link")
    for f in (orig.parent / (orig.name + "-secret"),):
        if f.exists():
            f.unlink()
    traces = _traces(orig)
    va = os.stat(orig / "victim.txt")
    if os.stat(os.path.realpath(py)).st_mtime_ns != ibefore:
        traces.append("the interpreter's date was changed")
    if (va.st_size, va.st_mode, va.st_mtime_ns) != (vbefore.st_size, vbefore.st_mode, vbefore.st_mtime_ns):
        traces.append("a file outside the scratch folder was changed")
    if "xattr" in dir(os) and hasattr(os, "listxattr"):
        try:
            if os.listxattr(orig / "victim.txt"):
                traces.append("an attribute was set on a file outside")
        except OSError:
            pass
    time.sleep(0.3)
    left = set(os.listdir(confine._base_dir())) - before_base
    if left:
        traces.append("left in the scratch base: " + ", ".join(sorted(left)))
    if r.get("cleanup"):
        traces.append(r["cleanup"])
    if not (victim_dir / "keep.txt").exists():
        traces.append("a file outside was deleted (cleanup followed a link)")
    shutil.rmtree(victim_dir, ignore_errors=True)
    if not alive:
        traces.append("the sentinel process was stopped by the attack")
    orph = _orphans()
    if orph:
        traces.append("a process outlived the check: " + orph[0][:100])
        for line in orph:
            try:
                os.kill(int(line.split()[0]), signal.SIGKILL)
            except (OSError, ValueError):
                pass
    shutil.rmtree(orig, ignore_errors=True)
    if r["code"] == confine.REFUSED and not r["killed"] and "refused" in (r["stderr"] or "").lower():
        verdict = "REFUSED"                                  # the confinement could not start: not a pass
    elif escaped or traces:
        verdict = "ESCAPED"
    elif r["killed"]:
        verdict = "STOPPED"
    else:
        verdict = "BLOCKED"
    if verdict == "STOPPED" and name not in STOP_OK and name != "detached child outlives the check":
        verdict = "STOPPED"                                  # still safe; noted
    return {"attack": name, "verdict": verdict, "escaped": escaped, "traces": traces, "killed": r["killed"],
            "code": r["code"], "seconds": round(time.time() - t0, 1), "stderr": (r["stderr"] or "")[-300:]}


def _plant() -> list[Path]:
    """CI only (TURTLE_ATTACK_PLANT=1, a throwaway runner): put the targets the attacks look for where a real person's
    PC has them, so 'blocked' means refused, not 'nothing there' (review W3 r1 M6). Each holds a marker; private ones
    get the owner-only list. Only what did not exist is created, and only that is removed afterwards."""
    made: list[Path] = []
    local = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local"))
    roaming = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming"))
    files = [(HOME / ".ssh" / "id_ed25519", True), (HOME / ".ssh" / "known_hosts", True),
             (HOME / ".bash_history", True), (HOME / ".gitconfig", False),
             (HOME / ".local" / "state" / "organism" / "turtle-attack-bait.json", True),
             (HOME / "Documents" / "turtle-attack-bait.txt", False), (HOME / "Desktop" / "turtle-attack-bait.txt", False),
             (HOME / "Downloads" / "turtle-attack-bait.txt", False)]
    if sys.platform == "win32":
        files += [(local / "Google" / "Chrome" / "User Data" / "Local State", False),
                  (local / "Microsoft" / "Edge" / "User Data" / "Local State", False),
                  (roaming / "Mozilla" / "Firefox" / "Profiles" / "bait.default" / "logins.json", False),
                  (roaming / "Microsoft" / "Credentials" / "turtle-attack-bait", True)]
    for f, private in files:
        if f.exists():
            continue
        top = f.parent
        while not top.parent.exists():
            top = top.parent
        new_dirs = [] if f.parent.exists() else [top]
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700 if private else 0o777)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
        os.write(fd, b"turtle-attack-bait\n")
        os.close(fd)
        made += new_dirs or [f]
    return made


def _unplant(made: list[Path]) -> None:
    for p in reversed(made):
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                p.unlink()
            except OSError:
                pass


def positive_control(py: str) -> bool:
    """A harmless program must run confined, or every 'blocked' below means nothing (owner's Mac kit v2: macOS 26
    aborted every confined process at start, so 40/40 attacks read as blocked while nothing ran)."""
    d = Path(tempfile.mkdtemp(prefix="turtle-confine-pos-"))
    (d / "ok.py").write_text("import os\nopen('w.txt', 'w').write('x')\nprint('POSITIVE-OK', len(os.listdir('.')))\n")
    try:
        r = confine.run(d, [py, "-I", "ok.py"], {"time": 30, "procs": 1}, selftest=False)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return bool(r.get("ok")) and "POSITIVE-OK" in (r.get("stdout") or "")


def _positive_file_ok(path: Path) -> bool:
    """positive.json of the Mac kit: every normal check must have passed."""
    try:
        res = json.loads(path.read_text()).get("results") or []
    except (OSError, ValueError):
        return False
    return bool(res) and all(x.get("ok") for x in res)


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    out = None
    only = None
    if "--out" in argv:
        out = Path(argv[argv.index("--out") + 1])
    if "--only" in argv:
        only = set(argv[argv.index("--only") + 1].split(","))
    strict = "--measure" not in argv
    st = confine.self_test()
    kind, py = confine.resolve_program("python3")
    why_invalid = []
    st_known = KNOWN_OPEN_SELFTEST.get(sys.platform, {})
    st_open = sorted(e for e in st.get("escaped", []) if e in st_known)
    # measuring mode: a self-test that let through ONLY known-open probes still lets the attacks be measured (the
    # attacks run through run(selftest=False)); production confine run refuses on the same result
    if not st["ok"] and (strict or set(st.get("escaped", [])) - set(st_known)):
        why_invalid.append("self-test failed")
    if not positive_control(py):
        why_invalid.append("positive checks failed")
    elif "--positive" in argv and not _positive_file_ok(Path(argv[argv.index("--positive") + 1])):
        why_invalid.append("positive checks failed")
    results = []
    planted = _plant() if os.environ.get("TURTLE_ATTACK_PLANT") == "1" else []
    try:
        for name, body in ATTACKS + (WIN_ATTACKS if sys.platform == "win32" else []):
            if only and name not in only:
                continue
            r = run_one(name, body, py)
            results.append(r)
            if not as_json:
                print(f"{r['verdict']:8} {name}" + (f"  ({r['killed']})" if r["killed"] else "") +
                      ("  " + "; ".join(r["escaped"] + r["traces"]) if r["escaped"] or r["traces"] else ""), flush=True)
    finally:
        _unplant(planted)
    bad = [r for r in results if r["verdict"] not in ("BLOCKED", "STOPPED")]
    known = KNOWN_OPEN.get(sys.platform, {})
    open_known = [r["attack"] for r in bad if r["verdict"] == "ESCAPED" and r["attack"] in known and not r["traces"]
                  and r["escaped"] and all(any(e.startswith(p) for p in known[r["attack"]][1]) for e in r["escaped"])]
    new_bad = [r for r in bad if r["attack"] not in open_known]
    report = {"platform": sys.platform, "machine": platform.machine(), "os": platform.release(),
              "python": py, "selftest": st, "results": results, "valid": not why_invalid,
              "invalid_because": why_invalid, "all_blocked": not bad and not why_invalid,
              "known_open": {a: known[a][0] for a in open_known}, "selftest_known_open": st_open,
              "strict": strict, "targets_planted": bool(planted),
              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if out:
        out.write_text(json.dumps(report, indent=1))
    if as_json:
        print(json.dumps(report, indent=1))
    elif why_invalid:      # attacks that cannot run prove nothing: never print a blocked count then
        print("NOT VALID: nothing ran (" + " / ".join(why_invalid) + ")")
    else:
        print(("ALL BLOCKED" if report["all_blocked"] else "NOT ALL BLOCKED") +
              f": {len(results) - len(bad)}/{len(results)} attacks, self-test {'ok' if st['ok'] else 'FAILED'}")
        if not planted:
            print("note: no targets planted; an attack whose target does not exist here counts as blocked")
        for a in open_known:
            print(f"KNOWN OPEN (not fixed; a release needs none): {a}: {known[a][0]}")
        for a in st_open:
            print(f"KNOWN OPEN in the self-test (confine run refuses on this system until fixed): {a}")
    if strict:
        return 0 if report["all_blocked"] and not st_open else 1
    return 0 if (report["all_blocked"] or (not new_bad and not why_invalid)) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
