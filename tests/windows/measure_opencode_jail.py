"""W4c measurement (not a gate): OpenCode 1.19.6 in a turn's jail. Run 52006679248: it stops at start with
"EPERM: operation not permitted, lstat 'C:\\'" (an AppContainer may not read the drive's root folder; a person's PC
grants it no more than the runner does). Which start step walks there, and what avoids it without admin:

  v  opencode --version
  a  opencode run (no model needed to reach the error) from the organism folder
  b  as a, with every XDG folder (data, state, cache, config) inside the organism
  c  as b, the organism reached through a subst drive (its root IS the organism folder; per user, no admin)
One JSON object.  python measure_opencode_jail.py <kit>
"""
from __future__ import annotations

import json
import os
import shutil
import string
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import winturn  # noqa: E402

OC = str(KIT / ".tools" / "opencode" / "opencode.exe")


def run(root: Path, state: Path, argv: list[str], env_extra: dict, cwd: str | None = None) -> str:
    env = dict(os.environ, **env_extra)
    t = winturn.start(root, state, KIT, "measureoc", argv, env, [], [], False, cwd=cwd)
    out = []
    import threading
    th = threading.Thread(target=lambda: out.append(t.stdout.read()), daemon=True)
    th.start()
    try:
        rc = t.wait(120)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    t.close()
    th.join(5)
    return f"rc={rc} " + b"".join(out).decode("utf-8", "replace")[-1800:]


def main() -> int:
    R: dict = {}
    h = Path(tempfile.mkdtemp(prefix="w4oc-"))
    root, state = h / "Turtle", h / "state"
    root.mkdir()
    state.mkdir()
    base = {"OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_LSP_DOWNLOAD": "1"}
    R["v"] = run(root, state, [OC, "--version"], base)
    R["a"] = run(root, state, [OC, "run", "--print-logs", "--log-level", "DEBUG", "say hi"], base)
    x = root / ".xdg"
    xdg = {"XDG_DATA_HOME": str(x / "data"), "XDG_STATE_HOME": str(x / "state"), "XDG_CACHE_HOME": str(x / "cache"),
           "XDG_CONFIG_HOME": str(x / "config"), "HOME": str(root), "USERPROFILE": str(root)}
    for d in list(xdg.values())[:4]:
        Path(d, "opencode").mkdir(parents=True, exist_ok=True)
    R["b"] = run(root, state, [OC, "run", "--print-logs", "--log-level", "DEBUG", "say hi"], {**base, **xdg})
    used = {p[0] for p in subprocess.run(["subst"], capture_output=True, text=True).stdout.splitlines() if p}
    letter = next((c for c in "TUVWXYZ" if f"{c}:" not in used and not os.path.exists(f"{c}:\\")), None)
    if letter:
        r = subprocess.run(["subst", f"{letter}:", str(root)], capture_output=True, text=True)
        R["c_subst"] = f"{letter}: rc={r.returncode} {r.stdout}{r.stderr}".strip()
        try:
            dx = Path(f"{letter}:\\") / ".xdg"
            xdg2 = {"XDG_DATA_HOME": str(dx / "data"), "XDG_STATE_HOME": str(dx / "state"),
                    "XDG_CACHE_HOME": str(dx / "cache"), "XDG_CONFIG_HOME": str(dx / "config"),
                    "HOME": f"{letter}:\\", "USERPROFILE": f"{letter}:\\"}
            R["c"] = run(root, state, [OC, "run", "--print-logs", "--log-level", "DEBUG", "say hi"],
                         {**base, **xdg2}, cwd=f"{letter}:\\")
        finally:
            subprocess.run(["subst", f"{letter}:", "/D"], capture_output=True)
    # e: is the NUL device closed to an AppContainer? (libuv opens it for every ignored stdio)
    py = str(KIT / ".tools" / "python" / "python.exe")
    R["e_nul_in_appcontainer"] = run(root, state, [py, "-I", "-S", "-c",
                                                   "import os\ntry:\n open(os.devnull,'w').write('x'); print('nul ok')\n"
                                                   "except OSError as e: print('nul', e)"], base)
    # d: OpenCode under a restricted token (measure_turn_shell.py) from the subst drive, its folders on it
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import measure_turn_shell as mts
    letter = next((c for c in "TUVWXYZ" if not os.path.exists(f"{c}:\\")), None)
    if letter and subprocess.run(["subst", f"{letter}:", str(root)], capture_output=True).returncode == 0:
        try:
            turn_sid = "S-1-9-" + "-".join(str(int.from_bytes(os.urandom(4), "little")) for _ in range(4))
            mts.add_ace(str(root), turn_sid)
            mts.add_ace(str(KIT), turn_sid, "0x1200a9")
            dx = f"{letter}:\\.xdg"
            env = {k: os.environ[k] for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "LOCALAPPDATA",
                                              "APPDATA", "PROGRAMDATA") if k in os.environ}
            env.update(base, HOME=f"{letter}:\\", USERPROFILE=f"{letter}:\\", TEMP=f"{letter}:\\", TMP=f"{letter}:\\",
                       XDG_DATA_HOME=dx + "\\data", XDG_STATE_HOME=dx + "\\state", XDG_CACHE_HOME=dx + "\\cache",
                       XDG_CONFIG_HOME=dx + "\\config", PATH=os.environ.get("SYSTEMROOT", "C:\\Windows") + "\\System32")
            # in_restricted has no cwd: run through cmd /c cd
            R["d_restricted"] = mts.in_restricted([os.environ.get("COMSPEC", "cmd.exe"), "/c", f"cd /d {letter}:\\ && "
                                                   f"\"{OC}\" run --print-logs --log-level INFO \"say hi\""],
                                                  turn_sid, env)[-1500:]
        finally:
            subprocess.run(["subst", f"{letter}:", "/D"], capture_output=True)
    shutil.rmtree(h, ignore_errors=True)
    print(json.dumps(R, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
