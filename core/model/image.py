#!/usr/bin/env python3
"""image.py — pictures from open-weight image models, made on this machine as one step of the turtle's work.

  organism image models [--json]           image models you can use: their parts found on this machine (e.g. what
                                           Unsloth downloaded), parts missing, whether this machine can run them
  organism image get <id>                  download the missing parts (pinned, sha256 checked, resumable); parts
                                           already on this machine are used in place, never copied
  organism image ask --prompt TEXT [--model ID] [--width N] [--height N] [--steps N] [--seed N] [--negative TEXT]
                    [--cfg N] [--name NAME]
                                           (inside a turn) ask the turtle for a picture: it is made as its own step,
                                           with the text model unloaded, and the member that asked gets a turn with it
  organism image jobs [--json]             pictures asked for, being made, made
  organism image make --prompt TEXT [same options] [--out FILE.png] [--json]
                                           make one now, in the foreground (the owner's shell; the turtle uses this)

Engine: stable-diffusion.cpp's sd-cli (MIT; lib/install/engines.lock, downloaded on first use, Metal on Apple
silicon, macOS 26 or later). Models: lib/install/models.json "image_models" (parts + the defaults their makers
publish). Downloaded parts go to $SEEDLING_DATA_HOME/models/images/<id>/. Pictures go to the asking member's folder,
images/<UTC>-<words>.png, with a .json beside it (prompt, settings, model, seconds, memory). Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "lib"), str(KIT / "core" / "turtle"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402
import model as modelmod  # noqa: E402
import found as foundmod  # noqa: E402

SD = modelmod.SD
MIN_PART = 50 * 1024 * 1024
MAX_DEPTH = 8
LIMITS = {"width": (256, 2048), "height": (256, 2048), "steps": (1, 60), "cfg_scale": (0.0, 20.0)}
PROMPT_MAX = 4000


# ------------------------------------------------------------------ catalog + parts on this machine
def image_catalog() -> list[dict]:
    f = Path(os.environ.get("SEEDLING_MODELS_CATALOG") or KIT / "lib" / "install" / "models.json")
    return json.loads(f.read_text()).get("image_models") or []


def entry(mid: str | None) -> dict:
    cat = image_catalog()
    if not cat:
        raise SystemExit("no image models are listed in this toolkit")
    if mid is None:
        return cat[0]
    for e in cat:
        if e["id"] == mid:
            return e
    raise SystemExit(f"no image model '{mid}' (organism image models)")


def own_dir(mid: str) -> Path:
    return modelmod.models_dir() / "images" / mid


def _walk(top: Path):
    """Files under top (links to files included: the Hugging Face cache keeps snapshots as links into blobs)."""
    base = len(top.parts)
    for d, dirs, files in os.walk(top, followlinks=False):
        if len(Path(d).parts) - base >= MAX_DEPTH:
            dirs[:] = []
        dirs[:] = [x for x in dirs if x not in ("blobs", ".git", "node_modules", "__pycache__")]
        for f in files:
            yield Path(d) / f


def find_parts(e: dict, extra: list[str] | None = None) -> dict:
    """part -> {path, source} for every part of image model e on this machine, or None when missing. Our own
    downloads first, then the places other model apps keep files (found.places); the exact pinned file name wins,
    then the smallest file that matches (less memory)."""
    out: dict = {}
    places = [("downloaded", own_dir(e["id"]))] + foundmod.places(extra)
    pats = {k: re.compile(p["match"], re.I) for k, p in e["parts"].items()}
    cands: dict[str, list] = {k: [] for k in e["parts"]}
    for label, top in places:
        if not top.is_dir():
            continue
        for f in _walk(top):
            low = str(f).lower().replace("\\", "/")
            if "mmproj" in low or low.endswith((".part", ".incomplete", ".tmp")):
                continue
            for k, pat in pats.items():
                if pat.search(low):
                    try:
                        size = f.stat().st_size
                    except OSError:
                        continue
                    if size >= MIN_PART or k == "vae" and size >= 10 * 1024 * 1024:
                        pin = e["parts"][k]["file"]
                        quant = re.search(r"(i?q\d_[a-z0-9_]+|f16|bf16|q8_0)\.", pin.lower())
                        same_q = bool(quant) and quant.group(1).split("_")[0] in f.name.lower()
                        cands[k].append((f.name != pin, not same_q, size, str(f), label))
    for k, c in cands.items():
        c.sort()
        out[k] = {"path": c[0][3], "source": c[0][4], "size": c[0][2]} if c else None
    return out


def can_run() -> str | None:
    """None when image models can run here, else why not."""
    pl = modelmod.plat()
    _, rows = modelmod.lock("engines.lock")
    if (SD, pl) not in rows:
        return f"no image engine for this machine ({pl}); image models run on Apple silicon Macs and Linux x64"
    if pl.startswith("linux") and not os.environ.get("SEEDLING_ENGINE_PLATFORM"):
        try:          # the pinned Linux build is made on Ubuntu 24.04: it needs glibc 2.38 or newer
            v = (os.confstr("CS_GNU_LIBC_VERSION") or "").split()[-1]
            if tuple(int(x) for x in v.split(".")[:2]) < (2, 38):
                return f"the image engine needs glibc 2.38 or newer (this system has {v})"
        except (ValueError, OSError, IndexError):
            pass
    if pl.startswith("darwin") and not os.environ.get("SEEDLING_ENGINE_PLATFORM"):
        try:
            import platform
            if int(platform.mac_ver()[0].split(".")[0] or 0) < 26:
                return "the image engine needs macOS 26 or later (this Mac runs " + platform.mac_ver()[0] + ")"
        except ValueError:
            pass
    return None


def describe(e: dict) -> dict:
    parts = find_parts(e)
    missing = [k for k, v in parts.items() if not v]
    return {"id": e["id"], "name": e["name"], "licence": e.get("licence"), "for": e.get("for"),
            "mem_mb": e.get("mem_mb"), "parts": parts, "missing": missing,
            "missing_mb": sum(e["parts"][k]["size"] for k in missing) // 1048576,
            "ready": not missing, "engine_installed": modelmod.engine_ok(SD), "cannot_run": can_run(),
            "params": e.get("params")}


def cmd_models(as_json: bool) -> int:
    rows = [describe(e) for e in image_catalog()]
    if as_json:
        print(json.dumps({"models": rows}, indent=1))
        return 0
    for r in rows:
        print(f"  {r['id']:<24} {r['name']}")
        for k, v in r["parts"].items():
            print(f"    {k:<9} " + (f"{v['path']} ({v['source']})" if v else "missing"))
        if r["missing"]:
            print(f"    get the missing parts ({r['missing_mb']} MB): organism image get {r['id']}")
        if r["cannot_run"]:
            print(f"    {r['cannot_run']}")
        print(f"    licence: {r['licence']}")
    return 0


def cmd_get(mid: str) -> int:
    e = entry(mid)
    why = can_run()
    if why:
        raise SystemExit(why)
    parts = find_parts(e)
    d = own_dir(mid)
    d.mkdir(parents=True, exist_ok=True)
    for k, v in parts.items():
        if v:
            print(f"image: {k}: using {v['path']} ({v['source']})")
            continue
        p = e["parts"][k]
        print(f"image: downloading {k} {p['file']} ({p['size'] >> 20} MB, sha256 checked)", flush=True)
        modelmod.download(p["url"], d / p["file"], p["sha256"], p["size"])
    modelmod.install_engine(SD)
    print(f"image: {mid} ready")
    return 0


# ------------------------------------------------------------------ settings a request may change
def settings(e: dict, given: dict) -> dict:
    """The model's published defaults, with what a request asked for checked and clamped."""
    p = dict(e.get("params") or {})
    for k, (lo, hi) in LIMITS.items():
        if k == "steps" and p.get("sigmas"):     # a sigma preset (turbo) is made for its own step count
            continue
        if given.get(k) is not None:
            v = float(given[k])
            v = min(hi, max(lo, v))
            p[k] = v if k == "cfg_scale" else int(v)
    for k in ("width", "height"):
        p[k] = max(256, int(p.get(k, 1024)) // 32 * 32)     # Qwen-Image wants sizes divisible by 32
    if given.get("seed") is not None:
        p["seed"] = int(given["seed"])
    else:
        p.setdefault("seed", secrets.randbelow(2 ** 31))
    if given.get("negative") is not None:
        p["negative"] = str(given["negative"])[:1000]
    return p


def sd_argv(e: dict, parts: dict, prompt: str, p: dict, out: Path) -> list[str]:
    if prompt.startswith("-"):
        prompt = " " + prompt              # never read as an option
    a = [str(modelmod.engine_bin(SD)), "--diffusion-model", parts["diffusion"]["path"],
         "--llm", parts["llm"]["path"], "--vae", parts["vae"]["path"],
         "-p", prompt, "-W", str(p["width"]), "-H", str(p["height"]), "--steps", str(p["steps"]),
         "--cfg-scale", str(p["cfg_scale"]), "--sampling-method", str(p.get("sampling_method", "euler")),
         "-s", str(p["seed"]), "-o", str(out)]
    if p.get("sigmas"):
        a += ["--sigmas", str(p["sigmas"])]
    if p.get("negative"):
        a += ["-n", p["negative"]]
    a += [str(x) for x in e.get("extra_args") or []]
    a += os.environ.get("SEEDLING_IMAGE_ARGS", "").split()
    return a


def slug(text: str) -> str:
    w = re.findall(r"[a-z0-9]+", text.lower())[:6]
    return "-".join(w)[:48] or "image"


STEP_RE = re.compile(r"\|\s*(\d+)/(\d+)\s*-")


def progress_of(log: Path) -> dict | None:
    """{step, steps} from sd-cli's progress bar in its log ("|====>   | 3/8 - 12.3s/it"), last one wins."""
    try:
        with open(log, "rb") as fh:
            fh.seek(max(0, log.stat().st_size - 20000))
            t = fh.read().decode("utf-8", "replace")
    except OSError:
        return None
    m = None
    for m in STEP_RE.finditer(t):
        pass
    return {"step": int(m.group(1)), "steps": int(m.group(2))} if m else None


def make(prompt: str, mid: str | None, given: dict, out: Path, log: Path, timeout: float = 1800,
         tick=None, on_start=None, should_stop=None) -> dict:
    """Make one picture (foreground). Returns {ok, path, seconds, peak_mb, settings, model, error?}; never raises for
    a failed run (the caller records it)."""
    e = entry(mid)
    prompt = (prompt or "").strip()[:PROMPT_MAX]
    if not prompt:
        return {"ok": False, "error": "no prompt"}
    why = can_run()
    if why:
        return {"ok": False, "error": why, "model": e["id"]}
    parts = find_parts(e)
    missing = [k for k, v in parts.items() if not v]
    if missing:
        return {"ok": False, "model": e["id"], "error": f"parts missing: {', '.join(missing)} (organism image get "
                f"{e['id']})", "missing": missing}
    if not modelmod.engine_ok(SD):          # first use: download the engine (in a thread, so the caller stays alive)
        import contextlib
        import threading
        box: dict = {}

        def inst() -> None:
            try:
                with contextlib.redirect_stdout(sys.stderr):     # keep --json output clean
                    modelmod.install_engine(SD)
            except (SystemExit, Exception) as x:      # noqa: BLE001
                box["err"] = str(x)
        th = threading.Thread(target=inst, daemon=True)
        th.start()
        while th.is_alive():
            th.join(2)
            if tick:
                tick()
        if box.get("err"):
            return {"ok": False, "model": e["id"], "error": box["err"]}
    p = settings(e, given)
    out.parent.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    a = sd_argv(e, parts, prompt, p, out)
    env = dict(os.environ)
    t0 = time.time()
    peak = 0
    with open(log, "a") as lf:
        lf.write(f"\n== {oc.utc_now()} {e['id']} {p['width']}x{p['height']} steps {p['steps']} seed {p['seed']}\n")
        lf.flush()
        pp = subprocess.Popen(a, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                              start_new_session=True, cwd=str(out.parent))
        if on_start:
            on_start(pp.pid)
        rc = None
        while True:
            try:
                rc = pp.wait(timeout=2)
                break
            except subprocess.TimeoutExpired:
                pass
            if tick:
                tick()
            peak = max(peak, (proc.rss_kb(pp.pid) or 0) // 1024)
            if should_stop and should_stop():
                _kill(pp)
                return {"ok": False, "model": e["id"], "settings": p, "seconds": round(time.time() - t0, 1),
                        "peak_mb": peak, "error": "stopped by you", "stopped": True}
            if time.time() - t0 > timeout:
                _kill(pp)
                return {"ok": False, "model": e["id"], "settings": p, "seconds": round(time.time() - t0, 1),
                        "peak_mb": peak, "error": f"not finished after {timeout / 60:.0f} minutes; stopped"}
    secs = round(time.time() - t0, 1)
    if rc != 0 or not out.is_file() or out.stat().st_size == 0:
        try:
            tail = [ln for ln in log.read_text(errors="replace").splitlines()[-30:] if ln.strip()][-3:]
        except OSError:
            tail = []
        return {"ok": False, "model": e["id"], "settings": p, "seconds": secs, "peak_mb": peak,
                "error": f"the image engine stopped (exit {rc})" + (": " + " | ".join(t[:160] for t in tail) if tail
                                                                    else "")}
    meta = {"prompt": prompt, "model": e["id"], "settings": p, "seconds": secs, "peak_mb": peak,
            "made_at": oc.utc_now(), "engine": f"{SD} {modelmod.lock('engines.lock')[0].get(SD)}",
            "licence": e.get("licence")}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=1) + "\n")
    return {"ok": True, "path": str(out), **{k: meta[k] for k in ("model", "settings", "seconds", "peak_mb")}}


def _kill(pp) -> None:
    """End the engine's whole process group (started with start_new_session)."""
    import signal
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(pp.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        try:
            pp.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


# ------------------------------------------------------------------ the turtle's image queue
JOB_ID = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z_[0-9a-f]{6}$")     # oc.utc_stamp() + 6 hex


def job_problem(j: dict, root: Path) -> str | None:
    """Why a job file cannot be run as it is (it lives in the organism, where members can write), or None."""
    if not isinstance(j.get("id"), str) or not JOB_ID.match(j["id"]):
        return "malformed job id"
    if not isinstance(j.get("member"), str) or not re.match(r"^[A-Za-z0-9_.-]{1,64}$", j["member"]):
        return "malformed member"
    if not isinstance(j.get("prompt"), str) or not j["prompt"].strip():
        return "no prompt"
    if not isinstance(j.get("given") or {}, dict):
        return "malformed settings"
    if j["member"] != "root":
        try:      # a picture goes to a registered member only (review M5c): never another folder by a made-up name
            import reg      # (core/registry is on sys.path: see the imports at the top)
            reg.must_get(reg.load(root), j["member"])
        except (SystemExit, Exception):      # noqa: BLE001
            return f"'{j['member']}' is not a member of this organism"
    if j.get("model") not in enabled(root):
        return f"the picture model '{j.get('model')}' is not turned on for this organism"
    return None


def prune(root: Path, days: float = 7) -> None:
    cut = time.time() - days * 86400
    for f, j in jobs(root):
        if j.get("status") in ("DONE", "FAILED"):
            try:
                if f.stat().st_mtime < cut:
                    f.unlink()
            except OSError:
                pass
def jobs_dir(root: Path) -> Path:
    d = root / ".organism" / "turtle" / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def jobs(root: Path, status: str | None = None) -> list[tuple[Path, dict]]:
    out = []
    d = root / ".organism" / "turtle" / "images"
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            j = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and (status is None or j.get("status") == status):
            out.append((f, j))
    return out


def save_job(f: Path, j: dict) -> None:
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(j, indent=1) + "\n")
    os.replace(tmp, f)


def _running_owner_requests(root: Path) -> list[str]:
    """The owner's requests the current turn answers (so the owner's feed shows the picture under what they asked)."""
    try:
        cur = json.loads((root / ".organism" / "turtle" / "current.json").read_text())
    except (OSError, ValueError):
        return []
    if cur.get("status") != "RUNNING":
        return []
    return [Path(r).stem for r in cur.get("refs") or [] if isinstance(r, str)
            and r.startswith(".organism/turtle/requests/")]


def enabled(root: Path) -> list[str]:
    """Picture models the owner let Turtle use (organism model roster add <id> image)."""
    try:
        return [m["id"] for m in modelmod.roster(root)["models"] if m.get("role") == "image"]
    except (OSError, ValueError, KeyError):
        return []


def ask(root: Path, prompt: str, mid: str | None, given: dict, name: str | None) -> Path:
    on = enabled(root)
    if not on:
        raise SystemExit("no picture model is turned on for this organism (the owner turns one on: Settings > "
                         "Pictures in the app, or organism model roster add <id> image)")
    if mid and mid not in on:
        raise SystemExit(f"'{mid}' is not a picture model this organism may use ({', '.join(on)})")
    e = entry(mid or on[0])
    prompt = (prompt or "").strip()
    if not prompt:
        raise SystemExit("--prompt is required: describe the picture (what, style, light, framing)")
    if len(prompt) > PROMPT_MAX:
        raise SystemExit(f"the prompt is longer than {PROMPT_MAX} characters")
    pending = jobs(root, "PENDING")
    if len(pending) >= 20:
        raise SystemExit("20 pictures are already waiting; ask again after some are made")
    member = oc.member_session() or "root"
    prune(root)
    j = {"id": f"{oc.utc_stamp()}_{secrets.token_hex(3)}", "status": "PENDING", "member": member,
         "model": e["id"], "prompt": prompt, "given": {k: v for k, v in given.items() if v is not None},
         "name": slug(name or prompt), "for_requests": _running_owner_requests(root), "created_at": oc.utc_now(),
         "attempts": 0}
    f = jobs_dir(root) / f"{j['id']}.json"
    save_job(f, j)
    try:
        (root / ".organism" / "turtle" / "kick").write_text(oc.utc_now() + "\n")
    except OSError:
        pass
    return f


def cmd_jobs(root: Path, as_json: bool) -> int:
    rows = [j for _, j in jobs(root)][-30:]
    if as_json:
        print(json.dumps({"jobs": rows}, indent=1))
        return 0
    if not rows:
        print("image: no pictures asked for yet")
    for j in rows:
        res = j.get("result") or {}
        print(f"  {j['id']}  {j['status']:<8} {j['member']:<14} {j['prompt'][:60]}"
              + (f"  -> {res['path']}" if res.get("path") else "") + (f"  ({res['error']})" if res.get("error") else ""))
    return 0


# ------------------------------------------------------------------ main
def main(argv: list[str]) -> int:
    a = list(argv)
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]

    def opt(n: str, cast=str):
        if n in a:
            i = a.index(n)
            if i + 1 >= len(a):
                raise SystemExit(f"{n} needs a value")
            v = a[i + 1]
            del a[i:i + 2]
            try:
                return cast(v)
            except ValueError:
                raise SystemExit(f"{n}: '{v}' is not a {cast.__name__}")
        return None
    org = opt("--org")
    if org:
        os.environ["ORGANISM_ROOT"] = str(Path(org).expanduser().resolve())
    prompt, mid, name, outp = opt("--prompt"), opt("--model"), opt("--name"), opt("--out")
    given = {"width": opt("--width", int), "height": opt("--height", int), "steps": opt("--steps", int),
             "seed": opt("--seed", int), "cfg_scale": opt("--cfg", float), "negative": opt("--negative")}
    cmd = a[0] if a else "models"
    rest = a[1:]
    root = modelmod.root_or_none()
    if cmd in ("help", "-h", "--help"):
        print(__doc__)
        return 0
    if cmd == "models":
        return cmd_models(as_json)
    if cmd == "get" and len(rest) == 1:
        modelmod.owner_only("image get")
        return cmd_get(rest[0])
    if cmd == "jobs":
        if not root:
            raise SystemExit("not inside an organism (cd into it, or --org DIR)")
        return cmd_jobs(root, as_json)
    if cmd == "ask":
        if not root:
            raise SystemExit("not inside an organism (cd into it, or --org DIR)")
        f = ask(root, prompt or "", mid, given, name)
        print(f"image: asked ({f.stem}); the turtle makes it as its own step and gives you a turn with the file")
        return 0
    if cmd == "make":
        modelmod.owner_only("image make")       # a member asks (organism image ask); the turtle makes it in turn
        out = Path(outp).expanduser().resolve() if outp else Path.cwd() / f"{oc.utc_stamp()}-{slug(prompt or '')}.png"
        r = make(prompt or "", mid, given, out, out.with_suffix(".log"))
        print(json.dumps(r, indent=1) if as_json else (f"image: {r['path']} ({r['seconds']} s, peak {r['peak_mb']} MB)"
                                                       if r["ok"] else f"image: failed: {r['error']}"))
        return 0 if r["ok"] else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
