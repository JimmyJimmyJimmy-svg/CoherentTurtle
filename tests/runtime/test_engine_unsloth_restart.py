#!/usr/bin/env python3
"""'Use my Unsloth server' survives Unsloth Studio stopping and restarting its model on a new port with a new key
(check M1, engine fit 2): the turtle says plainly that Unsloth's server is not running (C1, no start command, no hold),
then finds the new server without anyone running `organism model ready`. Hermetic: fake llama-server, temp HOME.
python3 tests/runtime/test_engine_unsloth_restart.py
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "tests" / "runtime"))
import test_engine_fit2 as TE  # noqa: E402

N, FAILS = 0, []


def check(name, cond, detail=""):
    global N
    N += 1
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  [{str(detail)[:300]}]"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    TE.PORT = 18691
    TE.setup()
    W = TE.W
    os.environ.update({k: v for k, v in TE.env().items()
                       if k.startswith(("SEEDLING_", "XDG_", "ORGANISM_MACHINE")) or k == "HOME"})
    sys.path[:0] = [str(KIT / "core" / "model"), str(KIT / "core" / "turtle"), str(KIT / "lib"),
                    str(KIT / "core" / "registry"), str(KIT / "core" / "pillars")]
    import model as M
    org = W / "org"
    os.environ["ORGANISM_ROOT"] = str(org)
    H = W / "home"
    ub = H / ".unsloth" / "llama.cpp" / "build" / "bin" / "llama-server"
    ub.parent.mkdir(parents=True, exist_ok=True)
    ub.write_text(TE.FAKE)
    ub.chmod(0o755)
    auth = H / ".unsloth" / "studio" / "auth"
    auth.mkdir(parents=True, exist_ok=True)
    procs = []

    def start_unsloth(port, keyname, key):
        kf = auth / keyname
        kf.write_text(key + "\n")
        p = subprocess.Popen([sys.executable, str(ub), "-m", str(W / "q.gguf"), "--port", str(port), "--alias",
                              "unsloth/Qwen4-35B-A3B-GGUF", "--fit", "on", "--api-key-file", str(kf), "-c", "209408"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        procs.append(p)
        time.sleep(1.5)
        return p

    try:
        u1 = start_unsloth(18711, "llama_api_key_a", "key-AAAA-1111")
        r = TE.run("use", "unsloth")
        check("use unsloth", r.returncode == 0, r.stdout + r.stderr)
        import turtle as T
        cfg = T.cfg_of(org)
        cfg["model_start_timeout"] = 20
        check("ready while Unsloth runs", T.ensure_model(org, "open:engine", T.env_values(org), cfg) is None)
        os.killpg(u1.pid, signal.SIGTERM)
        u1.wait()
        why = T.ensure_model(org, "open:engine", T.env_values(org), cfg) or ""
        check("Unsloth stopped: the reason says Unsloth's server is not running (not 'set model_start')",
              "Unsloth" in why and "model_start" not in why, why)
        check("Unsloth stopped: C1 written with fix choose_model",
              (M.engine_problem(org) or {}).get("fix") == "choose_model", M.engine_problem(org))
        start_unsloth(18712, "llama_api_key_b", "key-BBBB-2222")
        check("Unsloth restarted on a new port and key: found again without `organism model ready`",
              T.ensure_model(org, "open:engine", T.env_values(org), cfg) is None)
        eps = json.loads((org / ".organism" / "open_endpoints.json").read_text())["endpoints"]["engine"]
        check("the endpoint follows the new port", eps["base_url"].endswith(":18712/v1"), eps["base_url"])
        check("C1 cleared once ready", M.engine_problem(org) is None, M.engine_problem(org))
    finally:
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
        import shutil
        shutil.rmtree(W, ignore_errors=True)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
