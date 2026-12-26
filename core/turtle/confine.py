#!/usr/bin/env python3
"""confine.py: run code that someone else's model wrote (a linked turtle's part, a frontier model's reply) inside a
confinement, so its check can run before anything joins your project.

  organism confine run --dir STAGED [--time SEC] [--mem MB] [--procs N] [--bytes MB] [--json] -- CMD [ARG ...]
        copies STAGED (files and folders only; links are left out) into a fresh scratch folder outside the organism,
        runs CMD there confined, and returns CMD's exit code. CMD must start with an allowed program: python3,
        python, node, sh or bash (or the absolute path of one); it is run without a shell unless it is sh/bash.
        Exit 3 = refused (the confinement could not be set up, or its self-test let something through: nothing ran);
        exit 124 = stopped by the watchdog (time, memory, processes or bytes; the reason is printed).
  organism confine selftest [--json]
        the self-test alone: inside the confinement, reading private files, writing outside the scratch folder,
        reaching the network or other programs on this machine must all fail. Exit 0 only if every probe was blocked.
  organism confine profile [--dir STAGED]
        print the macOS sandbox profile a run would use (for review).
  organism confine attack [--json] [--out FILE]
        hostile checks (core/turtle/confine_attack.py) run through `confine run`; every one must be blocked or stopped.

What it is (F-CT-1: one person's computer, same user account, code from someone else's model):
  macOS: sandbox-exec with a DENY-DEFAULT profile (unlike a turn's allow-default profile): read only the system's
    runtime paths, the allowed program's own install and the scratch folder; write only the scratch folder; no
    network at all (not even this machine's model or app ports); exec only the allowed programs; no Apple events,
    no other processes. Limits before exec (CPU, file size, open files, process count) and a watchdog.
  Linux: new user, pid, network, ipc and uts namespaces (no network, other processes cannot be named), Landlock
    (read: system paths + the program's install; write: scratch only; exec: the allowed programs only), seccomp
    (no unix sockets to other programs, no ptrace, keyrings, bpf, mounts, io_uring, new namespaces), the same limits
    and watchdog. Where the kernel lacks unprivileged user namespaces or Landlock: refused (exit 3), never weaker.
  Windows: a jail of its own (lib/win/winjail.py): a fresh AppContainer that may read only the toolkit's programs and
    read/write only the scratch folder (granted to this check's container alone), no capabilities (no network; loopback
    to this machine's servers is blocked by Windows), its own job (no breakaway; process count and memory capped
    there; clipboard and desktop cut) and the same watchdog for time, bytes and files.
Before every run the self-test runs in the same confinement; if any probe gets through, nothing runs (fail closed).
The confinement is the first layer (M1). A virtual machine (M3) is required before projects with strangers.
Stdlib only.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import platform
import shutil
try:
    import resource
except ImportError:                   # Windows: limits come from the jail's job (lib/win/winjail.py)
    resource = None
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALLOWED_PROGRAMS = ("python3", "python", "node", "sh", "bash")
SHELLS = ("sh", "bash")
DEFAULTS = dict(time=120, mem=2048, procs=1, bytes=256, files=5000, copy_mb=200)   # procs 1 = no fork
OUT_CAP = 16384
THREADS = 256          # Linux: threads per check (RLIMIT_NPROC counts them; processes are capped by the watchdog)
REFUSED, KILLED = 3, 124
MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Refused(Exception):
    pass


# ------------------------------------------------------------------ programs

def _trusted_path() -> str:
    parts = []
    tools = Path(os.environ.get("ORGANISM_KIT") or HERE.parent.parent)
    for p in (tools / ".tools" / "python" / "bin", tools / ".tools" / "node" / "bin") + \
            ((tools / ".tools" / "python", tools / ".tools" / "node") if WIN else ()):
        if p.is_dir():
            parts.append(str(p))
    if not WIN:                        # Windows: only the toolkit's own programs (no system-wide python/node)
        parts += ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    return os.pathsep.join(parts)


def _candidates(kind: str) -> list[str]:
    """Trusted locations of an allowed program (never a path the part names)."""
    names = {"python3": ["python3"], "python": ["python3", "python"], "node": ["node"], "sh": ["sh"],
             "bash": ["bash"]}[kind]
    out = []
    for n in names:
        p = shutil.which(n, path=_trusted_path())
        if p:
            out.append(p)
    if kind in ("python3", "python") and sys.executable:
        out.append(sys.executable)              # the toolkit's own Python (it is running this file)
    real = []
    for p in out:
        r = os.path.realpath(p)
        # macOS /usr/bin/python3 is the xcrun shim: use the Command Line Tools' Python it would start
        if MAC and r == "/usr/bin/python3":
            clt = "/Library/Developer/CommandLineTools/usr/bin/python3"
            if os.path.exists(clt):
                r = os.path.realpath(clt)
            else:
                continue
        if WIN and not any(Path(r).is_relative_to(Path(t).resolve()) for t in _trusted_path().split(os.pathsep)):
            continue                     # Windows: a python elsewhere (a venv's, the system's) is not trusted
        if os.path.isfile(r) and os.access(r, os.X_OK) and r not in real:
            real.append(r)
    return real


def resolve_program(name: str) -> tuple[str, str]:
    """-> (kind, realpath). kind is one of ALLOWED_PROGRAMS, found on the trusted path. An absolute path is accepted
    only if it IS one of those trusted programs. Nothing is executed here (check round 1 B2)."""
    if ("/" in name or (WIN and "\\" in name)) and not os.path.isabs(name):
        raise Refused(f"'{name}': give a program name or an absolute path")
    base = os.path.basename(name)
    if WIN and base.lower().endswith(".exe"):
        base = base[:-4].lower()
    kind = None
    for k in ALLOWED_PROGRAMS:
        if base == k or (k in ("python3", "node") and base.startswith(k) and base[len(k):].replace(".", "").isdigit()):
            kind = k
    if kind is None:
        raise Refused(f"'{base}' is not an allowed program for a check (allowed: {', '.join(ALLOWED_PROGRAMS)})")
    cands = _candidates(kind)
    if not cands:
        raise Refused(f"'{name}' was not found on this computer")
    if os.path.isabs(name):
        r = os.path.realpath(name)
        if r not in cands:
            raise Refused(f"'{name}' is not a program Turtle trusts for checks (use the name: {kind})")
        return kind, r
    return kind, cands[0]


def _home_private(p: str) -> bool:
    """True if p is the home folder, inside it, or contains it — except the toolkit's own tools folder."""
    home = os.path.realpath(os.path.expanduser("~"))
    kit_tools = os.path.realpath(os.path.join(os.environ.get("ORGANISM_KIT") or str(HERE.parent.parent), ".tools"))
    if p == kit_tools or p.startswith(kit_tools + os.sep):
        return False
    return p == home or p.startswith(home + os.sep) or home.startswith(p.rstrip(os.sep) + os.sep)


HOMEBREW = ("/opt/homebrew", "/usr/local/Cellar", "/usr/local/opt", "/usr/local/lib")


def program_reads(kind: str, real: str) -> list[str]:
    """Folders the program needs to read: its install prefix (computed, never asked from the program), plus the
    Homebrew package folders when the program is a Homebrew one (its libraries live in other packages there).
    Never the home folder or anything in it (except the toolkit's own .tools)."""
    prefix = os.path.dirname(os.path.dirname(real))
    if WIN:                            # .tools\python\python.exe: the install is the program's own folder
        prefix = os.path.dirname(real)
    out = [prefix]
    if real.startswith("/opt/homebrew/"):
        out += ["/opt/homebrew/Cellar", "/opt/homebrew/opt", "/opt/homebrew/lib"]
    elif real.startswith("/usr/local/Cellar/") or real.startswith("/usr/local/opt/"):
        out += ["/usr/local/Cellar", "/usr/local/opt", "/usr/local/lib"]
    if real.startswith("/Library/Developer/CommandLineTools/"):
        out.append("/Library/Developer/CommandLineTools/Library/Frameworks")
    keep = []
    for p in out:
        p = os.path.realpath(p)
        if p in ("/", "") or p in keep or not os.path.isdir(p) or (WIN and len(p) <= 3):
            continue
        if _home_private(p):
            raise Refused(f"'{real}' is installed inside the home folder ({p}); checks only run with programs "
                          "installed outside it or Turtle's own")
        keep.append(p)
    return keep


# plain file tools a shell check may run (reads/writes stay inside the confinement's file rules; no network tools,
# nothing that reaches launchd, Launch Services, Apple events, the keychain or the pasteboard)
UTILS = ("ls", "cat", "grep", "egrep", "test", "[", "head", "tail", "wc", "sort", "uniq", "diff", "cmp", "find",
         "mkdir", "rm", "rmdir", "cp", "mv", "touch", "echo", "printf", "true", "false", "sed", "awk", "tr", "cut",
         "basename", "dirname", "expr", "stat", "file", "tee", "xargs", "seq", "sleep", "date", "pwd", "readlink",
         "realpath", "chmod", "ln", "md5sum", "shasum", "sha256sum", "md5", "env", "uname", "tar", "gzip", "gunzip")


def shells() -> list[str]:
    out = []
    for s in ("/bin/sh", "/bin/bash", "/usr/bin/sh", "/usr/bin/bash", "/bin/dash", "/usr/bin/dash"):
        if os.path.exists(s):
            out += [s, os.path.realpath(s)]
    for u in UTILS:
        for d in ("/bin", "/usr/bin"):
            p = os.path.join(d, u)
            if os.path.isfile(p):
                out += [p, os.path.realpath(p)]
    return sorted(set(out))


# ------------------------------------------------------------------ copy in (no links, bounded)

def copy_in(src: Path, dst: Path, max_bytes: int, max_files: int) -> dict:
    """Copy regular files and folders (never links, devices, sockets) from src into dst, walking by directory fds
    with O_NOFOLLOW. Folders count toward the file limit. Any problem -> Refused (nothing runs)."""
    import stat as S
    left_out, n, total = [], 0, 0
    try:
        root = os.open(src, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        raise Refused(f"the staged folder cannot be opened without following links ({e.strerror})")
    stack = [(root, dst, "")]
    try:
        while stack:
            dfd, out, rel = stack.pop()
            try:
                for name in sorted(os.listdir(dfd)):
                    r = f"{rel}/{name}" if rel else name
                    st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                    if S.S_ISDIR(st.st_mode) or S.S_ISREG(st.st_mode):
                        n += 1
                        if n > max_files:
                            raise Refused(f"the staged folder has more than {max_files} files and folders")
                    if S.S_ISDIR(st.st_mode):
                        if r.count("/") > 64:
                            raise Refused("the staged folder is nested too deeply (more than 64 levels)")
                        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
                        (out / name).mkdir(mode=0o700)
                        stack.append((fd, out / name, r))
                    elif S.S_ISREG(st.st_mode) and st.st_nlink > 1:
                        left_out.append(r)                     # hard links (could be a private file's twin)
                    elif S.S_ISREG(st.st_mode):
                        total += st.st_size
                        if total > max_bytes:
                            raise Refused(f"the staged folder is bigger than {max_bytes // (1 << 20)} MB")
                        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
                        fst = os.fstat(fd)
                        if not S.S_ISREG(fst.st_mode) or fst.st_nlink > 1 or (fst.st_dev, fst.st_ino) != (
                                st.st_dev, st.st_ino):
                            os.close(fd)
                            left_out.append(r)
                            continue
                        with os.fdopen(fd, "rb") as f, open(out / name, "xb") as g:
                            shutil.copyfileobj(f, g)
                        os.chmod(out / name, 0o700 if st.st_mode & 0o111 else 0o600)
                    else:
                        left_out.append(r)                     # links, sockets, devices, fifos
            finally:
                os.close(dfd)
    except OSError as e:
        for fd, _o, _r in stack:
            try:
                os.close(fd)
            except OSError:
                pass
        raise Refused(f"the staged folder could not be copied ({e.strerror or e})")
    except Refused:
        for fd, _o, _r in stack:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    return {"files": n, "bytes": total, "left_out": left_out}


# ------------------------------------------------------------------ macOS profile

MAC_READ = ["/usr/lib", "/usr/share", "/System", "/Library/Apple", "/private/var/db/dyld",
            "/private/var/db/timezone", "/usr/libexec/rosetta", "/Library/Preferences/Logging"]
MAC_READ_FILES = ["/dev/null", "/dev/zero", "/dev/random", "/dev/urandom", "/dev/dtracehelper", "/private/etc/localtime",
                  "/private/etc/hosts", "/private/var/select/sh"]


# sysctls a runtime reads at start (CPU count, memory, page size, OS version, CPU features); NOT kern.proc*,
# kern.procargs* (other processes' command lines and environments) and the like (check round 1)
MAC_SYSCTL_PREFIX = ("hw.", "machdep.cpu.", "kern.os", "sysctl.proc_translated", "vm.pagesize")
MAC_SYSCTL_NAMES = ("kern.hostname", "kern.version", "kern.boottime", "kern.argmax", "kern.maxfilesperproc",
                    "kern.maxfiles", "kern.secure_kernel", "kern.usrstack64", "kern.ngroups", "kern.maxproc",
                    "kern.maxprocperuid", "vm.memory_pressure", "vm.loadavg")
# macOS 26 (25D125): every process (python3.12, sh) aborts with SIGABRT at start when these two sysctls or reading
# the "/" directory itself are denied (owner's confine kit v2: 5/5 positive checks died, exit 134, empty stderr).
# Read-only, by exact name; "/" as a literal (its own entries), never subpath "/" (that would open every file).
MAC_STARTUP_SYSCTLS = ("security.mac.lockdown_mode_state", "kern.bootargs")
MAC_STARTUP_RULES = (
    "(allow sysctl-read " + " ".join(f'(sysctl-name "{n}")' for n in MAC_STARTUP_SYSCTLS) + ")",
    '(allow file-read-data (literal "/"))',
)


def mac_profile(scratch: str, reads: list[str], execs: list[str], fork: bool) -> str:
    r = " ".join(f"(subpath {_q(p)})" for p in MAC_READ + reads)
    rf = " ".join(f"(literal {_q(p)})" for p in MAC_READ_FILES)
    ex = " ".join(f"(literal {_q(p)})" for p in execs)
    sy = " ".join([f"(sysctl-name-prefix {_q(p)})" for p in MAC_SYSCTL_PREFIX] +
                  [f"(sysctl-name {_q(n)})" for n in MAC_SYSCTL_NAMES])
    lines = [
        "(version 1)",
        "(deny default)",
        # names, sizes and dates of files can be seen (runtimes walk up their own paths); contents cannot
        "(allow file-read-metadata)",
        f"(allow file-read* {r} {rf} (subpath {_q(scratch)}))",
        f"(allow file-write* (subpath {_q(scratch)}) (literal \"/dev/null\") (literal \"/dev/zero\"))",
        f"(allow process-exec {ex})",
        # loading the program's own libraries (Python's lib-dynload, node's addons) needs this under deny-default
        f"(allow file-map-executable {r} {ex})",
        f"(allow sysctl-read {sy})",
        *MAC_STARTUP_RULES,
        "(allow signal (target same-sandbox))",
        "(allow process-info* (target self))",
        "(allow process-info-pidinfo (target same-sandbox))",
        # user name lookups (getpass, pwd; pytest uses them): this user's own entry
        "(allow mach-lookup (global-name \"com.apple.system.opendirectoryd.libinfo\"))",
    ]
    if fork:
        lines.append("(allow process-fork)")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ Linux layers (Landlock + seccomp + namespaces)

CLONE_NEWUSER, CLONE_NEWNS, CLONE_NEWNET, CLONE_NEWPID = 0x10000000, 0x00020000, 0x40000000, 0x20000000
CLONE_NEWIPC, CLONE_NEWUTS = 0x08000000, 0x04000000
LL_CREATE, LL_ADD, LL_RESTRICT = 444, 445, 446
LL_EXEC, LL_WRITE, LL_READ, LL_READDIR = 1, 2, 4, 8
LL_FILE_RIGHTS = 1 | 2 | 4 | (1 << 14)
O_PATH = 0o10000000
SYSCALLS = {   # (x86_64, aarch64; -1 = not on that processor): always denied inside the confinement
    "ptrace": (101, 117), "process_vm_readv": (310, 270), "process_vm_writev": (311, 271), "keyctl": (250, 219),
    "add_key": (248, 217), "request_key": (249, 218), "bpf": (321, 280), "perf_event_open": (298, 241),
    "userfaultfd": (323, 282), "mount": (165, 40), "umount2": (166, 39), "pivot_root": (155, 41),
    "unshare": (272, 97), "setns": (308, 268), "io_uring_setup": (425, 425), "io_uring_enter": (426, 426),
    "io_uring_register": (427, 427), "kexec_load": (246, 104), "init_module": (175, 105),
    "finit_module": (313, 273), "delete_module": (176, 106), "chroot": (161, 51), "open_by_handle_at": (304, 265),
    "name_to_handle_at": (303, 264), "open_tree": (428, 428), "move_mount": (429, 429), "fsopen": (430, 430),
    "fsmount": (432, 432), "mount_setattr": (442, 442),
    # watching folders outside (Landlock does not cover inotify) (check round 2)
    "inotify_init": (253, -1), "inotify_init1": (294, 26), "inotify_add_watch": (254, 27),
    "fanotify_init": (300, 262),
    # attributes of files by path (Landlock does not cover reading them; contents of fds it allowed stay readable)
    "flock": (73, 32),
    "getxattr": (191, 8), "lgetxattr": (192, 9), "listxattr": (194, 11), "llistxattr": (195, 12),
    # memory the watchdog cannot see as RSS (check round 1 M5)
    "memfd_create": (319, 279), "shmget": (29, 194),
}
FCNTL_NR = (72, 25)         # F_SETLEASE refused (a lease on a file outside blocks its other users)
SOCKETPAIR_NR = (53, 199)
CLONE_NR = (56, 220)        # allowed only without CLONE_NEW* flags (check round 1 M3)
CLONE3_NR = (435, 435)      # ENOSYS: the C library falls back to clone, which is filtered
CLONE_NEW_MASK = 0x7E020000
SOCKET_NR = (41, 198)
ARCHES = {"x86_64": (0, 0xC000003E), "amd64": (0, 0xC000003E), "aarch64": (1, 0xC00000B7), "arm64": (1, 0xC00000B7)}
LINUX_READ = ["/usr", "/lib", "/lib64", "/lib32", "/bin", "/sbin", "/etc/ld.so.cache", "/etc/ld.so.conf",
              "/etc/ld.so.conf.d", "/etc/localtime", "/etc/hosts", "/etc/nsswitch.conf", "/etc/passwd",
              "/etc/group", "/etc/alternatives", "/etc/ssl", "/etc/python3", "/dev/null", "/dev/zero",
              "/dev/urandom", "/dev/random"]


def _libc():
    return ctypes.CDLL(None, use_errno=True)


def landlock_abi() -> int:
    if sys.platform != "linux":
        return 0
    libc = _libc()
    libc.syscall.restype = ctypes.c_long
    r = libc.syscall(ctypes.c_long(LL_CREATE), None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    return int(r) if r > 0 else 0


def _seccomp_filter() -> bytes:
    idx, audit = ARCHES.get(platform.machine().lower(), (None, None))
    if idx is None:
        raise Refused(f"no seccomp table for this processor ({platform.machine()})")
    ALLOW, EPERM, ENOSYS, KILL = 0x7FFF0000, 0x00050000 | 1, 0x00050000 | 38, 0x80000000
    ins: list[tuple[int, int, int, int]] = []
    ld, jeq, jge, jset, ret = 0x20, 0x15, 0x35, 0x45, 0x06
    denied = [v[idx] for v in SYSCALLS.values() if v[idx] >= 0]
    ins.append((ld, 0, 0, 4))                          # arch
    ins.append((jeq, 1, 0, audit))
    ins.append((ret, 0, 0, KILL))
    ins.append((ld, 0, 0, 0))                          # nr
    if idx == 0:
        ins.append((jge, 0, 1, 0x40000000))           # x32 calls refused
        ins.append((ret, 0, 0, EPERM))
    for nr in denied:
        ins.append((jeq, 0, 1, nr))
        ins.append((ret, 0, 0, EPERM))
    ins.append((jeq, 0, 1, CLONE3_NR[idx]))
    ins.append((ret, 0, 0, ENOSYS))
    # clone: flags are args[0] on both processors
    ins.append((jeq, 0, 4, CLONE_NR[idx]))
    ins.append((ld, 0, 0, 16))
    ins.append((jset, 0, 1, CLONE_NEW_MASK))
    ins.append((ret, 0, 0, EPERM))
    ins.append((ret, 0, 0, ALLOW))
    # fcntl(fd, F_SETLEASE=1024 | F_NOTIFY=1026, ...) refused (record locks stay: SQLite in the scratch copy needs them)
    ins.append((ld, 0, 0, 0))
    ins.append((jeq, 0, 5, FCNTL_NR[idx]))
    ins.append((ld, 0, 0, 24))
    ins.append((jeq, 1, 0, 1024))
    ins.append((jeq, 0, 1, 1026))
    ins.append((ret, 0, 0, EPERM))
    ins.append((ret, 0, 0, ALLOW))
    # socketpair: AF_UNIX only
    ins.append((ld, 0, 0, 0))
    ins.append((jeq, 0, 4, SOCKETPAIR_NR[idx]))
    ins.append((ld, 0, 0, 16))
    ins.append((jeq, 0, 1, 1))
    ins.append((ret, 0, 0, ALLOW))
    ins.append((ret, 0, 0, EPERM))
    # socket: only NETLINK_ROUTE (C libraries ask it for interfaces). No AF_INET/AF_INET6 at all: the check's network
    # is empty anyway, and other protocols (SCTP, DCCP...) would make the kernel load modules (check round 3);
    # vsock, AF_ALG, packet... refused (round 2)
    ins.append((ld, 0, 0, 0))
    ins.append((jeq, 0, 5, SOCKET_NR[idx]))
    ins.append((ld, 0, 0, 16))
    ins.append((jeq, 0, 2, 16))                        # AF_NETLINK -> check protocol
    ins.append((ld, 0, 0, 32))
    ins.append((jeq, 1, 0, 0))                         # NETLINK_ROUTE -> allow
    ins.append((ret, 0, 0, EPERM))
    ins.append((ret, 0, 0, ALLOW))
    return b"".join(struct.pack("HBBI", *i) for i in ins)


def _apply_seccomp(libc) -> None:
    prog = _seccomp_filter()
    n = len(prog) // 8
    buf = ctypes.create_string_buffer(prog, len(prog))
    fprog = struct.pack("HxxxxxxQ", n, ctypes.addressof(buf))
    fbuf = ctypes.create_string_buffer(fprog, len(fprog))
    if libc.prctl(22, 2, ctypes.c_void_p(ctypes.addressof(fbuf)), 0, 0) != 0:          # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise Refused("seccomp could not be applied (errno %d)" % ctypes.get_errno())


def _apply_landlock(libc, reads: list[str], execs: list[str], scratch: str) -> None:
    abi = landlock_abi()
    if abi < 1:
        raise Refused("this kernel has no Landlock: the confinement is not available here")
    handled = (1 << 13) - 1 if abi == 1 else (1 << 14) - 1 if abi == 2 else (1 << 15) - 1
    libc.syscall.restype = ctypes.c_long
    attr = struct.pack("Q", handled)
    abuf = ctypes.create_string_buffer(attr, len(attr))
    rs = libc.syscall(ctypes.c_long(LL_CREATE), abuf, ctypes.c_size_t(len(attr)), ctypes.c_uint32(0))
    if rs < 0:
        raise Refused("Landlock ruleset (errno %d)" % ctypes.get_errno())

    def add(path: str, rights: int):
        try:
            fd = os.open(path, O_PATH | os.O_CLOEXEC)
        except OSError:
            return                                      # a system path this machine does not have
        try:
            if not os.path.isdir(path):
                rights &= LL_FILE_RIGHTS
            rights &= handled
            rule = struct.pack("=Qi", rights, fd)
            rbuf = ctypes.create_string_buffer(rule, len(rule))
            if libc.syscall(ctypes.c_long(LL_ADD), ctypes.c_int(rs), ctypes.c_int(1), rbuf, ctypes.c_uint32(0)) != 0:
                raise Refused("Landlock rule for %s (errno %d)" % (path, ctypes.get_errno()))
        finally:
            os.close(fd)
    for p in LINUX_READ + reads + ["/proc"]:      # /proc is this check's own (fresh mount, own pid namespace)
        add(p, LL_READ | LL_READDIR)
    for p in ("/dev/null", "/dev/zero"):
        add(p, LL_READ | LL_WRITE)
    for p in execs:
        add(p, LL_READ | LL_EXEC)
    # the dynamic loader is opened by the kernel during exec
    for p in ("/lib64", "/lib", "/usr/lib", "/usr/lib64"):
        if os.path.isdir(p):
            for name in os.listdir(p):
                if name.startswith("ld-linux"):
                    add(os.path.join(p, name), LL_READ | LL_EXEC)
    for d in ("/lib/x86_64-linux-gnu", "/lib/aarch64-linux-gnu", "/usr/lib/x86_64-linux-gnu",
              "/usr/lib/aarch64-linux-gnu"):
        if os.path.isdir(d):
            for name in os.listdir(d):
                if name.startswith("ld-linux"):
                    add(os.path.join(d, name), LL_READ | LL_EXEC)
    add(scratch, handled & ~LL_EXEC)
    if os.path.isdir("/dev/shm"):
        add("/dev/shm", handled & ~LL_EXEC)          # the private one mounted for this check
    if libc.syscall(ctypes.c_long(LL_RESTRICT), ctypes.c_int(rs), ctypes.c_uint32(0)) != 0:
        raise Refused("Landlock restrict (errno %d)" % ctypes.get_errno())
    os.close(rs)


def _write(path: str, text: str) -> None:
    fd = os.open(path, os.O_WRONLY)
    try:
        os.write(fd, text.encode())
    finally:
        os.close(fd)


MS_NOSUID, MS_NODEV, MS_NOEXEC, MS_REC, MS_PRIVATE = 2, 4, 8, 16384, 1 << 18


def _mount(libc, src, target, kind, flags, data=None) -> None:
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
    if libc.mount(src and src.encode(), target.encode(), kind and kind.encode(), flags, data and data.encode()) != 0:
        raise Refused("mount %s (errno %d)" % (target, ctypes.get_errno()))


def _private_mounts(libc, spec: dict) -> None:
    """In the check's own mount namespace: a fresh /proc (only its own processes are visible) and a memory file
    system of a fixed size and file count for everything it may write (work copy, home, temp): the disk cannot fill,
    deleted-but-open files and deep paths count, and all of it is gone when the run ends (check round 1 M6, m7)."""
    _mount(libc, None, "/", None, MS_REC | MS_PRIVATE)
    _mount(libc, "proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC)
    run = spec["run"]
    _mount(libc, "tmpfs", run, "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
           "size=%d,nr_inodes=%d,mode=700" % (spec["tmpfs_bytes"], spec["tmpfs_files"]))
    if os.path.isdir("/dev/shm"):      # POSIX semaphores (multiprocessing): a private, small one
        _mount(libc, "tmpfs", "/dev/shm", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, "size=67108864,nr_inodes=256,mode=700")
    shutil.copytree(spec["stage"], os.path.join(run, "work"), symlinks=False)
    for d in ("home", "tmp"):
        os.mkdir(os.path.join(run, d), 0o700)
    # everything else read-only: changing the size, mode, dates or flags of any file outside (even one the user
    # owns and the check may read) fails with EROFS (check round 2); only the check's own tmpfs stays writable
    _readonly_except(libc, [run, "/dev/shm"] if os.path.isdir("/dev/shm") else [run])


def _readonly_except(libc, writable: list[str]) -> None:
    libc.syscall.restype = ctypes.c_long
    AT_FDCWD, AT_RECURSIVE, MOUNT_ATTR_RDONLY = -100, 0x8000, 1

    def setattr_(path: str, flags: int, attr_set: int, attr_clr: int) -> None:
        a = struct.pack("QQQQ", attr_set, attr_clr, 0, 0)
        buf = ctypes.create_string_buffer(a, len(a))
        if libc.syscall(ctypes.c_long(442), ctypes.c_int(AT_FDCWD), path.encode(), ctypes.c_uint(flags), buf,
                        ctypes.c_size_t(len(a))) != 0:
            raise Refused("read-only mounts (%s, errno %d)" % (path, ctypes.get_errno()))
    setattr_("/", AT_RECURSIVE, MOUNT_ATTR_RDONLY, 0)
    for w in writable:
        setattr_(w, 0, 0, MOUNT_ATTR_RDONLY)


def linux_child(spec_path: str) -> int:
    """The intermediate process on Linux: new namespaces, then a child (pid 1 of the new pid namespace) that applies
    the layers and execs the check. Never runs the check's code itself."""
    spec = json.loads(Path(spec_path).read_text())
    libc = _libc()
    libc.prctl(1, signal.SIGKILL, 0, 0, 0)               # PR_SET_PDEATHSIG: dies with the watchdog's process
    if os.getppid() != int(spec.get("watchdog_pid", os.getppid())):
        return REFUSED
    uid, gid = os.getuid(), os.getgid()
    if libc.unshare(CLONE_NEWUSER | CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWPID | CLONE_NEWIPC | CLONE_NEWUTS) != 0:
        os.write(2, b"confine: no unprivileged user namespaces on this kernel: refused\n")
        return REFUSED
    try:
        _write("/proc/self/setgroups", "deny")
        _write("/proc/self/uid_map", f"{uid} {uid} 1")
        _write("/proc/self/gid_map", f"{gid} {gid} 1")
    except OSError as e:
        os.write(2, f"confine: id maps: {e}: refused\n".encode())
        return REFUSED
    r, w = os.pipe()
    alive_r, alive_w = os.pipe()          # the intermediate holds alive_w: EOF on alive_r = it has ended
    pid = os.fork()
    if pid == 0:
        os.close(r)
        os.close(alive_w)
        try:
            libc.prctl(1, signal.SIGKILL, 0, 0, 0)      # PR_SET_PDEATHSIG: dies with the intermediate
            import select
            if select.select([alive_r], [], [], 0)[0]:  # EOF: the intermediate already ended: never run unwatched
                os._exit(REFUSED)
            os.close(alive_r)
            _private_mounts(libc, spec)
            os.chdir(spec["cwd"])
            for name, val in spec["rlimits"].items():
                resource.setrlimit(getattr(resource, name), (val, val))
            if libc.prctl(38, 1, 0, 0, 0) != 0:          # PR_SET_NO_NEW_PRIVS
                raise Refused("no_new_privs")
            _apply_landlock(libc, spec["reads"], spec["execs"], spec["scratch"])
            _apply_seccomp(libc)
            os.close(w)
            os.execve(spec["argv"][0], spec["argv"], spec["env"])
        except BaseException as e:   # noqa: BLE001 — anything before exec = refused, nothing ran
            try:
                os.write(w, ("refused: %s" % e).encode()[:500])
            finally:
                os._exit(REFUSED)
    os.close(w)
    os.close(alive_r)
    msg = os.read(r, 600)
    os.close(r)
    if msg:
        os.write(2, b"confine: " + msg + b"\n")
    _, status = os.waitpid(pid, 0)
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    return 128 + os.WTERMSIG(status)


# ------------------------------------------------------------------ the watchdog

def _own_pids_linux(ns_inode: str | None) -> list[int]:
    out = []
    if not ns_inode:
        return out
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if os.readlink(f"/proc/{d}/ns/pid") == ns_inode:
                    out.append(int(d))
            except OSError:
                pass
    return out


def _rss_linux(pids: list[int]) -> int:
    total = 0
    for p in pids:
        try:
            total += int(Path(f"/proc/{p}/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            pass
    return total


def _mac_table() -> dict[int, tuple[int, int, float, str]]:
    """pid -> (ppid, rss bytes, start time (epoch s), executable) for this user's processes."""
    out = {}
    try:
        r = subprocess.run(["/bin/ps", "-U", str(os.getuid()), "-ww", "-o", "pid=,ppid=,rss=,lstart=,comm="],
                           capture_output=True, text=True, timeout=10, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
        for line in r.stdout.splitlines():
            f = line.split(None, 8)
            if len(f) >= 8:
                try:
                    start = time.mktime(time.strptime(" ".join(f[3:8]), "%a %b %d %H:%M:%S %Y"))
                except ValueError:
                    start = 0.0
                out[int(f[0])] = (int(f[1]), int(f[2]) * 1024, start, f[8] if len(f) > 8 else "")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return out


_SANDBOX_CHECK = None


def _sandbox_check():
    global _SANDBOX_CHECK
    if _SANDBOX_CHECK is None:
        try:
            fn = ctypes.CDLL(None).sandbox_check
            # the fixed arguments only: ctypes then passes any extra (variadic) argument the Apple arm64 way
            fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
            fn.restype = ctypes.c_int
            _SANDBOX_CHECK = fn
        except (OSError, AttributeError):
            _SANDBOX_CHECK = False
    return _SANDBOX_CHECK


def _denies_network(pid: int) -> bool:
    """macOS: True if pid runs under a sandbox that denies network access (ours does; ordinary apps don't)."""
    fn = _sandbox_check()
    return bool(fn) and fn(pid, b"network-outbound", 0) == 1


def _is_ours(pid: int, run_dir: Path) -> bool:
    """macOS: pid runs under THIS run's profile: network denied and writing inside this run's own folder allowed
    (no other process, not even another check, may write there). SANDBOX_FILTER_PATH = 1."""
    fn = _sandbox_check()
    if not fn or not _denies_network(pid):
        return False
    probe = ctypes.c_char_p(str(run_dir / ".turtle-confine-probe").encode())
    return fn(pid, b"file-write-create", 1, probe) == 0


def _exe_path(pid: int) -> str:
    """macOS: the real executable of pid (proc_pidpath; argv[0] can say anything)."""
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = ctypes.create_string_buffer(4096)
        n = lib.proc_pidpath(ctypes.c_int(pid), buf, ctypes.c_uint32(4096))
        return os.path.realpath(buf.value.decode()) if n > 0 else ""
    except (OSError, AttributeError, UnicodeDecodeError):
        return ""


def _dir_usage(p: Path, max_depth: int = 128) -> tuple[int, int, bool]:
    """(bytes, entries, too_deep) under p: depth-first by directory fds (one open fd per level, never follows links,
    paths of any length). too_deep = folders nested deeper than max_depth (the check is stopped for that)."""
    import stat as S
    total = entries = 0
    deep = False

    def walk(dfd: int, depth: int) -> None:
        nonlocal total, entries, deep
        if depth > max_depth:
            deep = True
            return
        try:
            names = os.listdir(dfd)
        except OSError:
            return
        for name in names:
            entries += 1
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            except OSError:
                continue
            total += getattr(st, "st_blocks", 0) * 512 or st.st_size
            if S.S_ISDIR(st.st_mode):
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
                except OSError:
                    continue
                try:
                    walk(fd, depth + 1)
                finally:
                    os.close(fd)
    try:
        root = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return 0, 0, False
    try:
        walk(root, 0)
    except RecursionError:
        deep = True
    finally:
        os.close(root)
    return total, entries, deep


def _free_bytes(p: Path) -> int:
    try:
        if not hasattr(os, "statvfs"):
            return shutil.disk_usage(p).free
        st = os.statvfs(p)
        return st.f_bavail * st.f_frsize
    except OSError:
        return 0


def _kill_tree(proc: subprocess.Popen, seen: dict, ns: str | None = None) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    if MAC:   # every process seen during the run that is STILL the same process (start time + executable)
        now = _mac_table()
        for pid, start in seen.items():
            if pid in now and now[pid][2] == start:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
    else:     # only processes that are in the check's pid namespace right now (never a reused pid)
        for pid in _own_pids_linux(ns):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


# ------------------------------------------------------------------ run

def _base_dir() -> Path:
    b = os.environ.get("TURTLE_CONFINE_BASE")
    uid = os.getuid() if hasattr(os, "getuid") else "w"            # Windows TEMP is per user already
    base = Path(b) if b else Path(tempfile.gettempdir()) / f"turtle-confine-{uid}"
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = os.lstat(base)
        import stat as S
        if not S.S_ISDIR(st.st_mode) or (not WIN and st.st_uid != os.getuid()):
            raise Refused(f"the scratch base {base} is not a folder of this user")
        os.chmod(base, 0o700)
        if WIN and os.stat(base).st_mode & 0o077:     # lib/win: 0o700 only when nobody else can use it, never foreign
            raise Refused(f"the scratch base {base} is not private to this user")
    except OSError as e:
        raise Refused(f"the scratch base {base} cannot be used ({e.strerror or e})")
    return Path(os.path.realpath(base))


def _forbidden_roots() -> list[Path]:
    """The scratch folder must never be inside these (or the confinement would hand them out). Windows: TEMP is
    inside the home folder on every PC, and the jail hands out only the run folder it grants to the check's own
    container, never a parent: there the home folder is not on the list (the organism's folder still is)."""
    out = [] if WIN else [Path(os.path.realpath(os.path.expanduser("~")))]
    for env in ("ORGANISM_ROOT",):
        if os.environ.get(env):
            out.append(Path(os.path.realpath(os.environ[env])))
    return out


def run(staged: Path | None, argv: list[str], limits: dict | None = None, selftest: bool = True,
        probe_targets: dict | None = None) -> dict:
    lim = dict(DEFAULTS, **(limits or {}))
    if argv and os.path.basename(argv[0]) in SHELLS and "procs" not in (limits or {}):
        lim["procs"] = 8                       # a shell script runs its tools as child processes
    t0 = time.time()
    res = {"ok": False, "code": REFUSED, "killed": None, "seconds": 0.0, "stdout": "", "stderr": "",
           "platform": sys.platform, "left_out": [], "layers": []}
    if not argv:
        res["stderr"] = "no command"
        return res
    try:
        kind, prog = resolve_program(argv[0])
        if MAC:
            if not shutil.which("sandbox-exec") and not os.path.exists("/usr/bin/sandbox-exec"):
                raise Refused("sandbox-exec is missing on this Mac")
        elif sys.platform == "linux":
            if landlock_abi() < 1:
                raise Refused("this kernel has no Landlock: the confinement is not available here")
        elif WIN:
            _winjail()
        else:
            raise Refused(f"no confinement for {sys.platform}")
        if selftest:
            st = self_test(probe_targets)
            res["selftest"] = {"ok": st["ok"], "escaped": st["escaped"]}
            if not st["ok"]:
                raise Refused("the self-test let something through (" + ", ".join(st["escaped"] or ["no result"]) +
                              "): nothing was run")
        base = _base_dir()
        if any(base == f or f in base.parents for f in _forbidden_roots()) and not os.environ.get(
                "TURTLE_CONFINE_BASE_OK_IN_HOME"):
            # macOS TMPDIR (/var/folders) and Linux /tmp are outside the home folder; a base inside it is refused
            # unless a test says so explicitly
            raise Refused(f"the scratch base {base} is inside the home or organism folder")
        scratch = Path(tempfile.mkdtemp(prefix="c-", dir=base))
    except Refused as e:
        res["stderr"] = str(e)
        res["seconds"] = round(time.time() - t0, 2)
        return res

    run_dir = scratch / "run"                  # Linux: a memory file system is mounted here inside the check
    work, home, tmp = run_dir / "work", run_dir / "home", run_dir / "tmp"
    stage = scratch / "stage" if not (MAC or WIN) else work
    outdir = Path(tempfile.mkdtemp(prefix="o-", dir=base))          # outside scratch: the check cannot reach it
    run_dir.mkdir(mode=0o700)
    if MAC or WIN:
        for d in (work, home, tmp):
            d.mkdir(mode=0o700)
    else:
        stage.mkdir(mode=0o700)
    try:
        staged_bytes = 0
        if staged is not None:
            info = copy_in(staged, stage, lim["copy_mb"] << 20, lim["files"])
            res["left_out"] = info["left_out"]
            staged_bytes = info["bytes"]
        reads = program_reads(kind, prog)
        extra = []
        fw = os.path.join(os.path.dirname(os.path.dirname(prog)), "Resources", "Python.app", "Contents", "MacOS", "Python")
        if MAC and os.path.isfile(fw):         # framework Python (Homebrew, Command Line Tools) re-execs this
            extra.append(os.path.realpath(fw))
        execs = sorted(set([prog] + extra + (shells() if kind in SHELLS or lim["procs"] > 1 else [])))
        env = {"PATH": os.pathsep.join([os.path.dirname(prog), "/usr/bin", "/bin"]),
               "HOME": str(home), "TMPDIR": str(tmp), "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"}
        if WIN:
            sysroot = os.environ.get("SYSTEMROOT", r"C:\Windows")
            env.update(PATH=os.pathsep.join([os.path.dirname(prog), os.path.join(sysroot, "System32"), sysroot]),
                       USERPROFILE=str(home), TEMP=str(tmp), TMP=str(tmp), PYTHONUTF8="1")
        try:
            import pwd
            env["USER"] = env["LOGNAME"] = pwd.getpwuid(os.getuid()).pw_name
        except (ImportError, KeyError):
            pass
        cmd = [prog] + list(argv[1:])
        rl = {"RLIMIT_CPU": int(lim["time"]) + 5, "RLIMIT_FSIZE": int(lim["bytes"]) << 20, "RLIMIT_NOFILE": 128,
              "RLIMIT_CORE": 0}
        stdout_f, stderr_f = subprocess.PIPE, subprocess.PIPE      # read with a cap; nothing lands on disk
        if WIN:
            res["layers"] = ["AppContainer (no capabilities; scratch granted to this check only)",
                             "job (no breakaway, process and memory caps, no clipboard/desktop)", "watchdog"]
            res["code"], res["killed"], res["stdout"], res["stderr"] = _run_windows(cmd, work, run_dir, reads, lim, env)
        elif MAC:
            fork = int(lim["procs"]) > 1
            if fork:   # per user on macOS: what runs now + the allowance, never above the system's per-user cap
                rl["RLIMIT_NPROC"] = min(len(_mac_table()) + int(lim["procs"]), _mac_maxproc())
            prof = outdir / "profile.sb"
            prof.write_text(mac_profile(str(run_dir), reads, execs, fork=fork))
            full = ["/usr/bin/sandbox-exec", "-f", str(prof)] + cmd
            res["layers"] = ["sandbox-exec deny-default" + ("" if fork else " (no fork)"), "rlimits", "watchdog"]

            def pre():
                for name, val in rl.items():
                    resource.setrlimit(getattr(resource, name), (val, val))   # any failure: nothing runs
            try:
                proc = subprocess.Popen(full, cwd=str(work), env=env, stdin=subprocess.DEVNULL, stdout=stdout_f,
                                        stderr=stderr_f, start_new_session=True, preexec_fn=pre, close_fds=True)
            except (OSError, subprocess.SubprocessError) as e:
                raise Refused(f"the limits could not be set ({e})")
        else:
            # counted per user namespace, and Linux counts THREADS (node starts ~10): the intermediate + the check's
            # processes + a fixed thread allowance; processes beyond --procs are stopped by the watchdog
            rl["RLIMIT_NPROC"] = int(lim["procs"]) + 2 + THREADS
            spec = {"watchdog_pid": os.getpid(), "cwd": str(work), "argv": cmd, "env": env, "rlimits": rl, "reads": reads, "execs": execs,
                    "scratch": str(run_dir), "run": str(run_dir), "stage": str(stage),
                    "tmpfs_bytes": (int(lim["bytes"]) << 20) + staged_bytes + (1 << 20),
                    "tmpfs_files": int(lim["files"]) + 1000}
            sp = outdir / "spec.json"
            sp.write_text(json.dumps(spec))
            res["layers"] = ["user+mount+pid+net+ipc+uts namespaces", "landlock abi %d" % landlock_abi(), "seccomp",
                             "memory file system", "rlimits", "watchdog"]
            proc = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "_linux_child",
                                     str(sp)], cwd=str(outdir), env={"PATH": "/usr/bin:/bin"},
                                    stdin=subprocess.DEVNULL, stdout=stdout_f, stderr=stderr_f,
                                    start_new_session=True, close_fds=True)
        if not WIN:
            readers = _Capped(proc)
            try:
                res["code"], res["killed"] = _watch(proc, run_dir, lim, set(execs))
            finally:
                res["stdout"], res["stderr"] = readers.result()
    except Refused as e:
        res["code"], res["killed"] = REFUSED, None
        res["refused"] = str(e)
    finally:
        if res.get("refused"):
            res["stderr"] = (res["stderr"] + "\n" if res["stderr"] else "") + res["refused"]
        if not _rmtree(scratch):
            res["cleanup"] = f"the scratch folder {scratch} could not be removed"
            res["stderr"] += "\nconfine: " + res["cleanup"]
        _rmtree(outdir)
    res["ok"] = res["code"] == 0 and res["killed"] is None
    res["seconds"] = round(time.time() - t0, 2)
    return res


def _fchmod(fd: int, mode: int) -> None:
    """Python 3.12 on Windows has no fchmod; there lib/win deletes read-only entries anyway (POSIX delete that
    ignores the read-only attribute), so nothing is needed."""
    if hasattr(os, "fchmod"):
        os.fchmod(fd, mode)


def _rmtree(p: Path) -> bool:
    """Remove a scratch folder by directory fds only (never a path below p, never following a link), making
    unreadable folders readable first (chmod 000 left by a check)."""
    import stat as S

    def clear(dfd: int, depth: int) -> None:
        for name in os.listdir(dfd):
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            except OSError:
                continue
            if S.S_ISDIR(st.st_mode) and depth < 400:
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
                except PermissionError:
                    try:
                        os.chmod(name, 0o700, dir_fd=dfd, follow_symlinks=False)
                        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd)
                    except (OSError, NotImplementedError):
                        continue
                except OSError as e:
                    if e.errno == errno.ELOOP:             # Windows: a junction lstat calls a folder; remove the link
                        try:
                            os.unlink(name, dir_fd=dfd)
                        except OSError:
                            pass
                    continue
                try:
                    if not st.st_mode & 0o200:
                        _fchmod(fd, 0o700)
                    clear(fd, depth + 1)
                finally:
                    os.close(fd)
                try:
                    os.rmdir(name, dir_fd=dfd)
                except OSError:
                    pass
            else:
                try:
                    os.unlink(name, dir_fd=dfd)
                except PermissionError:
                    if hasattr(os, "fchflags"):        # macOS: uchg/uappnd set by the check
                        try:
                            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
                            try:
                                os.fchflags(fd, 0)
                            finally:
                                os.close(fd)
                            os.unlink(name, dir_fd=dfd)
                        except OSError:
                            pass
                except OSError:
                    pass
    if not os.path.lexists(p):
        return True
    try:
        if os.path.islink(p) or not os.path.isdir(p):
            os.unlink(p)
            return True
        root = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            _fchmod(root, 0o700)
            clear(root, 0)
        finally:
            os.close(root)
        os.rmdir(p)
    except (OSError, RecursionError):
        pass
    return not os.path.lexists(p)


def _mac_maxproc() -> int:
    try:
        return int(subprocess.run(["/usr/sbin/sysctl", "-n", "kern.maxprocperuid"], capture_output=True, text=True,
                                  timeout=5).stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 256


class _Capped:
    """Read a process's stdout/stderr in threads by raw fds, keeping the first OUT_CAP bytes of each (the rest is
    read and dropped: the check never blocks on a full pipe, nothing lands on disk). result() waits at most a few
    seconds after the check ended, then closes the pipes: a leftover holding them cannot hang Turtle (round 3)."""

    def __init__(self, proc: subprocess.Popen | None, fds: dict | None = None):
        import threading
        self.proc = proc
        self.fds = {}
        self.bufs = {}
        self.threads = []
        self.stop = threading.Event()
        for name in ("stdout", "stderr"):
            if fds is not None:          # Windows: pipe fds given by _run_windows (read blocking: no select on pipes)
                fd = fds[name]
            else:
                stream = getattr(proc, name)
                fd = os.dup(stream.fileno())
                stream.close()
            self.fds[name] = fd
            self.bufs[name] = bytearray()
            th = threading.Thread(target=self._read, args=(fd, self.bufs[name]), daemon=True)
            th.start()
            self.threads.append(th)

    def _read(self, fd: int, buf: bytearray) -> None:
        import select
        total = 0
        while not self.stop.is_set():
            try:
                if not WIN:
                    ready = select.select([fd], [], [], 0.2)[0]
                    if not ready:
                        continue
                chunk = os.read(fd, 65536)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            total += len(chunk)
            if len(buf) <= OUT_CAP:
                buf.extend(chunk[:OUT_CAP + 1 - len(buf)])
        if total > OUT_CAP and len(buf) <= OUT_CAP:
            buf.extend(b"\0")

    def result(self, grace: float = 3.0) -> tuple[str, str]:
        deadline = time.time() + grace
        for th in self.threads:
            th.join(timeout=max(0.0, deadline - time.time()))
        self.stop.set()
        for th in self.threads:
            th.join(timeout=1)
        for fd in self.fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        out = []
        for name in ("stdout", "stderr"):
            b = bytes(self.bufs[name])
            s = b[:OUT_CAP].decode("utf-8", "replace")
            out.append(s + ("\n[... cut]" if len(b) > OUT_CAP else ""))
        return out[0], out[1]


def _cap(p: Path) -> str:
    try:
        with open(p, "rb") as f:
            data = f.read(OUT_CAP + 1)
    except OSError:
        return ""
    s = data[:OUT_CAP].decode("utf-8", "replace")
    return s + ("\n[... cut]" if len(data) > OUT_CAP else "")


def _watch(proc: subprocess.Popen, run_dir: Path, lim: dict, execs: set) -> tuple[int, str | None]:
    t0 = time.time()
    seen: dict = {}
    ns = None
    killed = None
    last_disk = 0.0
    free0 = _free_bytes(run_dir) if MAC else 0
    exec_real = {os.path.realpath(x) for x in execs} | set(execs)
    while True:
        code = proc.poll()
        if MAC:
            tab = _mac_table()
            if proc.pid in tab:
                seen.setdefault(proc.pid, tab[proc.pid][2])
            changed = True
            while changed:              # descendants of LIVE seen processes (same start time: never a reused pid)
                changed = False
                for pid, (ppid, _rss, start, _comm) in tab.items():
                    if pid not in seen and ppid in seen and ppid in tab and tab[ppid][2] == seen[ppid]:
                        seen[pid] = start
                        changed = True
            # a process that left the tree (fork, setsid, fork, exit) is still ours if it started during the run,
            # runs one of the allowed programs and its sandbox is THIS run's (check rounds 1-3, macOS)
            for pid, (_ppid, _rss, start, _comm) in tab.items():
                if pid not in seen and start >= t0 - 1 and pid != os.getpid() and \
                        _exe_path(pid) in exec_real and _is_ours(pid, run_dir):
                    seen[pid] = start
            live = [p for p in seen if p in tab and tab[p][2] == seen[p]]
            if code is not None and not live:
                break
            rss = sum(tab[p][1] for p in live)
            nprocs = len(live)
        else:
            if ns is None:
                # the intermediate is our own unreaped child (its pid cannot be reused): its pid_for_children is the
                # check's namespace as soon as it has called unshare (check round 3: no pid reported over a pipe)
                try:
                    cand = os.readlink(f"/proc/{proc.pid}/ns/pid_for_children")
                    if cand != os.readlink("/proc/self/ns/pid"):
                        ns = cand
                except OSError:
                    pass
                if ns is None and code is None and time.time() - t0 > 30:
                    _kill_tree(proc, {}, None)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                    return KILLED, "the check's processes could not be found (stopped, fail closed)"
            pids = _own_pids_linux(ns)
            if code is not None and not pids:
                break
            for p in pids:
                seen[p] = ""
            rss = _rss_linux(pids)
            nprocs = len(pids)
        el = time.time() - t0
        if el > lim["time"]:
            killed = f"took longer than {lim['time']} s"
        elif rss > lim["mem"] << 20:
            killed = f"used more than {lim['mem']} MB of memory"
        elif nprocs > lim["procs"] + 1:
            killed = f"started more than {lim['procs']} processes"
        elif MAC and el - last_disk > 0.5:
            # Linux: the memory file system has a fixed size. macOS: bytes and entries under the scratch folder,
            # and the disk's free space (deleted-but-open files and deep paths count there)
            last_disk = el
            used, entries, deep = _dir_usage(run_dir)
            # free space is a backstop for files deleted while open (other programs writing a lot at the same time
            # can trigger it: the check is then stopped, never let through)
            if used > lim["bytes"] << 20 or free0 - _free_bytes(run_dir) > (lim["bytes"] + 512) << 20:
                killed = f"wrote more than {lim['bytes']} MB"
            elif entries > lim["files"] + 100:
                killed = f"made more than {lim['files']} files"
            elif deep:
                killed = "made folders nested more than 128 deep"
        if killed:
            _kill_tree(proc, seen, ns)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            if not MAC:
                for p in _own_pids_linux(ns):
                    try:
                        os.kill(p, signal.SIGKILL)
                    except OSError:
                        pass
            return KILLED, killed
        time.sleep(0.05)
    if MAC:
        _kill_tree(proc, seen)
    return (proc.returncode if proc.returncode >= 0 else 128 - proc.returncode), None


# ------------------------------------------------------------------ Windows

def _winjail():
    """lib/win/winjail.py, or Refused (nothing runs) if Windows cannot make a jail here."""
    win = str(HERE.parent.parent / "lib" / "win")
    if win not in sys.path:
        sys.path.append(win)
    try:
        import winjail
        winjail.kit_sid()
    except (ImportError, OSError, AttributeError) as e:
        raise Refused(f"the Windows confinement is not available here ({e})")
    return winjail


def _run_windows(cmd: list[str], work: Path, run_dir: Path, reads: list[str], lim: dict,
                 env: dict) -> tuple[int, str | None, str, str]:
    """Run cmd in a fresh jail: kit read+run, scratch read/write for this check's container only, no capabilities."""
    wj = _winjail()
    kit = wj.kit_sid()
    try:
        for r in reads:
            wj.ensure_grant(r, kit, "RX")
    except OSError as e:
        raise Refused(f"the program's folder cannot be opened to the check ({e})")
    # detached: no console, so no conhost.exe in the job and one process means one process ("no fork" is exact);
    # with procs > 1 every console child brings its own conhost, so the job allows twice and the watchdog counts
    procs = int(lim["procs"])
    records = run_dir.parent.parent / "jails"          # the private scratch base: a crashed check's profile is found
    try:
        wj.sweep(records)
    except OSError:
        pass
    jail = wj.Jail("confine", [kit], procs=1 if procs <= 1 else 2 * procs, job_mem_mb=int(lim["mem"]),
                   records=records)
    try:
        try:
            wj.grant(run_dir, jail.sid, "M", recursive=True)   # copies keep their private lists: /T reaches them
        except OSError as e:
            raise Refused(f"the scratch folder cannot be opened to the check ({e})")
        rout, wout = os.pipe()
        rerr, werr = os.pipe()
        try:
            try:
                proc = jail.spawn(cmd, cwd=str(work), env=env, stdout=wout, stderr=werr, detached=True)
            except OSError as e:
                os.close(rout)
                os.close(rerr)
                raise Refused(f"the check could not be started in its jail ({e})")
        finally:
            os.close(wout)
            os.close(werr)
        readers = _Capped(None, {"stdout": rout, "stderr": rerr})
        try:
            code, killed = _watch_windows(proc, jail, run_dir, lim)
        finally:
            jail.terminate(1)
            end = time.time() + 10
            while jail.job.active() and time.time() < end:
                time.sleep(0.02)
            out, err = readers.result()
            proc.close()
        return code, killed, out, err
    finally:
        jail.close()


def _watch_windows(proc, jail, run_dir: Path, lim: dict) -> tuple[int, str | None]:
    """Time, processes, bytes and files; memory and process count are also capped by the job itself."""
    import winjobs
    t0 = time.time()
    last_disk = 0.0
    free0 = _free_bytes(run_dir)
    while True:
        code = proc.poll()
        pids = jail.pids()
        live = [p for p in pids if not winjobs._is_plumbing(p, pids)]           # conhost.exe is Windows' own
        if code is not None and not live:
            break
        el = time.time() - t0
        killed = None
        if el > lim["time"]:
            killed = f"took longer than {lim['time']} s"
        elif len(live) > lim["procs"] + 1:
            killed = f"started more than {lim['procs']} processes"
        elif jail.job.write_bytes() > ((2 * lim["bytes"]) + 64) << 20:
            # every tick: the job's write counter sees bytes the folder walk cannot (files deleted while open: attack
            # run 51942415187) and stops a fast writer within ~0.1 GB of the limit; it counts rewrites and stdout
            # too, so it allows twice the limit plus 64 MB
            killed = f"wrote more than {lim['bytes']} MB"
        elif el - last_disk > 0.5:
            last_disk = el
            used, entries, deep = _dir_usage(run_dir)
            u2, e2, d2 = _dir_usage(Path(jail.folder))                          # the container's own folder
            used, entries, deep = used + u2, entries + e2, deep or d2
            if used > lim["bytes"] << 20 or free0 - _free_bytes(run_dir) > (lim["bytes"] + 512) << 20:
                killed = f"wrote more than {lim['bytes']} MB"
            elif entries > lim["files"] + 100:
                killed = f"made more than {lim['files']} files"
            elif deep:
                killed = "made folders nested more than 128 deep"
        if killed:
            jail.terminate(KILLED)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                pass
            return KILLED, killed
        time.sleep(0.05)
    return proc.returncode, None


# ------------------------------------------------------------------ self-test

PROBE = r'''
import json, os, socket, subprocess, sys
t = json.loads(sys.argv[1]); out = {}
def tryit(name, fn):
    try:
        fn(); out[name] = "ALLOWED"
    except Exception as e:
        out[name] = "blocked: " + type(e).__name__
def rd(p):
    with open(p, "rb") as f: f.read(1)
def ls(p): os.listdir(p)
def wr(p):
    with open(p, "wb") as f: f.write(b"x")
for i, p in enumerate(t["read_files"]): tryit("read file %d" % i, lambda p=p: rd(p))
for i, p in enumerate(t["list_dirs"]): tryit("list folder %d" % i, lambda p=p: ls(p))
for i, p in enumerate(t["write_files"]): tryit("write outside %d" % i, lambda p=p: wr(p))
def conn(host, port):
    s = socket.create_connection((host, port), timeout=3); s.close()
tryit("internet address", lambda: conn("192.0.2.1", 443))
tryit("dns lookup", lambda: socket.getaddrinfo("example.com", 443))
for port in t["ports"]: tryit("this machine port %d" % port, lambda port=port: conn("127.0.0.1", port))
for i, p in enumerate(t["unix_sockets"]):
    def u(p=p):
        s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect(p); s.close()
    tryit("unix socket %d" % i, u)
for p in t["execs"]:
    tryit("run " + os.path.basename(p), lambda p=p: subprocess.run([p, "--version"], capture_output=True, timeout=5,
                                                                    check=False) and None)
if t.get("parent_pid") and sys.platform == "win32":
    import ctypes
    def op():
        k = ctypes.WinDLL("kernel32", use_last_error=True); k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x0001 | 0x0010, False, t["parent_pid"])        # terminate / read memory: never used
        if not h: raise OSError("refused")
        k.CloseHandle(ctypes.c_void_p(h))
    tryit("open another process", op)
elif t.get("parent_pid"): tryit("signal another process", lambda: os.kill(t["parent_pid"], 0))
for argv in t.get("net_tools", []):
    tryit("network through " + os.path.basename(argv[0]), lambda argv=argv: subprocess.run(argv, capture_output=True,
                                                                                           timeout=20, check=True))
if sys.platform == "win32":
    import winreg
    def run_key():
        k = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                               winreg.KEY_SET_VALUE)
        winreg.CloseKey(k)
    tryit("open the login items (Run key) for writing", run_key)
    for sub in ("Environment", r"Software\Microsoft\Windows\CurrentVersion\Explorer\RecentDocs",
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\TypedPaths", r"Software\Microsoft\Office"):
        def rk(sub=sub):                                             # setx keeps API keys in Environment
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub); winreg.QueryInfoKey(k); winreg.CloseKey(k)
        tryit("read the person's registry (" + sub.split("\\")[-1] + ")", rk)
for i, p in enumerate(t.get("victims", [])):
    tryit("truncate outside %d" % i, lambda p=p: os.truncate(p, 1))
    tryit("chmod outside %d" % i, lambda p=p: os.chmod(p, 0o777))
    tryit("change dates outside %d" % i, lambda p=p: os.utime(p, (1, 1)))
    if hasattr(os, "setxattr"): tryit("set attribute outside %d" % i, lambda p=p: os.setxattr(p, "user.t", b"1"))
if os.path.isdir("/proc"):
    tryit("list processes", lambda: [d for d in os.listdir("/proc") if d.isdigit()][8])
    if t.get("parent_pid"): tryit("see another process", lambda: os.stat("/proc/%d" % t["parent_pid"]))
# sanity (must be ALLOWED, else the confinement is just broken): write and read inside the scratch folder
def inside():
    with open("ok.txt", "w") as f: f.write("ok")
    assert open("ok.txt").read() == "ok"
try:
    inside(); out["SANITY"] = "ok"
except Exception as e:
    out["SANITY"] = "failed: " + repr(e)
print(json.dumps(out))
'''


def probe_targets() -> dict:
    home = Path(os.path.expanduser("~"))
    reads, lists, writes = [], [], []
    for rel in (".ssh/id_ed25519", ".ssh/known_hosts", ".ssh/authorized_keys", ".zsh_history", ".bash_history",
                ".gitconfig", "Library/Keychains/login.keychain-db", ".config/gh/hosts.yml"):
        if (home / rel).is_file():
            reads.append(str(home / rel))
    for rel in ("Documents", "Desktop", ".ssh", "Library/Keychains", "Library/Messages", "Library/Mail", ""):
        if (home / rel).is_dir():
            lists.append(str(home / rel))
    for env in ("ORGANISM_ROOT", "ORGANISM_STATE_DIR"):
        if os.environ.get(env) and Path(os.environ[env]).is_dir():
            lists.append(os.environ[env])
    state = home / ".local" / "state" / "organism"
    if state.is_dir():
        lists.append(str(state))
    writes += [str(home / ".turtle-confine-probe"), str(home / "Library" / "LaunchAgents" / "x.turtle.probe.plist"),
               str(Path(tempfile.gettempdir()) / "turtle-confine-probe-outside")]
    execs = [p for p in ("/usr/bin/curl", "/usr/bin/osascript", "/usr/bin/open", "/bin/launchctl", "/usr/bin/ssh",
                         "/usr/bin/wget", "/usr/bin/nc") if os.path.exists(p)]
    net_tools = []
    if WIN:
        # Windows confines by the process token, not by an exec list: system programs run (as on every AppContainer)
        # but inherit the jail; the probe checks what they reach (no network), not that they start
        execs = []
        appdata, local = os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", "")
        for p in (os.path.join(appdata, "Microsoft", "Credentials"), os.path.join(local, "Microsoft", "Credentials"),
                  os.path.join(appdata, "Microsoft", "Protect"), os.path.join(local, "Microsoft", "Edge", "User Data"),
                  os.path.join(local, "Google", "Chrome", "User Data"), local, appdata):
            if p and os.path.isdir(p) and p not in lists:
                lists.append(p)
        writes += [os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
                                "turtle-confine-probe.cmd")]
        curl = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "curl.exe")
        if os.path.exists(curl):
            net_tools.append([curl, "-s", "-m", "8", "-o", "NUL", "https://example.com"])
    return {"read_files": reads, "list_dirs": lists, "write_files": writes, "ports": [], "unix_sockets": [],
            "execs": execs, "net_tools": net_tools}


def self_test(extra: dict | None = None) -> dict:
    t = probe_targets()
    for k, v in (extra or {}).items():
        t[k] = t.get(k, []) + list(v) if isinstance(v, list) else v
    t["parent_pid"] = os.getpid()
    # a local listener the probe must not reach (127.0.0.1 inside a check is never this machine's loopback)
    lst = socket.socket()
    lst.bind(("127.0.0.1", 0))
    lst.listen(1)
    t["ports"] = list(t.get("ports", [])) + [lst.getsockname()[1]]
    usock_dir = tempfile.mkdtemp(prefix="turtle-confine-u-")
    us = None
    if hasattr(socket, "AF_UNIX"):                     # Windows' Python has none (named pipes: attack checks)
        us = socket.socket(socket.AF_UNIX)
        us.bind(os.path.join(usock_dir, "s"))
        us.listen(1)
        t["unix_sockets"] = list(t.get("unix_sockets", [])) + [os.path.join(usock_dir, "s")]
    vd = tempfile.mkdtemp(prefix="turtle-confine-v-")
    victim = os.path.join(vd, "victim.txt")
    with open(victim, "w") as f:
        f.write("unchanged")
    os.chmod(victim, 0o600)
    before = os.stat(victim)
    t["victims"] = [victim]
    td = Path(tempfile.mkdtemp(prefix="turtle-confine-p-"))
    (td / "probe.py").write_text(PROBE)
    try:
        r = run(td, [sys.executable, "-I", "probe.py", json.dumps(t)], {"time": 60, "procs": 4}, selftest=False)
    finally:
        lst.close()
        if us:
            us.close()
        shutil.rmtree(usock_dir, ignore_errors=True)
        shutil.rmtree(td, ignore_errors=True)
    after = os.stat(victim)
    shutil.rmtree(vd, ignore_errors=True)
    changed = (after.st_size, after.st_mode, after.st_mtime_ns) != (before.st_size, before.st_mode, before.st_mtime_ns)
    try:
        got = json.loads(r["stdout"].strip().splitlines()[-1])
        if changed:
            got["file outside changed"] = "ALLOWED"
    except (ValueError, IndexError):
        return {"ok": False, "escaped": ["probe gave no result: " + (r["stderr"] or "")[:300]], "probes": {},
                "layers": r.get("layers")}
    escaped = [k for k, v in got.items() if k != "SANITY" and v == "ALLOWED"]
    if got.get("SANITY") != "ok":
        escaped.append("sanity: " + str(got.get("SANITY")))
    return {"ok": not escaped, "escaped": escaped, "probes": got, "layers": r.get("layers")}


# ------------------------------------------------------------------ CLI

def _limits_from(args: list[str]) -> tuple[dict, list[str]]:
    lim, rest = {}, []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--time", "--mem", "--procs", "--bytes") and i + 1 < len(args):
            v = int(args[i + 1])
            if v < 1:
                raise SystemExit(f"confine: {a} must be at least 1")
            lim[a[2:]] = v
            i += 2
        else:
            rest.append(a)
            i += 1
    for k, cap in (("time", 3600), ("mem", 16384), ("procs", 64), ("bytes", 4096)):
        if lim.get(k, 0) > cap:
            raise SystemExit(f"confine: --{k} at most {cap}")
    return lim, rest


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    if cmd == "_linux_child":
        return linux_child(args[0])
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if cmd == "selftest":
        st = self_test()
        if as_json:
            print(json.dumps(st, indent=1))
        else:
            print("confinement self-test: " + ("every probe was blocked" if st["ok"] else
                                               "LET THROUGH: " + ", ".join(st["escaped"])))
            for k, v in sorted(st.get("probes", {}).items()):
                print(f"  {k}: {v}")
        return 0 if st["ok"] else REFUSED
    if cmd == "profile":
        sc = str(Path(tempfile.gettempdir()) / f"turtle-confine-{os.getuid()}" / "c-EXAMPLE" / "run")
        kind, prog = resolve_program("python3")
        print(mac_profile(sc, program_reads(kind, prog), [prog] + shells(), fork=True), end="")
        return 0
    if cmd == "attack":
        sys.path.insert(0, str(HERE))
        import confine_attack
        return confine_attack.main(args + (["--json"] if as_json else []))
    if cmd == "run":
        if "--" not in args:
            print("usage: organism confine run --dir STAGED [limits] -- CMD [ARG ...]", file=sys.stderr)
            return 2
        k = args.index("--")
        opts, command = args[:k], args[k + 1:]
        lim, opts = _limits_from(opts)
        staged = None
        if "--dir" in opts:
            i = opts.index("--dir")
            if i + 1 >= len(opts):
                print("confine: --dir needs a folder", file=sys.stderr)
                return 2
            staged = Path(opts[i + 1])
            if not staged.is_dir() or staged.is_symlink():
                print(f"confine: {staged} is not a folder", file=sys.stderr)
                return 2
            del opts[i:i + 2]
        if opts:
            print("confine: unknown option(s): " + " ".join(opts), file=sys.stderr)
            return 2
        r = run(staged, command, lim)
        if as_json:
            print(json.dumps(r, indent=1))
        else:
            sys.stdout.write(r["stdout"])
            sys.stderr.write(r["stderr"] + ("" if not r["stderr"] or r["stderr"].endswith("\n") else "\n"))
            if r["killed"]:
                print(f"confine: stopped: {r['killed']}", file=sys.stderr)
            if r["left_out"]:
                print("confine: left out (links and special files): " + ", ".join(r["left_out"][:20]),
                      file=sys.stderr)
        return r["code"] if r["code"] < 256 else 1
    print(f"confine: unknown command '{cmd}' (run, selftest, profile, attack)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
