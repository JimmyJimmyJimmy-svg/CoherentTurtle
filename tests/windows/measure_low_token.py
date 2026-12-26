"""W4c-3 measurement (not a gate). A restricting-SID token cannot host OpenCode: a new named pipe's access list is
fixed (SYSTEM, Administrators, owner: full; Everyone: read; runs 52017137539..52019417593), so libuv's piped child
starts fail (EPERM). Mac parity design: the Mac turn sandbox allows everything except writes outside allowed folders
and reads of PRIVATE folders/keys. Windows: integrity LOW (writes only where Turtle put a low label) + a restricting
list = the person's own SIDs + the turn SID (passes where the person passes) so DENY entries naming the turn SID
close private files and PRIVATE folders. Checks: Bun piped spawns, OpenCode in a git repository, writes, denied
reads (inherited deny over files made before it), an explicitly granted folder inside a denied one, Credential
Manager, the person's processes. One JSON object.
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
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle"), str(KIT / "tests" / "windows")]
import winjail as wj  # noqa: E402
import winsecret  # noqa: E402

JS = r'''
const out = {};
const C = ["cmd.exe", "/d", "/c", "echo hi"];
const fmt = e => "throw " + (e.code || "") + " " + String(e.message).slice(0, 120);
try { const r = Bun.spawnSync({cmd: C, stdout: "pipe", stderr: "pipe"}); out.sync_pipe = "exit " + r.exitCode + " " + r.stdout.toString().trim(); } catch (e) { out.sync_pipe = fmt(e); }
(async () => {
  try { const p = Bun.spawn({cmd: C, stdin: "pipe", stdout: "pipe"}); out.async_pipe = "exit " + await p.exited; } catch (e) { out.async_pipe = fmt(e); }
  try { const p = Bun.spawn({cmd: ["git", "status", "--short"], stdout: "pipe", stderr: "pipe"}); const t = await new Response(p.stderr).text(); out.git = "exit " + await p.exited + " " + t.slice(0, 200); } catch (e) { out.git = fmt(e); }
  console.log(JSON.stringify(out));
})();
'''


def run_in(t, argv, env, cwd, timeout=120) -> str:
    r, w = os.pipe()
    try:
        p = t.spawn(argv, cwd=cwd, env=env, stdout=w, stderr=w)
    finally:
        os.close(w)
    buf: list = []
    th = threading.Thread(target=lambda: buf.append(os.fdopen(r, "rb").read()), daemon=True)
    th.start()
    try:
        rc = p.wait(timeout)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    t.close()
    th.join(5)
    return f"rc={rc} " + b"".join(buf).decode("utf-8", "replace").strip()[-2500:]


def main() -> int:
    R: dict = {}
    h = Path(tempfile.mkdtemp(prefix="w4low-"))
    root, docs, medium = h / "Turtle", h / "Documents", h / "medium"
    for d in (root, docs, medium):
        d.mkdir()
    (docs / "before.txt").write_text("made before the deny")
    gitexe = str(KIT / ".tools" / "git" / "cmd" / "git.exe")
    subprocess.run([gitexe, "init", "-q", str(root)], check=False)
    subprocess.run([gitexe, "config", "--global", "--add", "safe.directory", "*"], check=False)
    ts, ks = wj.turn_sid("measure-low"), wj.turn_kit_sid()
    wj.set_low_label(root)
    (docs / "proj").mkdir()
    wj.add_ace(docs, ts, "FA", deny=True)                       # PRIVATE folder: closed to turns
    wj.add_ace(docs / "proj", ts, "FA")                         # a folder the person granted inside it
    wj.set_low_label(docs / "proj")
    (docs / "after.txt").write_text("made after the deny")
    priv = h / "second-secret.test"
    priv.write_bytes(os.urandom(16))
    wj.add_ace(priv, ks, "FA", inherit=False, deny=True)        # a Turtle private file: closed to every turn
    target = "Coherent Turtle test/" + os.urandom(4).hex()
    winsecret.cred_put(target, b"sk-low-" + os.urandom(6).hex().encode())
    spec = {"cred_targets": [target], "read_refused": [str(docs / "before.txt"), str(docs / "after.txt"), str(priv)],
            "read_ok": [str(KIT / "bin" / "organism.py")], "write_ok": [str(root), str(docs / "proj")],
            "write_refused": [str(medium), str(docs)], "process_refused": [os.getpid()], "desktop": True,
            "child_nul": True}
    sp = root / "probe-spec.json"
    sp.write_text(json.dumps(spec))
    py = str(KIT / ".tools" / "python" / "python.exe")
    oc = str(KIT / ".tools" / "opencode" / "opencode.exe")
    (root / "probe.js").write_text(JS, encoding="utf-8")
    home = root / ".organism" / "agent-home"
    for sub in ("data", "state", "cache", "config"):
        (home / sub / "opencode").mkdir(parents=True, exist_ok=True)
    tmp = home / "tmp"
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), BUN_BE_BUN="1",
               PATH=str(Path(gitexe).parent) + os.pathsep + os.environ["PATH"])
    groups = [x for x in wj.own_sids() if x != wj.user_sid()]
    variants = {"own_sids": None, "groups_ba": [*groups, "S-1-5-32-544"], "groups": groups}
    R["groups"] = groups
    try:
        for name, rl in variants.items():
            R["probe_" + name] = run_in(wj.TokenJail("m.low", ts, [ks], str(tmp), low=True, restricting=rl),
                                        [py, "-I", "-S", str(KIT / "tests" / "windows" / "probe_turn.py"), str(sp)],
                                        env, str(root))
            R["bun_" + name] = run_in(wj.TokenJail("m.low", ts, [ks], str(tmp), low=True, restricting=rl),
                                      [oc, str(root / "probe.js")], env, str(root))
        rl = variants["groups_ba"]
        R["probe"] = run_in(wj.TokenJail("m.low", ts, [ks], str(tmp), low=True, restricting=rl),
                            [py, "-I", "-S", str(KIT / "tests" / "windows" / "probe_turn.py"), str(sp)], env, str(root))
        oenv = dict(env, OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1",
                    OPENCODE_DISABLE_LSP_DOWNLOAD="1", XDG_DATA_HOME=str(home / "data"),
                    XDG_STATE_HOME=str(home / "state"), XDG_CACHE_HOME=str(home / "cache"),
                    XDG_CONFIG_HOME=str(home / "config"), HOME=str(home), USERPROFILE=str(home))
        oenv.pop("BUN_BE_BUN")
        out = run_in(wj.TokenJail("m.low", ts, [ks], str(tmp), low=True, restricting=rl),
                     [oc, "run", "--print-logs", "--log-level", "INFO", "say hi"], oenv, str(root), 150)
        R["opencode_run_gitrepo"] = "\n".join(x for x in out.splitlines() if "rror" in x or "EPERM" in x or "rc=" in x
                                              or "exiting" in x or "fromDirectory" in x)[-1500:]
    finally:
        winsecret.cred_delete(target)
    shutil.rmtree(h, ignore_errors=True)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
