"""portable.py — the two util-linux commands the toolkit's shell scripts use, for systems without them (macOS).
Stdlib only. Linux keeps using flock(1) and setsid(1); scripts call this only when those commands are missing.

  portable.py flock FD SECONDS     take an exclusive flock on the already-open descriptor FD (inherited from the
                                   calling shell), waiting up to SECONDS. The lock belongs to the open file, so it stays
                                   held by the shell after this process exits. Exit 1 on timeout.
  portable.py setsid CMD [ARG...]  run CMD as the leader of a new session (like setsid(1)): same pid, own process group
  portable.py hold FILE PID SECONDS OKFILE
                                   Windows (Git for Windows' bash): a shell's descriptors are not a native program's, and
                                   a Windows lock ends with the process that took it. So this process takes the lock on
                                   FILE (waiting up to SECONDS), creates OKFILE, and keeps the lock until process PID
                                   (the shell's Windows pid) has ended. On timeout it creates OKFILE.fail and exits 1.
"""
from __future__ import annotations

import fcntl
import os
import sys
import time


def main(a: list[str]) -> int:
    if len(a) >= 3 and a[0] == "flock":
        fd, end = int(a[1]), time.time() + float(a[2])
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return 0
            except BlockingIOError:
                if time.time() >= end:
                    return 1
                time.sleep(0.1)
            except OSError as e:
                print(f"portable.py flock: descriptor {fd}: {e}", file=sys.stderr)
                return 1
    if len(a) >= 5 and a[0] == "hold":
        path, pid, end, ok = a[1], int(a[2]), time.time() + float(a[3]), a[4]
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() >= end:
                    open(ok + ".fail", "w").close()
                    return 1
                time.sleep(0.1)
        open(ok, "w").close()
        while True:                      # held while the shell lives (os.kill(pid, 0): lib/win's existence check)
            try:
                os.kill(pid, 0)
            except OSError:
                return 0
            time.sleep(0.5)
    if len(a) >= 2 and a[0] == "setsid":
        try:
            os.setsid()
        except OSError:          # already a group leader: carry on in this session (bash's background jobs are not)
            pass
        try:
            os.execvp(a[1], a[1:])
        except OSError as e:
            print(f"portable.py setsid: {a[1]}: {e}", file=sys.stderr)
            return 127
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
