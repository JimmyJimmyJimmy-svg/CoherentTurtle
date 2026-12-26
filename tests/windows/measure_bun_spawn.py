"""W4c-2 measurement (not a gate): runs 52015134229/52015946031 — under the turn's restricted token OpenCode's first
child start fails with "EPERM uv_spawn" (git or cmd.exe) as soon as the organism is a git repository, while Python's
child starts in the same jail work (5 flag sets x 7 folders). OpenCode is a Bun program; BUN_BE_BUN=1 makes it run
plain JavaScript. This runs the same spawn calls under: outside (control), the turn's jail, and jail variants
(no own desktop, no nested breakaway job, the person's SID among the restricting SIDs). One JSON object.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winjail as wj  # noqa: E402
import winturn  # noqa: E402

JS = r'''
const cp = require("child_process");
const out = {};
const tries = {
  bun_pipe: () => { const r = Bun.spawnSync({cmd: ["cmd.exe", "/d", "/c", "echo hi"], stdout: "pipe", stderr: "pipe"}); return "exit " + r.exitCode + " " + r.stdout.toString().trim(); },
  bun_ignore: () => { const r = Bun.spawnSync({cmd: ["cmd.exe", "/d", "/c", "echo hi"], stdin: "ignore", stdout: "ignore", stderr: "ignore"}); return "exit " + r.exitCode; },
  bun_inherit: () => { const r = Bun.spawnSync({cmd: ["cmd.exe", "/d", "/c", "echo hi"], stdout: "inherit", stderr: "inherit"}); return "exit " + r.exitCode; },
  bun_hidden: () => { const r = Bun.spawnSync({cmd: ["cmd.exe", "/d", "/c", "echo hi"], stdout: "pipe", windowsHide: true}); return "exit " + r.exitCode; },
  node_sync: () => { const r = cp.spawnSync("cmd.exe", ["/d", "/c", "echo hi"]); return r.error ? "error " + r.error.code + " " + r.error.syscall + " errno " + r.error.errno : "exit " + r.status; },
  node_hidden: () => { const r = cp.spawnSync("cmd.exe", ["/d", "/c", "echo hi"], {windowsHide: true}); return r.error ? "error " + r.error.code + " " + r.error.syscall + " errno " + r.error.errno : "exit " + r.status; },
  python: () => { const r = Bun.spawnSync({cmd: [process.env.TURTLE_PY, "-I", "-S", "-c", "print(1)"], stdout: "pipe"}); return "exit " + r.exitCode; },
};
for (const [k, f] of Object.entries(tries)) {
  try { out[k] = f(); } catch (e) { out[k] = "throw " + (e.code || "") + " " + (e.syscall || "") + " errno " + (e.errno || "") + " " + String(e.message).slice(0, 200); }
}
const p = Bun.spawn({cmd: ["cmd.exe", "/d", "/c", "echo hi"], stdout: "pipe"});
p.exited.then(c => { out.bun_async = "exit " + c; console.log(JSON.stringify(out)); }).catch(e => { out.bun_async = "throw " + e; console.log(JSON.stringify(out)); });
'''


def run_in(t, argv, env, cwd) -> str:
    r, w = os.pipe()
    try:
        p = t.spawn(argv, cwd=cwd, env=env, stdout=w, stderr=w)
    finally:
        os.close(w)
    buf: list = []
    th = threading.Thread(target=lambda: buf.append(os.fdopen(r, "rb").read()), daemon=True)
    th.start()
    try:
        rc = p.wait(90)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    t.close()
    th.join(5)
    return f"rc={rc} " + b"".join(buf).decode("utf-8", "replace").strip()[-1500:]


def main() -> int:
    R: dict = {}
    h = Path(tempfile.mkdtemp(prefix="w4bun-"))
    root = h / "Turtle"
    root.mkdir()
    (root / "probe.js").write_text(JS, encoding="utf-8")
    oc = str(KIT / ".tools" / "opencode" / "opencode.exe")
    py = str(KIT / ".tools" / "python" / "python.exe")
    env = dict(os.environ, BUN_BE_BUN="1", TURTLE_PY=py, TEMP=str(h), TMP=str(h))
    argv = [oc, str(root / "probe.js")]
    r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=120, cwd=str(root))
    R["outside"] = f"rc={r.returncode} {(r.stdout + r.stderr).strip()[-1500:]}"
    ts, ks = winturn.grants(wj, "measure-bun", root, KIT, [])
    variants = {"jail": {}, "no_desktop": {"desktop": False}, "no_inner_job": {"inner_breakaway": False},
                "user_restricting": {"_extra": [wj.user_sid()]}}
    for name, kw in variants.items():
        extra = [ks, *kw.pop("_extra", [])]
        try:
            t = wj.TokenJail("measure.bun", ts, extra, str(h / ("tmp-" + name)), **kw)
            R[name] = run_in(t, argv, dict(env, TEMP=str(h / ("tmp-" + name))), str(root))
        except Exception as e:      # noqa: BLE001
            R[name] = f"failed {e!r}"
    shutil.rmtree(h, ignore_errors=True)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
