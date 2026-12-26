"""W4c-4 measurement (not a gate): run 52025333167 — after the review r1 token hardening (every privilege deleted incl.
bypass traverse, Administrators deny-only, logon SID out of the restricting list), a turn cannot open NUL nor start
OpenCode. Which of the three does it? Each variant: open NUL, a child with ignored stdio, OpenCode --version.
One JSON object."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winjail as wj  # noqa: E402
import winturn  # noqa: E402

CHILD = r'''
import os, subprocess, sys
out = {}
try:
    open(os.devnull, "w").write("x"); out["nul"] = "ok"
except OSError as e:
    out["nul"] = "refused %r" % (e,)
try:
    r = subprocess.run([sys.executable, "-I", "-S", "-c", "print(1)"], stdin=subprocess.DEVNULL, capture_output=True)
    out["child"] = "ok %s" % r.stdout.strip()
except OSError as e:
    out["child"] = "refused %r" % (e,)
try:
    r = subprocess.run([sys.argv[1], "--version"], capture_output=True, text=True, timeout=60)
    out["opencode"] = "rc %d %s" % (r.returncode, (r.stdout + r.stderr).strip()[-200:])
except Exception as e:
    out["opencode"] = "refused %r" % (e,)
import json; print(json.dumps(out))
'''


def main() -> int:
    R = {}
    h = Path(os.environ.get("TEMP", "C:\\Temp")) / ("w4tok-" + os.urandom(3).hex())
    root = h / "Turtle"
    root.mkdir(parents=True)
    py = str(KIT / ".tools" / "python" / "python.exe")
    oc = str(KIT / ".tools" / "opencode" / "opencode.exe")
    for v in ("", "keep_traverse", "logon", "admin_enabled", "keep_traverse,logon", "keep_traverse,logon,admin_enabled"):
        os.environ["TURTLE_TOKEN_TRY"] = v
        try:
            rc, out = winturn.probe_in_turn_jail(root, h, KIT, "measure-token", [py, "-I", "-S", "-c", CHILD, oc], [],
                                                 home=h)
            R[v or "hardened"] = f"rc={rc} {out.strip()[-700:]}"
        except Exception as e:      # noqa: BLE001
            R[v or "hardened"] = f"failed {e!r}"
    os.environ.pop("TURTLE_TOKEN_TRY", None)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
