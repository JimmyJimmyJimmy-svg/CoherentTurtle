"""Measurement (not a gate): where reading another process's environment fails (test_win_jobs
test_backend_and_records flakes: environ() of a live child is sometimes None, runs 51962545043, 51964244263,
51965042415, 51965448694). First result (run 51965865873): these steps 6000/6000 ok while winproc.params() gave no
environment 6/6000 on the same children: the fault is in params()' own path (open item, W1). Starts 30 children like the test (env with ORGANISM_TURN), reads each 200 times through
winproc's own steps and counts which step failed. Prints one JSON object."""
from __future__ import annotations

import collections
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "lib")]
import winproc as W  # noqa: E402


def step(pid: int) -> str:
    hp = W._open(pid, W.QUERY | W.VM_READ)
    if not hp:
        return f"open:{ctypes.get_last_error() or ctypes.GetLastError()}"
    try:
        pbi = W.PBI()
        st = W.NtQIP(hp, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None)
        if st < 0 or not pbi.PebBaseAddress:
            return f"pbi:{st & 0xFFFFFFFF:#x}"
        pp = W._ptr(hp, pbi.PebBaseAddress + 0x20)
        if not pp:
            return "params-ptr"
        envp, envn = W._ptr(hp, pp + 0x80), W._ptr(hp, pp + 0x3F0)
        if not envp:
            return "env-ptr"
        if not envn:
            return "env-size-0"
        raw = W._read(hp, envp, min(envn, 1 << 22), partial=True)
        if raw is None:
            return "read-none"
        if "\0\0" not in raw[: len(raw) - len(raw) % 2].decode("utf-16-le", "replace"):
            return f"no-end(len {len(raw)} of {envn})"
        return "ok"
    finally:
        W.CloseHandle(hp)


def main() -> int:
    counts: collections.Counter[str] = collections.Counter()
    whole_none = 0
    fails: list = []
    for _ in range(30):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             env={**os.environ, "ORGANISM_TURN": "wt/abc"})
        try:
            t0 = time.time()
            for _ in range(200):
                counts[step(p.pid)] += 1
                n0 = len(W.FAILS)
                pr = W.params(p.pid)
                if pr is None or pr.get("env") is None:
                    whole_none += 1
                    fails.append({"pr_none": pr is None, "why": [list(map(str, f[1:])) for f in W.FAILS[n0:]] or
                                  "no note", "step_after": step(p.pid)})
            counts["_seconds"] += int((time.time() - t0) * 1000)
        finally:
            p.kill()
            p.wait(10)
    print(json.dumps({"steps": counts, "params_env_none": whole_none, "fails": fails[:20], "reads": 30 * 200}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
