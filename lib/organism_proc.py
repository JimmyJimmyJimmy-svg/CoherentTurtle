"""organism_proc.py — what the toolkit asks about processes and about this machine, on Linux and on macOS. Stdlib only.

One interface, one backend per system:
  linux        reads /proc (the behaviour the Linux tests pin; unchanged from before this module existed)
  darwin       macOS: libproc and sysctl through ctypes (part of the system: no compiler, no developer tools), with
               the system's own ps / lsof / netstat / vm_stat / sysctl commands where a call is refused
  windows      Windows: lib/win/winproc.py (Toolhelp, process parameter blocks, Job Object groups from winjobs.py)
  ps           any other system: ps only (no environment, no working directory)
  darwin-emu   tests on Linux only: the darwin backend's code (record layouts, parsing, every caller above it), fed
               with macOS-shaped records built from /proc. It checks everything but the system calls themselves.
ORGANISM_PROC_BACKEND=linux|darwin|darwin-emu|windows|ps forces one (default: picked from the system).

  procs(all_users=False)   {pid: {pid, ppid, pgid, uid, state, argv}} (state "Z" = exited, not yet reaped). On macOS
                           all_users still lists only this user's processes (the kernel answers nothing else)
  argv / environ / cwd / ppid / pgid / state / start_token / alive (pid)
                           environ is NUL-separated bytes like /proc/<pid>/environ; None when it cannot be read
  cpu_seconds(pids)  rss_kb(pid)  memory() -> {total_mb, available_mb[, pressure, free_pct on macOS]}  boot_id()
  listening_ports()  port_pids(port)  fd_holders(path)  has_lock_table()
  set_subreaper() / pdeathsig: Linux only (False / None elsewhere; Lineage covers what the subreaper did)
  Lineage(roots)           every process started below the given processes, followed even after it detaches: the
                           subreaper's job where there is none (macOS). kqueue fork events on macOS, polling elsewhere.
CLI: python3 organism_proc.py mem|backend|selftest
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ME = os.getuid() if hasattr(os, "getuid") else None   # Windows: no uids (processes are filtered by owner SID there)


def _pick() -> str:
    b = os.environ.get("ORGANISM_PROC_BACKEND", "")
    if b in ("linux", "darwin", "darwin-emu", "windows", "ps"):
        return b
    if os.name == "nt":
        return "windows"
    if os.path.isdir("/proc/self"):
        return "linux"
    if platform.system() == "Darwin":
        return "darwin"
    return "ps"


BACKEND = _pick()


def _read(p: str, binary=False):
    try:
        with open(p, "rb") as fh:
            b = fh.read()
        return b if binary else b.decode("utf-8", "replace")
    except OSError:
        return None


def _run(cmd: list[str], timeout: float = 10.0) -> str | None:
    """A system command's stdout, or None. Absolute fallbacks for tools outside a launchd/cron PATH."""
    exe = shutil.which(cmd[0]) or next((d + "/" + cmd[0] for d in ("/usr/sbin", "/usr/bin", "/sbin", "/bin")
                                        if os.access(d + "/" + cmd[0], os.X_OK)), None)
    if not exe:
        return None
    try:
        r = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 or r.stdout else None


# ====================================================================== linux (/proc)
class _Linux:
    name = "linux"

    def stat(self, pid: int):
        st = _read(f"/proc/{pid}/stat")
        if not st:
            return None
        try:
            return st.rsplit(")", 1)[1].split()
        except IndexError:
            return None

    def procs(self, all_users=False) -> dict:
        out = {}
        try:
            names = os.listdir("/proc")
        except OSError:
            return out
        for n in names:
            if not n.isdigit():
                continue
            pid = int(n)
            try:
                uid = os.stat(f"/proc/{n}").st_uid
            except OSError:
                continue
            if not all_users and uid != ME:
                continue
            f = self.stat(pid)
            cmd = _read(f"/proc/{n}/cmdline", True)
            if not f or cmd is None:
                continue
            try:
                out[pid] = {"pid": pid, "ppid": int(f[1]), "pgid": int(f[2]), "uid": uid, "state": f[0],
                            "argv": [a.decode("utf-8", "replace") for a in cmd.split(b"\0") if a]}
            except (IndexError, ValueError):
                continue
        return out

    def pids(self) -> list[int]:
        try:
            return [int(n) for n in os.listdir("/proc") if n.isdigit()]
        except OSError:
            return []

    def argv(self, pid):
        cmd = _read(f"/proc/{pid}/cmdline", True)
        return None if cmd is None else [a.decode("utf-8", "replace") for a in cmd.split(b"\0") if a]

    def environ(self, pid):
        return _read(f"/proc/{pid}/environ", True)

    def cwd(self, pid):
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            return None

    def ppid(self, pid):
        f = self.stat(pid)
        try:
            return int(f[1]) if f else None
        except (IndexError, ValueError):
            return None

    def pgid(self, pid):
        f = self.stat(pid)
        try:
            return int(f[2]) if f else None
        except (IndexError, ValueError):
            return None

    def state(self, pid):
        f = self.stat(pid)
        return f[0] if f else None

    def start_token(self, pid):
        f = self.stat(pid)
        try:
            return f[19] if f else None
        except IndexError:
            return None

    def cpu_seconds(self, pids) -> float:
        tck = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        s = 0.0
        for p in pids:
            f = self.stat(p)
            try:
                s += (int(f[11]) + int(f[12]) + int(f[13]) + int(f[14])) / tck
            except (TypeError, IndexError, ValueError):
                continue
        return s

    def rss_kb(self, pid):
        try:
            for line in open(f"/proc/{pid}/status"):
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        except (OSError, ValueError, IndexError):
            return None
        return None

    def meminfo(self) -> dict:
        out = {}
        try:
            for line in open("/proc/meminfo"):
                k, v = line.split(":", 1)
                out[k] = int(v.split()[0]) // 1024
        except (OSError, ValueError, IndexError):
            pass
        return out

    def memory(self) -> dict:
        mi = self.meminfo()
        return {"total_mb": mi.get("MemTotal"), "available_mb": mi.get("MemAvailable")}

    def boot_id(self) -> str:
        return (_read("/proc/sys/kernel/random/boot_id") or "").strip()

    def _tcp(self):
        """(port, local-or-any, inode) of LISTEN sockets."""
        for f, local in (("/proc/net/tcp", ("0100007F", "00000000")), ("/proc/net/tcp6", None)):
            try:
                lines = open(f).read().splitlines()[1:]
            except OSError:
                continue
            for line in lines:
                parts = line.split()
                if len(parts) < 10 or parts[3] != "0A":
                    continue
                try:
                    addr, port = parts[1].split(":")
                    port = int(port, 16)
                except ValueError:
                    continue
                if local is None:
                    ok = addr in ("00000000000000000000000000000000", "00000000000000000000000001000000",
                                  "0000000000000000FFFF00000100007F")
                else:
                    ok = addr in local
                yield port, ok, parts[9]

    def listening_ports(self) -> list[int]:
        return sorted({p for p, ok, _ in self._tcp() if ok})

    def port_pids(self, port: int) -> list[int]:
        inodes = {ino for p, _, ino in self._tcp() if p == port}
        out = []
        if not inodes:
            return out
        for n in self.pids():
            try:
                for fd in os.listdir(f"/proc/{n}/fd"):
                    try:
                        link = os.readlink(f"/proc/{n}/fd/{fd}")
                    except OSError:
                        continue
                    if link.startswith("socket:[") and link[8:-1] in inodes:
                        out.append(n)
                        break
            except OSError:
                continue
        return out

    def fd_holders(self, path) -> list[int]:
        try:
            ino = os.stat(path).st_ino
        except OSError:
            return []
        out = []
        for n in self.pids():
            if n == os.getpid():
                continue
            try:
                fds = os.listdir(f"/proc/{n}/fd")
            except OSError:
                continue
            for fd in fds:
                try:
                    if os.stat(f"/proc/{n}/fd/{fd}").st_ino == ino:
                        out.append(n)
                        break
                except OSError:
                    continue
        return out

    def has_lock_table(self) -> bool:
        return os.path.exists("/proc/locks")


# ====================================================================== darwin record layouts (shared with the emulator)
# struct proc_bsdinfo (sys/proc_info.h), 136 bytes: flags status xstatus pid ppid uid gid ruid rgid svuid svgid rfu_1
# comm[16] name[32] nfiles pgid pjobc e_tdev e_tpgid nice start_tvsec start_tvusec
BSDINFO = struct.Struct("<12I16s32s5IiQQ")
# struct proc_taskinfo, 96 bytes: virtual_size resident_size total_user total_system threads_user threads_system
# (mach absolute time units), then 12 int32 counters
TASKINFO = struct.Struct("<6Q12i")
VNODE_INFO = 152            # sizeof(struct vnode_info); the cwd path follows it in proc_vnodepathinfo.pvi_cdir
VNODEPATH = 2 * (VNODE_INFO + 1024)
PROC_PIDTBSDINFO, PROC_PIDTASKINFO, PROC_PIDVNODEPATHINFO = 3, 4, 9
SZOMB = 5
DARWIN_STATE = {1: "I", 2: "R", 3: "S", 4: "T", 5: "Z"}


def parse_bsdinfo(b: bytes) -> dict | None:
    if not b or len(b) < BSDINFO.size:
        return None
    f = BSDINFO.unpack(b[:BSDINFO.size])
    return {"status": f[1], "pid": f[3], "ppid": f[4], "uid": f[5], "pgid": f[15], "start": (f[20], f[21]),
            "comm": f[12].split(b"\0", 1)[0].decode("utf-8", "replace")}


def parse_procargs(b: bytes) -> tuple[list[str], bytes] | None:
    """KERN_PROCARGS2: int argc, the executable path, NUL padding, argc arguments, then the environment."""
    if not b or len(b) < 4:
        return None
    argc = struct.unpack("<i", b[:4])[0]
    i = b.find(b"\0", 4)
    if i < 0:
        return None
    while i < len(b) and b[i] == 0:
        i += 1
    parts = b[i:].split(b"\0")
    if argc < 0 or argc > len(parts):
        return None
    argv = [a.decode("utf-8", "replace") for a in parts[:argc]]
    env = []
    for kv in parts[argc:]:
        if not kv:
            break
        env.append(kv)
    return argv, b"\0".join(env) + (b"\0" if env else b"")


def parse_vnodepath(b: bytes) -> str | None:
    if not b or len(b) < VNODE_INFO + 1:
        return None
    p = b[VNODE_INFO:VNODE_INFO + 1024].split(b"\0", 1)[0].decode("utf-8", "replace")
    return p if p.startswith("/") else None


def parse_vm_stat(txt: str) -> int | None:
    """Available memory in MB from `vm_stat` (free + speculative + inactive pages, like Activity Monitor's estimate)."""
    if not txt:
        return None
    m = re.search(r"page size of (\d+) bytes", txt)
    ps = int(m.group(1)) if m else 4096
    pages = {}
    for line in txt.splitlines():
        k, _, v = line.partition(":")
        v = v.strip().rstrip(".")
        if v.isdigit():
            pages[k.strip()] = int(v)
    if "Pages free" not in pages:
        return None
    n = pages.get("Pages free", 0) + pages.get("Pages speculative", 0) + pages.get("Pages inactive", 0)
    return n * ps // (1024 * 1024)


def parse_lsof_listen(txt: str) -> list[tuple[int, int, bool]]:
    """`lsof -nP -iTCP -sTCP:LISTEN -F pn` -> [(pid, port, loopback-or-any)]."""
    out, pid = [], None
    for line in (txt or "").splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            addr, _, port = line[1:].rpartition(":")
            if port.isdigit():
                out.append((pid, int(port), addr in ("*", "127.0.0.1", "[::1]", "localhost", "[::]", "0.0.0.0")))
    return out


def parse_netstat_listen(txt: str) -> list[int]:
    """`netstat -anv -p tcp` (macOS): local address column like 127.0.0.1.8080 / *.8080 / ::1.8080, state LISTEN."""
    ports = set()
    for line in (txt or "").splitlines():
        f = line.split()
        if len(f) >= 6 and f[0].startswith("tcp") and "LISTEN" in f:
            addr, _, port = f[3].rpartition(".")
            if port.isdigit() and addr in ("*", "127.0.0.1", "::1", "localhost"):
                ports.add(int(port))
    return sorted(ports)


# ====================================================================== darwin
class _Darwin:
    """macOS. Raw records come from the system (libproc/sysctl via ctypes); _DarwinEmu supplies them from /proc."""
    name = "darwin"

    def __init__(self):
        self.lib = None
        self.ps_only = False
        self.tb = (1, 1)
        self.tls = threading.local()      # one argument buffer per thread (KERN_ARGMAX is ~1 MB)
        try:
            import ctypes
            import ctypes.util
            self.ct = ctypes
            self.lib = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libSystem.B.dylib", use_errno=True)
            self.lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p,
                                              ctypes.c_int]
            self.lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
            self.lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
            self.lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                              ctypes.c_void_p, ctypes.c_size_t]

            class TB(ctypes.Structure):
                _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]
            t = TB()
            if self.lib.mach_timebase_info(ctypes.byref(t)) == 0 and t.denom:
                self.tb = (t.numer, t.denom)
            self.argmax = self._sysctl_int([1, 8]) or 1 << 20          # CTL_KERN, KERN_ARGMAX
        except Exception as e:      # no ctypes / no libproc: ps and lsof carry on, without environment or cwd
            self.lib = None
            self.ps_only = True
            self.name = "darwin-ps"
            self.init_error = f"{type(e).__name__}: {e}"      # shown by selftest (it was silent once: CI 09fde96)

    # ---- raw records (overridden by the emulator)
    def _listpids(self) -> list[int] | None:
        if not self.lib:
            return None
        ct = self.ct
        n = self.lib.proc_listallpids(None, 0)
        if n <= 0:
            return None
        buf = (ct.c_int * (n + 256))()
        n = self.lib.proc_listallpids(buf, ct.sizeof(buf))
        return [p for p in buf[:max(n, 0)] if p > 0] if n > 0 else None

    def _pidinfo(self, pid: int, flavor: int, size: int) -> bytes | None:
        if not self.lib:
            return None
        buf = self.ct.create_string_buffer(size)
        # arg 1 with BSDINFO also finds exited-but-unreaped (zombie) processes, as /proc does
        n = self.lib.proc_pidinfo(pid, flavor, 1 if flavor == PROC_PIDTBSDINFO else 0, buf, size)
        return self.ct.string_at(buf, n) if n == size else None

    def _sysctl_int(self, mib: list[int]) -> int | None:
        ct = self.ct
        arr = (ct.c_int * len(mib))(*mib)
        v, sz = ct.c_int(0), ct.c_size_t(ct.sizeof(ct.c_int))
        if self.lib.sysctl(arr, len(mib), ct.byref(v), ct.byref(sz), None, 0) != 0:
            return None
        return v.value

    def _procargs(self, pid: int) -> bytes | None:
        if not self.lib:
            return None
        ct = self.ct
        mib = (ct.c_int * 3)(1, 49, pid)            # CTL_KERN, KERN_PROCARGS2, pid
        buf = getattr(self.tls, "buf", None)
        if buf is None:
            buf = self.tls.buf = ct.create_string_buffer(self.argmax)
        sz = ct.c_size_t(self.argmax)
        if self.lib.sysctl(mib, 3, buf, ct.byref(sz), None, 0) != 0:
            return None
        return ct.string_at(buf, sz.value)        # not buf.raw: that copies the whole ~1 MB buffer each call

    def _sysctl_bytes(self, name: str) -> bytes | None:
        if self.ps_only:
            out = _run(["sysctl", "-n", name])
            return out.strip().encode() if out else None
        ct = self.ct
        sz = ct.c_size_t(0)
        if self.lib.sysctlbyname(name.encode(), None, ct.byref(sz), None, 0) != 0 or not sz.value:
            return None
        buf = ct.create_string_buffer(sz.value)
        if self.lib.sysctlbyname(name.encode(), buf, ct.byref(sz), None, 0) != 0:
            return None
        return ct.string_at(buf, sz.value)

    def _vm_stat(self) -> str | None:
        return _run(["vm_stat"])

    def _lsof(self, args: list[str]) -> str | None:
        return _run(["lsof"] + args, timeout=20)

    def _netstat(self) -> str | None:
        return _run(["netstat", "-anv", "-p", "tcp"], timeout=20)

    def _ps(self) -> str | None:
        return _run(["ps", "-axww", "-o", "pid=,ppid=,pgid=,uid=,stat=,lstart=,command="])

    # ---- interface
    def bsd(self, pid):
        return parse_bsdinfo(self._pidinfo(pid, PROC_PIDTBSDINFO, BSDINFO.size))

    def _ps_table(self) -> dict:
        out = {}
        for line in (self._ps() or "").splitlines():
            f = line.split(None, 10)
            if len(f) < 11 or not f[0].isdigit():
                continue
            pid = int(f[0])
            out[pid] = {"pid": pid, "ppid": int(f[1]), "pgid": int(f[2]), "uid": int(f[3]),
                        "state": "Z" if f[4].startswith("Z") else f[4][:1], "start": " ".join(f[5:10]),
                        "argv": f[10].split()}
        return out

    def procs(self, all_users=False) -> dict:
        pids = self._listpids()
        if pids is None:
            t = self._ps_table()
            return {p: {k: v for k, v in q.items() if k != "start"} for p, q in t.items()
                    if all_users or q["uid"] == ME}
        out = {}
        for pid in pids:
            b = self.bsd(pid)
            if not b or (not all_users and b["uid"] != ME):
                continue
            av = self.argv(pid)
            if av is None:
                av = [b["comm"]] if b["comm"] else []
            out[pid] = {"pid": pid, "ppid": b["ppid"], "pgid": b["pgid"], "uid": b["uid"],
                        "state": DARWIN_STATE.get(b["status"], "S"), "argv": av}
        return out

    def pids(self) -> list[int]:
        p = self._listpids()
        return p if p is not None else list(self._ps_table())

    def argv(self, pid):
        r = parse_procargs(self._procargs(pid))
        if r is not None:
            return r[0]
        if self.ps_only:
            q = self._ps_table().get(pid)
            return q["argv"] if q else None
        return None

    def environ(self, pid):
        r = parse_procargs(self._procargs(pid))
        return r[1] if r is not None else None

    def cwd(self, pid):
        return parse_vnodepath(self._pidinfo(pid, PROC_PIDVNODEPATHINFO, VNODEPATH))

    def _field(self, pid, k):
        b = self.bsd(pid)
        if b is not None:
            return b[k]
        if self.ps_only:
            q = self._ps_table().get(pid)
            return q.get(k) if q else None
        return None

    def ppid(self, pid):
        return self._field(pid, "ppid")

    def pgid(self, pid):
        return self._field(pid, "pgid")

    def state(self, pid):
        b = self.bsd(pid)
        if b is not None:
            return DARWIN_STATE.get(b["status"], "S")
        if self.ps_only:
            q = self._ps_table().get(pid)
            return q["state"] if q else None
        return None

    def start_token(self, pid):
        b = self.bsd(pid)
        if b is not None:
            return f"{b['start'][0]}.{b['start'][1]:06d}"
        if self.ps_only:
            q = self._ps_table().get(pid)
            return q["start"] if q else None
        return None

    def cpu_seconds(self, pids) -> float:
        s = 0.0
        for p in pids:
            raw = self._pidinfo(p, PROC_PIDTASKINFO, TASKINFO.size)
            if not raw:
                continue
            f = TASKINFO.unpack(raw)
            s += (f[2] + f[3]) * self.tb[0] / self.tb[1] / 1e9
        return s

    def rss_kb(self, pid):
        raw = self._pidinfo(pid, PROC_PIDTASKINFO, TASKINFO.size)
        if raw:
            return TASKINFO.unpack(raw)[1] // 1024
        out = _run(["ps", "-o", "rss=", "-p", str(pid)])
        return int(out.strip()) if out and out.strip().isdigit() else None

    def memory(self) -> dict:
        tot = self._sysctl_bytes("hw.memsize")
        total = None
        if tot:
            total = (struct.unpack("<Q", tot[:8])[0] if len(tot) >= 8 and not tot.strip().isdigit()
                     else int(tot.strip())) // (1024 * 1024)
        out = {"total_mb": total, "available_mb": parse_vm_stat(self._vm_stat())}
        # macOS's own view (what `memory_pressure` prints): the pressure level the system acts on, and its "memory
        # free percentage". available_mb above counts free + inactive + speculative pages only, so it reads low next
        # to a large model while macOS can still compress or reclaim (first real Mac run: 1787 of 32768 MB).
        lvl = self._sysctl_name_int("kern.memorystatus_vm_pressure_level")
        out["pressure"] = {1: "normal", 2: "warn", 4: "critical"}.get(lvl) if lvl is not None else None
        out["free_pct"] = self._sysctl_name_int("kern.memorystatus_level")
        return out

    def _sysctl_name_int(self, name: str) -> int | None:
        b = self._sysctl_bytes(name)
        if not b:
            return None
        if b.strip().isdigit():
            return int(b.strip())
        return struct.unpack("<i", b[:4])[0] if len(b) >= 4 else None

    def boot_id(self) -> str:
        b = self._sysctl_bytes("kern.bootsessionuuid")
        if b:
            return b.split(b"\0", 1)[0].decode("ascii", "replace").strip()
        b = self._sysctl_bytes("kern.boottime")
        if b and len(b) >= 8 and not b[:1].isdigit() and b[:1] != b"{":
            return "boottime-" + str(struct.unpack("<q", b[:8])[0])
        return ("boottime-" + b.decode("ascii", "replace").strip()) if b else ""

    def listening_ports(self) -> list[int]:
        ports = {p for _, p, ok in parse_lsof_listen(self._lsof(["-nP", "-iTCP", "-sTCP:LISTEN", "-F", "pn"]))
                 if ok}
        ports |= set(parse_netstat_listen(self._netstat()))     # netstat also sees other users' servers
        return sorted(ports)

    def port_pids(self, port: int) -> list[int]:
        rows = parse_lsof_listen(self._lsof(["-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pn"]))
        return sorted({pid for pid, p, _ in rows if p == port})

    def fd_holders(self, path) -> list[int]:
        out = self._lsof(["-t", "--", str(path)]) or ""
        return sorted({int(x) for x in out.split() if x.isdigit() and int(x) != os.getpid()})

    def has_lock_table(self) -> bool:
        return False


# ====================================================================== darwin-emu (tests on Linux)
class _DarwinEmu(_Darwin):
    """The darwin backend with its raw records built from /proc in the macOS byte layouts (tests only)."""
    name = "darwin-emu"

    def __init__(self):
        self.lib = None
        self.ps_only = False
        self.L = _Linux()
        self.tb = (125, 3)            # Apple Silicon's timebase: exercises the mach-units conversion
        self.boot = str(int(time.time() - float((_read("/proc/uptime") or "0 0").split()[0])))

    def _listpids(self):
        return self.L.pids()

    def _pidinfo(self, pid, flavor, size):
        if flavor == PROC_PIDTBSDINFO:
            f = self.L.stat(pid)
            if not f:
                return None
            try:
                uid = os.stat(f"/proc/{pid}").st_uid
                comm = (_read(f"/proc/{pid}/comm") or "").strip().encode()[:15]
                tck = os.sysconf("SC_CLK_TCK")
                start = int(self.boot) + int(f[19]) / tck
                st = {"Z": 5, "T": 4, "t": 4, "R": 2}.get(f[0], 3)
                return BSDINFO.pack(0, st, 0, pid, int(f[1]), uid, 0, uid, 0, uid, 0, 0, comm, comm, 0, int(f[2]),
                                    0, 0, 0, 0, int(start), int((start % 1) * 1e6))
            except (OSError, ValueError, IndexError):
                return None
        if flavor == PROC_PIDTASKINFO:
            f = self.L.stat(pid)
            rss = self.L.rss_kb(pid)
            if not f:
                return None
            tck = os.sysconf("SC_CLK_TCK")
            u = (int(f[11]) + int(f[13])) / tck * 1e9 * self.tb[1] / self.tb[0]
            s = (int(f[12]) + int(f[14])) / tck * 1e9 * self.tb[1] / self.tb[0]
            return TASKINFO.pack(0, (rss or 0) * 1024, int(u), int(s), 0, 0, *([0] * 12))
        if flavor == PROC_PIDVNODEPATHINFO:
            c = self.L.cwd(pid)
            if c is None:
                return None
            return b"\0" * VNODE_INFO + c.encode()[:1023].ljust(1024, b"\0") + b"\0" * (VNODE_INFO + 1024)
        return None

    def _procargs(self, pid):
        cmd = _read(f"/proc/{pid}/cmdline", True)
        env = _read(f"/proc/{pid}/environ", True)
        if cmd is None or env is None:          # macOS also refuses other users' and exited processes
            return None
        args = [a for a in cmd.split(b"\0") if a]
        try:
            exe = os.readlink(f"/proc/{pid}/exe").encode()
        except OSError:
            exe = args[0] if args else b""
        envs = [e for e in env.split(b"\0") if e]
        return (struct.pack("<i", len(args)) + exe + b"\0\0\0\0" + b"\0".join(args) + b"\0" + b"\0".join(envs)
                + b"\0\0")

    def _sysctl_bytes(self, name):
        if name == "hw.memsize":
            return struct.pack("<Q", (self.L.meminfo().get("MemTotal") or 0) * 1024 * 1024)
        if name == "kern.bootsessionuuid":
            return (self.L.boot_id().upper() + "\0").encode()
        return None

    def _vm_stat(self):
        mi = self.L.meminfo()
        if "MemAvailable" not in mi:
            return None
        pages = mi["MemAvailable"] * 1024 * 1024 // 16384
        return ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                f"Pages free:                               {pages // 2}.\n"
                f"Pages active:                             1000.\n"
                f"Pages inactive:                           {pages - pages // 2 - 10}.\n"
                f"Pages speculative:                        10.\n")

    def _lsof(self, args):
        if args[:1] == ["-t"]:
            return "\n".join(str(p) for p in self.L.fd_holders(args[-1])) + "\n"
        want = None
        for a in args:
            if a.startswith("-iTCP:"):
                want = int(a.split(":", 1)[1])
        lines = []
        for port, ok, _ in self.L._tcp():
            if want is not None and port != want:
                continue
            for pid in self.L.port_pids(port) or [0]:
                if pid:
                    lines += [f"p{pid}", f"n{'127.0.0.1' if ok else '[fe80::1]'}:{port}"]
        return "\n".join(lines) + "\n"

    def _netstat(self):
        return None


class _Ps(_Darwin):
    """Neither /proc nor macOS: ps only."""
    name = "ps"

    def __init__(self):
        self.lib = None
        self.ps_only = True
        self.tb = (1, 1)


# ====================================================================== windows (lib/win/winproc.py)
class _Windows:
    """Windows: answers from lib/win/winproc.py; uid = the owner's SID string; pgid = Turtle process groups (Job
    Objects, winjobs.py; -1 = in none). The snapshot has no exited-but-held processes, so procs() never shows state "Z"."""
    name = "windows"

    def __init__(self):
        sys.path.append(str(Path(__file__).resolve().parent / "win"))
        import winjobs
        import winproc
        self.W, self.J = winproc, winjobs

    def procs(self, all_users=False) -> dict:
        out, groups = {}, self.J.table()
        for pid, (pp, name) in self.W.snapshot().items():
            if pid in (0, 4):
                continue
            u = self.W.sid(pid)
            if not all_users and (u is None or u != self.W.ME):
                continue
            av = self.W.split_cmdline(self.W.cmdline(pid))
            out[pid] = {"pid": pid, "ppid": pp, "pgid": groups.get(pid, self.J.NO_GROUP), "uid": u, "state": "R",
                        "argv": av if av else [name]}
        return out

    def pids(self) -> list[int]:
        return [p for p in self.W.snapshot() if p not in (0, 4)]

    def argv(self, pid):
        return self.W.split_cmdline(self.W.cmdline(pid))

    def group_members(self, pgid_):
        """Straight from the group's job (no full process scan)."""
        h = self.J.open_job(pgid_) if pgid_ > 0 else None
        if h is None:
            return []
        self.J.CloseHandle(h)
        inner = self.J.table([pgid_])          # POSIX: a nested group's processes belong to that group only
        return [p for p, g in inner.items() if g == pgid_ and self.W.state(p) == "R"]

    def environ(self, pid):
        pr = self.W.params(pid)
        return pr["env"] if pr else None

    def cwd(self, pid):
        pr = self.W.params(pid)
        return pr["cwd"] if pr else None

    def ppid(self, pid):
        e = self.W.snapshot().get(pid)
        return e[0] if e else None

    def pgid(self, pid):
        return self.J.pgid_of(pid) if self.W.state(pid) else None

    def state(self, pid):
        return self.W.state(pid)

    def start_token(self, pid):
        t = self.W.times(pid)
        return str(t[0]) if t else None

    def cpu_seconds(self, pids) -> float:
        s = 0.0
        for p in pids:
            t = self.W.times(p)
            if t:
                s += (t[2] + t[3]) / 1e7
        return s

    def rss_kb(self, pid):
        return self.W.rss_kb(pid)

    def memory(self) -> dict:
        return self.W.memory()

    def boot_id(self) -> str:
        return self.W.boot_id()

    def listening_ports(self) -> list[int]:
        return sorted({p for p, ok, _ in self.W.tcp_listeners() if ok})

    def port_pids(self, port: int) -> list[int]:
        return sorted({pid for p, _, pid in self.W.tcp_listeners() if p == port and pid})

    def fd_holders(self, path) -> list[int]:
        return self.W.fd_holders(path)

    def has_lock_table(self) -> bool:
        return False

    def exe(self, pid):
        return self.W.exe(pid)


_IMPL = {"linux": _Linux, "darwin": _Darwin, "darwin-emu": _DarwinEmu, "windows": _Windows, "ps": _Ps}[BACKEND]()


# ====================================================================== interface
def backend() -> str:
    return _IMPL.name


def procs(all_users: bool = False) -> dict:
    return _IMPL.procs(all_users)


def pids() -> list[int]:
    return _IMPL.pids()


def argv(pid: int):
    return _IMPL.argv(pid)


def exe(pid: int) -> str | None:
    """The program a process really runs, as the kernel records it (not its argv, which it sets itself): Linux
    /proc/<pid>/exe, macOS the executable path at the head of KERN_PROCARGS2. None when it cannot be read."""
    if _IMPL.name == "windows":
        return _IMPL.exe(pid)
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        pass
    pa = getattr(_IMPL, "_procargs", None)
    b = pa(pid) if pa else None
    if not b or len(b) < 5:
        return None
    i = b.find(b"\0", 4)
    return b[4:i].decode("utf-8", "replace") if i > 4 else None


def environ(pid: int):
    return _IMPL.environ(pid)


def cwd(pid: int):
    return _IMPL.cwd(pid)


def ppid(pid: int):
    return _IMPL.ppid(pid)


def pgid(pid: int):
    return _IMPL.pgid(pid)


def state(pid: int):
    return _IMPL.state(pid)


def start_token(pid: int):
    return _IMPL.start_token(pid)


def alive(pid: int) -> bool:
    s = state(pid)
    if s is None:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    return s != "Z"


def cpu_seconds(pids_: list[int]) -> float:
    return _IMPL.cpu_seconds(pids_)


def rss_kb(pid: int):
    return _IMPL.rss_kb(pid)


def memory() -> dict:
    return _IMPL.memory()


def boot_id() -> str:
    return _IMPL.boot_id()


def listening_ports() -> list[int]:
    return _IMPL.listening_ports()


def port_pids(port: int) -> list[int]:
    return _IMPL.port_pids(port)


def fd_holders(path) -> list[int]:
    return _IMPL.fd_holders(path)


def has_lock_table() -> bool:
    return _IMPL.has_lock_table()


def group_members(pgid_: int) -> list[int]:
    """Live (non-zombie) processes in a process group, any user this account can see."""
    if _IMPL.name == "windows":
        return _IMPL.group_members(pgid_)
    return [p for p, q in procs(all_users=True).items() if q["pgid"] == pgid_ and q["state"] != "Z"]


def set_subreaper() -> bool:
    """Linux: orphans of this process's descendants re-parent to it. False elsewhere (use Lineage)."""
    if _IMPL.name != "linux":
        return False
    try:
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(36, 1)      # PR_SET_CHILD_SUBREAPER
        return True     # as before this module: the return value is not checked (unchanged Linux behaviour)
    except Exception:
        return False


def pdeathsig():
    """preexec_fn: the child dies with its parent (Linux PR_SET_PDEATHSIG). None where the system has no such call."""
    if _IMPL.name != "linux":
        return None

    def _f():
        try:
            import ctypes
            import signal
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)
        except Exception:
            pass
    return _f


# ====================================================================== lineage (the subreaper's job, without one)
class Lineage:
    """Follows every process started below `roots` (and below whatever it already follows), so a process that
    detaches (its parent exits, it re-parents to launchd) stays known by (pid, start). On macOS a kqueue thread wakes on
    each fork of a followed process and looks at once; elsewhere, and as a backstop, refresh() polls (period s).
    A followed process that leads its own process group (an AI session: the turtle starts each one in a new session)
    lends its group: every process in that group is followed too, even one whose parent exited before any look, since
    the group number outlives the parent (first real Mac run: lineage_fast false without this).
    What it cannot see: a process that leaves the group itself (setsid / setpgid) and whose parent exits before the
    next look (on macOS, the time between the fork event and the scan, milliseconds; polling: up to `period`)."""

    def __init__(self, roots: list[int], period: float = 0.25, exclude=None):
        self.known: dict[int, str | None] = {}
        self.roots = set(roots)
        self.groups: set[int] = set()   # process groups led by a followed process (not by a root), or added
        self.pinned: dict[int, float] = {}   # groups added by add_group (-> when added)
        self.empty: dict[int, int] = {}      # group -> consecutive looks that found none of its processes
        self.exclude = exclude          # callable(procs table) -> pids never followed (the model server kept warm)
        self.period = period
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.kq = None
        self.refresh()
        if _IMPL.name == "darwin":
            try:
                import select
                self.kq = select.kqueue()
                self._watch(list(self.roots) + list(self.known))
            except Exception:
                self.kq = None
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def add_group(self, pgid_: int) -> None:
        """Follow every process in this process group (the group of a session just started with a new session)."""
        with self.lock:
            self.groups.add(pgid_)
            self.pinned[pgid_] = time.monotonic()
        self.refresh()

    def add_root(self, pid: int) -> None:
        with self.lock:
            self.roots.add(pid)
        self.refresh()

    def _watch(self, pids_):
        if not self.kq:
            return
        import select
        evs = [select.kevent(p, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                             fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXIT) for p in pids_]
        for e in evs:
            try:
                self.kq.control([e], 0, 0)
            except (OSError, ValueError):     # ValueError: the kqueue was closed (turn ended) meanwhile
                pass

    def refresh(self) -> None:
        t0 = time.monotonic()
        ps = procs()
        skip = self.exclude(ps) if self.exclude else set()
        with self.lock:
            for p in [p for p, tok in self.known.items() if p not in ps or start_token(p) != tok]:
                del self.known[p]          # gone, or the pid was reused by someone else
            follow = set(self.roots) | set(self.known)
            live_groups = {q["pgid"] for q in ps.values()}      # a zombie still holds its group number
            # a group with no process left: its number may be reused, forget it. A look is not one instant (the
            # table is read process by process), so only two looks in a row, both begun after the group was added,
            # that find it empty count
            for g in list(self.groups):
                if g in live_groups or self.pinned.get(g, 0) >= t0:
                    self.empty.pop(g, None)
                    continue
                self.empty[g] = self.empty.get(g, 0) + 1
                if self.empty[g] >= 2:
                    self.groups.discard(g)
                    self.pinned.pop(g, None)
                    self.empty.pop(g, None)
            new = []
            changed = True
            while changed:
                changed = False
                for p in follow - self.roots:
                    q = ps.get(p)
                    if q and q["pgid"] == p and p not in skip:
                        self.groups.add(p)
                for p, q in ps.items():
                    if p not in self.known and p not in skip and q["state"] != "Z" \
                            and (q["ppid"] in follow or q["pgid"] in self.groups):
                        self.known[p] = start_token(p)
                        follow.add(p)
                        new.append(p)
                        changed = True
        if new:
            self._watch(new)

    def _run(self):
        while not self.stop_ev.is_set():
            if self.kq:
                try:
                    if self.kq.control(None, 16, self.period):
                        self.refresh()
                        continue
                except (OSError, ValueError):
                    if self.stop_ev.is_set():
                        return
                    self.stop_ev.wait(self.period)
            else:
                self.stop_ev.wait(self.period)
            self.refresh()

    def members(self) -> set[int]:
        with self.lock:
            return {p for p in self.known if p not in self.roots}

    def close(self) -> None:
        self.stop_ev.set()
        self.th.join(timeout=2 * self.period + 1)
        if self.kq:
            try:
                self.kq.close()
            except OSError:
                pass


# ====================================================================== CLI
def _agent_binary() -> str | None:
    """The agent CLI the turtle runs here (OPENCODE_BIN, else the installer's pinned OpenCode), if installed."""
    import glob
    def binary(c):        # a real program, not a script stand-in (tests point OPENCODE_BIN at a bash stub)
        try:
            with open(c, "rb") as fh:
                return os.access(c, os.X_OK) and fh.read(2) != b"#!"
        except OSError:
            return False
    c = os.environ.get("OPENCODE_BIN")
    if c and binary(c):
        return c
    home = os.path.expanduser("~/.local/share/seedling/opencode")
    found = [f for f in sorted(glob.glob(f"{home}/*/*/opencode")) if binary(f)]
    return found[-1] if found else None


def _agent_environ(env: dict, d: str):
    """Can this toolkit read the environment of the real agent program (a signed, hardened binary on macOS)? True /
    False; None when no agent is installed, or it exited before the first look in three tries (no answer: doctor
    warns). An empty environment counts as not readable: the agent is always started with one. A program that exits
    within 0.3 s on every try counts as not readable when every look at it in all three tries was refused or empty
    (review R3-1); a look that reads an environment without the variable (the moment before the program starts) is
    not counted either way."""
    b = _agent_binary()
    if not b:
        return None
    hidden_every_try = True
    for _ in range(3):
        try:
            p = subprocess.Popen([b, "--help"], env=env, cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return None
        seen, refused, hidden, t0 = None, 0, 0, time.time()
        while seen is None:
            e = environ(p.pid)
            if e and PROBE in e.split(b"\0"):
                seen = True
            elif p.poll() is not None:
                break                    # gone: no answer from this try (see hidden_every_try below)
            else:
                refused += 1             # running, environment refused, empty or without the variable
                if not e:
                    hidden += 1          # refused or empty (not the start-up moment)
                if refused >= 20 and time.time() - t0 >= 0.3:
                    seen = False         # not a moment of start-up: it stays unreadable
            if seen is None:
                time.sleep(0.005)
        if seen is None and hidden == 0:
            hidden_every_try = False
        try:
            p.kill()
        except OSError:
            pass
        p.wait()
        if seen is not None:
            return seen
    return False if hidden_every_try else None


PROBE = b"ORGANISM_PROC_PROBE=1"


def _lineage_probe(script: str, group: bool = True) -> bool:
    """Does Lineage still follow a `sleep` whose parent shell exited (so it re-parented away from us)? group=False tests
    following by parent alone (the only way to catch a process that leaves the turn's group: review M7)."""
    lg = Lineage([os.getpid()], period=0.1)
    q = subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True,      # as the turtle starts a session
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if group:
        lg.add_group(q.pid)                                                      # ... and follows its group
    q.wait()
    time.sleep(0.5)
    found = [x for x in lg.members() if x != q.pid and (argv(x) or [""])[0].endswith("sleep")]
    lg.close()
    try:
        os.killpg(q.pid, 9)          # the probe's sleep, found or not
    except OSError:
        pass
    for x in found:
        try:
            os.kill(x, 9)
        except OSError:
            pass
    return bool(found)


def _selftest() -> dict:
    """What this backend can read here, on a child it starts itself (owner test script, CI)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="organism-proc-")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_TURN", "ORGANISM_ROOT", "ORGANISM_MEMBER"))}
    env["ORGANISM_PROC_PROBE"] = "1"   # not an organism marker: a running turtle ignores these test processes
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "selftest-arg"], cwd=d, env=env)
    try:
        time.sleep(0.3)
        out = {"backend": backend(), "pid": p.pid}
        if getattr(_IMPL, "init_error", None):
            out["backend_error"] = _IMPL.init_error
        av = argv(p.pid)
        out["argv_ok"] = bool(av) and av[-1] == "selftest-arg"
        e = environ(p.pid)
        out["environ_ok"] = bool(e) and PROBE in e.split(b"\0")
        c = cwd(p.pid)
        out["cwd_ok"] = c is not None and os.path.realpath(c) == os.path.realpath(d)
        out["ppid_ok"] = ppid(p.pid) == os.getpid()
        out["start_ok"] = bool(start_token(p.pid)) and start_token(p.pid) == start_token(p.pid)
        out["listed_ok"] = p.pid in procs()
        out["cpu_ok"] = cpu_seconds([os.getpid()]) > 0
        out["rss_ok"] = (rss_kb(os.getpid()) or 0) > 1000
        m = memory()
        out["memory"] = m
        out["memory_ok"] = bool(m.get("total_mb")) and m.get("available_mb") is not None
        out["boot_id_ok"] = bool(boot_id())
        out["lock_table"] = has_lock_table()
        # macOS may hide the environment of system (platform) binaries; agent CLIs are ordinary signed programs like
        # the python child above. Information only: it says how far the environment marker reaches on this machine.
        sp = subprocess.Popen(["/bin/sleep", "30"], env=env, cwd=d)
        time.sleep(0.3)
        se = environ(sp.pid)
        out["environ_system_binary"] = bool(se) and PROBE in se.split(b"\0")
        sp.kill()
        sp.wait()
        out["environ_agent"] = _agent_environ(env, d)
        if out["environ_agent"] is False:
            out["environ_agent_ok"] = False      # the turtle could not tell its own agent: doctor fails on this
        out["lineage_ok"] = _lineage_probe("sleep 30 & sleep 0.6; exit 0", group=False)    # parent lives a moment, then exits
        out["lineage_fast"] = _lineage_probe("sleep 30 & exit 0")    # parent exits at once (followed by its group)
    finally:
        p.kill()
        p.wait()
        try:
            os.rmdir(d)
        except OSError:
            pass
    out["all_ok"] = all(v for k, v in out.items() if k.endswith("_ok"))
    return out


def main(a: list[str]) -> int:
    import json
    cmd = a[0] if a else "backend"
    if cmd == "mem":           # for shell scripts: available MB (or -1), then macOS's pressure level (or "-")
        mm = memory()
        m = mm.get("available_mb")
        print(-1 if m is None else m, *(["%s" % (mm.get("pressure") or "-")] if a[1:2] == ["--pressure"] else []))
        return 0
    if cmd == "backend":
        print(backend())
        return 0
    if cmd == "selftest":
        r = _selftest()
        print(json.dumps(r, indent=1))
        return 0 if r["all_ok"] else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
