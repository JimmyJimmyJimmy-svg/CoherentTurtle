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
  organism image work                      (normal mode) make the pictures waiting, one at a time; `ask` starts it
                                           detached by itself, and the member gets a wall saying where the file is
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


# ------------------------------------------------------------------ picture models already on this machine
# The owner's own picture-model files come first: every diffusion file found (by its header, not its name) is a model
# to choose, named by what tells it apart (quant, size, where it is). Its text encoder and VAE are taken from this
# machine when compatible (the encoder's width must equal what the diffusion model reads; the VAE's latent channels
# must match its version). A pinned download is offered only for a family/version with nothing found here.
HUB = re.compile(r"models--([^/]+)--([^/]+)/snapshots/")


def _family(e: dict) -> dict:
    return e.get("family") or {}


def _strip(name: str) -> str:
    return re.sub(r"^(model\.diffusion_model\.|diffusion_model\.|transformer\.|model\.)", "", name)


def _where(f: Path, label: str) -> str:
    m = HUB.search(str(f).replace("\\", "/"))
    if m:
        return f"{label} ({m.group(1)}/{m.group(2)})"
    try:
        rel = "~/" + str(f.parent.relative_to(foundmod._home()))
    except ValueError:
        rel = str(f.parent)
    return f"{label} ({rel})"


def _txt_dim(tensors: dict, torch_order: bool) -> int | None:
    """Width of the text features a diffusion model reads (its txt_in input), from tensor shapes."""
    for k, v in tensors.items():
        dims = v[0] if isinstance(v, tuple) else v
        if _strip(k) in ("txt_in.weight", "txt_in.in_layer.weight") and len(dims) == 2:
            return int(dims[1] if torch_order else dims[0])     # GGUF lists the input dimension first
    return None


def _vae_z(h: dict) -> int | None:
    for k in ("decoder.conv_in.weight", "decoder.conv1.weight", "first_stage_model.decoder.conv_in.weight"):
        sh = h[k].get("shape") if isinstance(h.get(k), dict) else None
        if isinstance(sh, list) and len(sh) >= 2:
            return int(sh[1])
    return None


def _match_family(arch: str | None, names: list[str]) -> dict | None:
    """The catalog entry whose family this diffusion model belongs to (architecture, else its tensor names)."""
    stripped = {_strip(n) for n in names}
    for e in image_catalog():
        fam = _family(e)
        if arch:          # the header names its architecture: that alone decides (a 'flux' file is never Qwen-Image)
            if arch.lower() in [a.lower() for a in fam.get("gguf_arch") or []]:
                return e
            continue
        want, some, none = fam.get("tensors") or [], fam.get("tensors_any") or [], fam.get("tensors_none") or []
        if not want or not all(any(s.startswith(w) for s in stripped) for w in want):
            continue
        if some and not any(w in s for s in stripped for w in some):
            continue
        if any(w in s for s in stripped for w in none):
            continue
        return e
    return None


def _generation(e: dict, dim: int | None) -> dict | None:
    for g in _family(e).get("generations") or []:
        if dim is not None and g.get("txt_dim") == dim:
            return g
    return None


def _old_snapshot(f: Path, cache: dict) -> bool:
    """True for a file in an older revision of a Hugging Face repo (only the newest is listed, as found.py does)."""
    parts = f.parts
    if "snapshots" not in parts:
        return False
    i = len(parts) - 1 - parts[::-1].index("snapshots")
    if i + 1 >= len(parts):
        return False
    snaps = Path(*parts[:i + 1])
    if snaps not in cache:
        try:
            cache[snaps] = max(snaps.iterdir(), key=lambda x: x.stat().st_mtime if x.exists() else 0).name
        except (OSError, ValueError):
            cache[snaps] = parts[i + 1]
    return parts[i + 1] != cache[snaps]


def _files(places: list):
    newest: dict = {}
    for label, top in places:
        if not top.is_dir():
            continue
        for f in _walk(top):
            if any(x.startswith(("datasets--", "spaces--", ".")) for x in f.relative_to(top).parts[:-1]) \
                    or _old_snapshot(f, newest):
                continue
            low = f.name.lower()
            if (low.endswith((".gguf", ".safetensors")) and "mmproj" not in low) or low == "model_index.json":
                yield label, f


def scan(extra: list[str] | None = None) -> dict:
    """{diffusion: [...], llm: [...], vae: [...]} found on this machine; each {path, source, where, size, ...}."""
    out: dict = {"diffusion": [], "llm": [], "vae": []}
    seen: set = set()
    places = [("Downloaded by Turtle", modelmod.models_dir() / "images")] + foundmod.places(extra)
    llm_arch = {a for e in image_catalog() for g in _family(e).get("generations") or [] for a in g.get("llm_arch") or []}
    for label, f in _files(places):
        try:
            rp = str(f.resolve())
            size = f.stat().st_size
        except OSError:
            continue
        if rp in seen:
            continue
        low = f.name.lower()
        if low == "model_index.json":       # a diffusers folder (another app's layout): listed, but not runnable here
            try:
                cls = str(json.loads(f.read_text(errors="replace")).get("_class_name") or "")
            except (OSError, ValueError, AttributeError):
                continue
            for e in image_catalog():
                dc = _family(e).get("diffusers_class")
                if dc and cls.startswith(dc) and "edit" not in cls.lower():
                    seen.add(rp)
                    d = f.parent
                    sz = sum(foundmod._size(x) for x in (d / "transformer").glob("*.safetensors"))
                    if sz >= MIN_PART:
                        out["diffusion"].append({
                            "path": str(d), "source": label, "where": _where(f, label), "size": sz,
                            "format": "diffusers", "entry": e["id"], "txt_dim": None, "quant": None, "file": d.name,
                            "blocked": "this copy is in a folder layout the picture engine cannot load (it needs "
                                       "one .gguf or .safetensors file)"})
                    break
            continue
        m = foundmod.SPLIT.search(f.name)
        if (m and m[1] != "00001") or low.endswith((".part", ".incomplete", ".tmp")):
            continue
        if low.endswith(".gguf"):
            if size < MIN_PART:
                continue
            info = foundmod.gguf_info(f)
            if not info:
                continue
            if info["kind"] == "image":
                full = foundmod.gguf_info(f, True) or info
                e = _match_family(full.get("arch"), list(full["tensors"]))
                if e:
                    seen.add(rp)
                    d = {"path": str(f), "source": label, "where": _where(f, label), "size": size, "format": "gguf",
                         "entry": e["id"], "txt_dim": _txt_dim(full["tensors"], False),
                         "quant": foundmod.quant_of(f, full), "file": f.name}
                    if m:
                        d["blocked"] = "it is split into several files; the picture engine needs it as one file"
                    elif re.search(r"(^|[-_ .])edit([-_ .]|$)", f.name.lower()):
                        d["blocked"] = ("it is an editing model (it changes a picture you give it); Turtle makes "
                                        "pictures from a description")
                    out["diffusion"].append(d)
            elif info["kind"] == "text" and (info.get("arch") or "").lower() in llm_arch:
                seen.add(rp)
                a = info["arch"]
                out["llm"].append({"path": str(f), "source": label, "where": _where(f, label), "size": size,
                                   "arch": a.lower(), "dim": info["kv"].get(f"{a}.embedding_length"),
                                   "quant": foundmod.quant_of(f, info), "file": f.name})
            continue
        # .safetensors: a single-file diffusion model, or a VAE
        if size < 10 * 1024 * 1024 or f.parent.name == "transformer":    # diffusers shards: listed with their folder
            continue
        h = foundmod.safetensors_header(f)
        if not h:
            continue
        names = [k for k in h if k != "__metadata__"]
        shapes = {k: (h[k].get("shape") or []) for k in names if isinstance(h[k], dict)}
        e = _match_family(None, names) if size >= MIN_PART else None
        if e:
            seen.add(rp)
            dt = sorted({str(h[k].get("dtype")) for k in names if isinstance(h[k], dict)})
            out["diffusion"].append({"path": str(f), "source": label, "where": _where(f, label), "size": size,
                                     "format": "safetensors", "entry": e["id"], "txt_dim": _txt_dim(shapes, True),
                                     "quant": foundmod.quant_of(f) or ("FP8" if any("F8" in x for x in dt) else
                                                                      "/".join(dt)[:12]), "file": f.name})
            continue
        z = _vae_z(h)
        if z and any(k.startswith("encoder.") for k in names) and not any("transformer_blocks" in k for k in names):
            seen.add(rp)
            out["vae"].append({"path": str(f), "source": label, "where": _where(f, label), "size": size, "z": z,
                               "file": f.name})
    return out


def _pick(cands: list, pin: str | None) -> dict | None:
    if not cands:
        return None
    return sorted(cands, key=lambda c: (c["file"] != pin, c["size"], c["path"]))[0]


def _vid(d: dict) -> str:
    import hashlib
    stem = re.sub(r"\.(gguf|safetensors)$", "", Path(d["path"]).name, flags=re.I)
    return "here-" + modelmod.slug(stem)[:40] + "-" + hashlib.sha1(d["path"].encode()).hexdigest()[:6]


def _part(c: dict | None) -> dict | None:
    if not c:
        return None
    return {"path": c["path"], "source": c["source"], "where": c["where"], "size": c["size"],
            "size_gb": round(c["size"] / (1 << 30), 1), "quant": c.get("quant"), "file": c["file"]}


def _base_name(d: dict) -> str:
    m = HUB.search(d["path"].replace("\\", "/"))
    raw = m.group(2) if m else re.sub(r"\.(gguf|safetensors)$", "", d["file"], flags=re.I)
    if d.get("quant"):
        raw = re.sub(r"[-_.]?" + re.escape(d["quant"]) + "$", "", raw, flags=re.I)
    raw = re.sub(r"[-_.]?(GGUF|FP8|BF16|FP16)$", "", raw, flags=re.I)
    return raw.replace("_", " ").replace("-", " ").strip() or d["file"]


def entry_catalog(mid: str) -> dict:
    for e in image_catalog():
        if e["id"] == mid:
            return e
    raise SystemExit(f"no image model '{mid}' (organism image models)")


def local_models(extra: list[str] | None = None, found: dict | None = None) -> list[dict]:
    """Every picture model whose diffusion part is on this machine, with the parts it would use."""
    s = found if found is not None else scan(extra)
    rows = []
    for d in s["diffusion"]:
        e = entry_catalog(d["entry"])
        fam = _family(e)
        gen = _generation(e, d.get("txt_dim"))
        pins = e["parts"]
        llm = vae = None
        need: dict = {"llm": "a text encoder", "vae": "a VAE"}
        if gen:
            llm = _pick([c for c in s["llm"] if c["arch"] in gen.get("llm_arch", []) and c.get("dim") == gen["txt_dim"]],
                        pins["llm"]["file"] if pins["llm"].get("txt_dim") == gen["txt_dim"] else None)
            vrx = re.compile(fam.get("vae_match") or "vae", re.I)
            vae = _pick([c for c in s["vae"] if c["z"] == gen["vae_z"] and vrx.search(c["path"])],
                        pins["vae"]["file"] if pins["vae"].get("vae_z") == gen["vae_z"] else None)
            need = {"llm": gen.get("llm_words") or "text encoder", "vae": gen.get("vae_words") or "VAE"}
        turbo = bool(gen and gen.get("label") == e.get("generation")
                     and re.search(fam.get("turbo_match") or pins["diffusion"]["match"], d["file"].lower()))
        params = dict((e.get("params") if turbo else (gen or {}).get("params") or fam.get("base_params"))
                      or e.get("params") or {})
        extra_args = (e.get("extra_args") if turbo else ((gen or {}).get("extra_args") or fam.get("base_extra_args"))) \
            or []
        parts = {"diffusion": _part(d), "llm": _part(llm), "vae": _part(vae)}
        missing = [k for k in ("llm", "vae") if not parts[k]]
        can_get = [k for k in missing if gen and (pins[k].get("txt_dim") == gen["txt_dim"] if k == "llm"
                                                 else pins[k].get("vae_z") == gen["vae_z"])]
        vid = _vid(d)
        try:
            if Path(d["path"]).resolve() == (own_dir(e["id"]) / pins["diffusion"]["file"]).resolve():
                vid = e["id"]           # what organism image get <catalog id> downloaded keeps its id
        except OSError:
            pass
        blocked = d.get("blocked")
        if not blocked and gen is None:
            blocked = ("a version of this model Turtle cannot pair with a text encoder yet"
                       + (f" (it reads {d['txt_dim']}-wide text features)" if d.get("txt_dim") else ""))
        tot = sum(p["size"] for p in parts.values() if p)
        rows.append({
            "id": vid, "local": True, "family": fam.get("label"), "generation": (gen or {}).get("label"),
            "name": _base_name(d), "quant": d.get("quant"), "turbo": turbo, "format": d["format"],
            "path": d["path"], "source": d["source"], "where": d["where"], "size_gb": round(d["size"] / (1 << 30), 1),
            "licence": e.get("licence"), "for": e.get("for") if turbo else "pictures from a written description",
            "mem_mb": int(tot / 1048576 * 1.15 + 1500) if tot else e.get("mem_mb"),
            "parts": parts, "missing": missing, "missing_words": {k: need[k] for k in missing},
            "can_get": can_get, "missing_mb": sum(pins[k]["size"] for k in can_get) // 1048576,
            "ready": not missing and not blocked, "blocked": blocked, "params": params, "extra_args": extra_args,
            "catalog": e["id"], "engine_installed": modelmod.engine_ok(SD), "cannot_run": can_run()})
    # names must tell variants apart: name, quant and size; where it is when two still look the same
    for r in rows:
        r["label"] = " · ".join(x for x in (r["name"], r.get("quant"), f"{r['size_gb']} GB") if x)
    labels = [r["label"].lower() for r in rows]
    for r in rows:
        if labels.count(r["label"].lower()) > 1:
            r["label"] += " · " + r["where"]
    return rows


def all_models(extra: list[str] | None = None) -> list[dict]:
    """The owner's picture models found here, then a pinned download for each family/version with none here."""
    s = scan(extra)
    rows = local_models(extra, s)
    for e in image_catalog():
        usable = any(r["catalog"] == e["id"] and r["generation"] == e.get("generation") and not r.get("blocked")
                     and set(r["missing"]) <= set(r["can_get"]) for r in rows)
        if any(r["id"] == e["id"] for r in rows):
            continue          # downloaded by Turtle: listed above under its own id
        rows.append(dict(describe(e, s), offer=not usable))
    return rows


def resolve(mid: str | None, extra: list[str] | None = None) -> dict:
    """A picture model to run, by id: one found here (here-...), or a catalog id (its parts found or downloaded)."""
    if mid:
        rows = local_models(extra)
        for r in rows:
            if r["id"] == mid:
                return r
        if mid.startswith("here-"):
            raise SystemExit(f"the picture model '{mid}' is no longer on this machine (organism image models)")
    e = entry(mid)
    d = describe(e, scan(extra))
    d["extra_args"] = e.get("extra_args") or []
    return d


def known(mid: str) -> bool:
    try:
        resolve(mid)
        return True
    except SystemExit:
        return False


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


def describe(e: dict, found: dict | None = None) -> dict:
    """The pinned (downloadable) catalog model: its parts here (shared parts by header when found) or to download."""
    parts = find_parts(e)
    if found is not None:
        for k, key, attr in (("llm", "txt_dim", "dim"), ("vae", "vae_z", "z")):
            if not parts.get(k) and e["parts"][k].get(key):
                c = _pick([c for c in found[k] if c.get(attr) == e["parts"][k][key]
                           and (k == "llm" or re.search(_family(e).get("vae_match") or "vae", c["path"], re.I))],
                          e["parts"][k]["file"])
                if c:
                    parts[k] = {"path": c["path"], "source": c["source"], "size": c["size"]}
    for v in parts.values():
        if v:
            v.setdefault("size_gb", round(v["size"] / (1 << 30), 1))
    missing = [k for k, v in parts.items() if not v]
    words = {"diffusion": "the picture model itself", "llm": "text encoder", "vae": "VAE"}
    return {"id": e["id"], "local": False, "offer": True, "name": e["name"], "label": e["name"] + " · download",
            "family": _family(e).get("label"), "generation": e.get("generation"),
            "quant": foundmod.quant_of(Path(e["parts"]["diffusion"]["file"])),
            "size_gb": round(e["parts"]["diffusion"]["size"] / (1 << 30), 1), "where": "download (pinned)",
            "licence": e.get("licence"), "for": e.get("for"),
            "mem_mb": e.get("mem_mb"), "parts": parts, "missing": missing,
            "missing_words": {k: words[k] for k in missing}, "can_get": missing,
            "missing_mb": sum(e["parts"][k]["size"] for k in missing) // 1048576,
            "ready": not missing, "blocked": None, "engine_installed": modelmod.engine_ok(SD), "cannot_run": can_run(),
            "params": e.get("params"), "catalog": e["id"]}


def cmd_models(as_json: bool, extra: list[str] | None = None) -> int:
    rows = all_models(extra)
    if as_json:
        print(json.dumps({"models": rows, "cannot_run": can_run()}, indent=1))
        return 0
    rows = [r for r in rows if r["local"] or r.get("offer")]
    if not any(r["local"] for r in rows):
        print("image: no picture models found on this machine; one can be downloaded:")
    words = {"diffusion": "model", "llm": "text enc.", "vae": "VAE"}
    for r in rows:
        print(f"  {r['label']}\n    id: {r['id']}" + ("" if r["local"] else "  (download)"))
        if r["local"]:
            print(f"    where: {r['where']}")
        for k, v in r["parts"].items():
            if k == "diffusion" and r["local"]:
                continue
            print(f"    {words[k]:<9} " + (f"{v['path']} ({v['source']}, {v['size_gb']} GB)" if v else
                                         "missing (needs " + r["missing_words"].get(k, k) + ")"))
        if r.get("blocked"):
            print(f"    cannot be used: {r['blocked']}")
        elif r["can_get"]:
            print(f"    get the missing parts ({r['missing_mb']} MB): organism image get {r['id']}")
        elif r["missing"]:
            print("    this version cannot download the missing part; get it with the app that downloaded this model "
                  "(e.g. Unsloth) or put it in any folder and look again: organism image models --in DIR")
        print(f"    licence: {r['licence']}")
    why = can_run()
    if why:
        print(f"  {why}")
    return 0


def cmd_get(mid: str) -> int:
    """Download what a picture model is missing (pinned, sha256 checked); parts on this machine are used in place.
    For a model found here only parts the pinned set has in a compatible version are downloaded."""
    why = can_run()
    if why:
        raise SystemExit(why)
    r = resolve(mid)
    if r.get("blocked"):
        raise SystemExit(f"image: {r['label']} cannot be used: {r['blocked']}")
    e = entry_catalog(r["catalog"])
    d = own_dir(e["id"])
    d.mkdir(parents=True, exist_ok=True)
    for k, v in r["parts"].items():
        if v:
            print(f"image: {k}: using {v['path']} ({v['source']})")
            continue
        if k not in r["can_get"]:
            raise SystemExit(f"image: {r['missing_words'].get(k, k)} is missing and this version cannot download a "
                             f"compatible one; put it on this machine and look again")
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
    try:
        e = resolve(mid)
    except SystemExit as x:
        return {"ok": False, "model": mid, "error": str(x)}
    prompt = (prompt or "").strip()[:PROMPT_MAX]
    if not prompt:
        return {"ok": False, "error": "no prompt"}
    why = can_run()
    if why:
        return {"ok": False, "error": why, "model": e["id"]}
    if e.get("blocked"):
        return {"ok": False, "model": e["id"], "error": e["blocked"]}
    parts = e["parts"]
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
    with oc.open_append(log) as lf:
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
        cur = json.loads(_cur_path(root).read_text())
    except (OSError, ValueError):
        return []
    if cur.get("status") != "RUNNING":
        return []
    return [Path(r).stem for r in cur.get("refs") or [] if isinstance(r, str)
            and r.startswith("owner-requests/")]


def _cur_path(root: Path) -> Path:
    """The turtle's private copy of the running turn (a turn can write the organism copy; review M10)."""
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import owner_seal
    d = owner_seal.private_base(root) / "turtle"
    if (d / "current.json").exists() or (d / "owner_private_v1.json").exists():
        return d / "current.json"
    return root / ".organism" / "turtle" / "current.json"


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
    e = {"id": mid or on[0]}          # turned on = known; whether it still runs is checked when it is made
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
    t = os.environ.get("ORGANISM_TURN") or os.environ.get("ORGANISM_FROM_TURN") or ""
    if t:                  # the turn that asked (Abandon Task closes the pictures of an abandoned task's turns)
        j["turn"] = t.split("/", 1)[-1]
    f = jobs_dir(root) / f"{j['id']}.json"
    save_job(f, j)
    if turtle_active(root):
        try:
            (root / ".organism" / "turtle" / "kick").write_text(oc.utc_now() + "\n")
        except OSError:
            pass
    else:
        spawn_worker(root)
    return f


# ------------------------------------------------------------------ normal (parallel) mode: the organism's picture worker
# Parity (owner principle 2026-12-14: the turtle differs from the organism only in running one session at a time):
# in turtle mode the loop makes each asked-for picture as its own step and gives the member a turn with it. In normal
# mode there is no loop, so `image ask` starts this worker, detached from the session (its own process group, no
# session markers), owned by the organism: one at a time (flock), the same job checks, the same output place, the
# member told by a wall where the file is (wake and the next session read walls). A text model a live session may be
# using is not stopped (unlike between two turtle turns): the worker waits for those sessions first (see _work_one).
WORKER_WAIT_MIN = 10.0          # CONVENTION (= turtle image_max_wait_min): wait for memory / the machine slot


def turtle_active(root: Path) -> bool:
    """The turtle makes pictures here: turtle mode, a running loop, or a turtle turn recorded as running (the mode
    flag lives in the organism tree, so a running loop or turn counts whatever it says; same rule as slot.py S1)."""
    try:
        if json.loads((root / ".organism" / "organism.json").read_text()).get("run_mode") == "turtle":
            return True
    except (OSError, ValueError):
        pass
    try:
        import slot as slotmod
        if slotmod.loop_running(root):
            return True
    except Exception:      # noqa: BLE001
        pass
    try:
        return json.loads(_cur_path(root).read_text()).get("status") == "RUNNING"
    except (OSError, ValueError, AttributeError):
        return False


def _worker_lock(root: Path) -> Path:
    d = root / ".organism" / "run"
    d.mkdir(parents=True, exist_ok=True)
    return d / "image_worker.lock"


def spawn_worker(root: Path) -> int | None:
    """Start `image work` detached (outlives the asking session). Returns its pid, or None if it could not start
    (the job stays PENDING; the next ask or `organism image work` picks it up)."""
    env = {k: v for k, v in os.environ.items() if k not in (*oc.SESSION_MARKERS, "ORGANISM_TURN")}
    env["ORGANISM_ROOT"] = str(root)
    try:
        (root / "logs").mkdir(exist_ok=True)
        with oc.open_append(root / "logs" / "image-worker.log") as lf:
            pp = subprocess.Popen([sys.executable, "-B", str(HERE / "image.py"), "work", "--org", str(root)],
                                  stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, env=env,
                                  cwd=str(root), start_new_session=True, close_fds=True)
        return pp.pid
    except OSError:
        return None


def _caps_pictures(root: Path) -> bool:
    """The owner's switch (Settings > What Turtle can do > Pictures), read from private state; on by default."""
    try:
        import access
        import slot as slotmod
        return bool(access.caps_on(slotmod.state_dir(root)).get("pictures"))
    except Exception:      # noqa: BLE001
        return True


def _tell(root: Path, member: str, typ: str, message: str, extra: dict) -> Path | None:
    """A wall to the member that asked (source 'image': the organism's picture worker, like 'by: turtle')."""
    try:
        sys.path.insert(0, str(KIT / "core" / "pillars"))
        import pil
        import organism_events as events
        stamp, now = oc.utc_stamp(), oc.utc_now()
        p = pil.unique_path(root / "walls" / f"image-to-{member}", f"{stamp}_{typ}")
        w = {"id": f"image-to-{member}_{p.stem}", "source": "image", "target": member, "type": typ,
             "status": "PENDING", "created_at": now,
             "citations": ["F-CT-12: the picture file was checked on disk before this wall was written"],
             "payload": {"message": message, **extra}, "result": None,
             "anti_binder": {"statement": "leave the picture in the job queue until a turtle loop runs",
                             "why_rejected": "in normal mode no turtle loop runs, so the member would never get it",
                             "resurrection_condition": "the organism is switched to turtle mode (the turtle "
                                                       "delivers pictures as a turn)"},
             "history": [{"status": "PENDING", "at": now, "by": "image"}]}
        pil.write_json(p, w)
        events.emit(root, "wall_written", path=str(p.relative_to(root)), source="image", target=member, type=typ,
                    status="PENDING", by="image")
        return p
    except Exception:      # noqa: BLE001   (the job file still says what happened)
        return None


def _wait_for(cond, minutes: float, poll: float = 5.0) -> bool:
    t0 = time.time()
    while not cond():
        if time.time() - t0 > minutes * 60:
            return False
        time.sleep(poll)
    return True


def work(root: Path, wait_min: float | None = None) -> int:
    """Make every PENDING picture, one at a time, then exit. Normal mode only (the turtle does it in turtle mode)."""
    import fcntl
    wait_min = float(os.environ.get("ORGANISM_IMAGE_WAIT_MIN") or (WORKER_WAIT_MIN if wait_min is None else wait_min))
    made = 0
    while True:
        if turtle_active(root):
            return made
        fd = os.open(_worker_lock(root), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return made              # another worker runs; it rechecks the queue before it exits
            while True:
                if turtle_active(root):
                    return made
                pend = jobs(root, "PENDING")
                if not pend:
                    break
                f, j = pend[0]
                try:
                    _work_one(root, f, j, wait_min)
                except (Exception, SystemExit) as e:      # noqa: BLE001  (never leave a job RUNNING; never loop on it)
                    try:
                        j.update(status="FAILED", result={"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"},
                                 ended_at=oc.utc_now())
                        save_job(f, j)
                    except (Exception, SystemExit):      # noqa: BLE001
                        try:
                            f.unlink()
                        except OSError:
                            return made
                made += 1
        finally:
            os.close(fd)                 # releases the lock
        if not jobs(root, "PENDING"):    # a job asked while the lock was being released is not left behind
            return made


def _work_one(root: Path, f: Path, j: dict, wait_min: float) -> None:
    member = j.get("member") if isinstance(j.get("member"), str) else "root"

    def fail(why: str, tell: bool = True) -> None:
        j.update(status="FAILED", result={"ok": False, "error": why}, ended_at=oc.utc_now())
        save_job(f, j)
        if tell and re.match(r"^[A-Za-z0-9_.-]{1,64}$", member or ""):
            _tell(root, member, "IMAGE_FAILED", f"the picture you asked for could not be made ({why[:240]}); finish "
                  "the task without it or say what is needed", {"job": j.get("id"), "prompt": str(j.get("prompt"))[:300]})
    why = job_problem(j, root)
    if why:
        return fail(why, tell=False)      # a malformed job is never replayed (the turtle marks it FAILED too)
    if os.environ.get("ORGANISM_CAP_PICTURES") == "0" or not _caps_pictures(root):
        return fail("the owner turned pictures off")
    try:
        need = int(resolve(j["model"]).get("mem_mb") or 0)
    except SystemExit as x:
        return fail(str(x))
    # memory, as the turtle does it: when free memory is short it stops this organism's text model and runs. A text
    # model may be in use by a live session here (normal mode runs sessions side by side), so the worker first waits
    # for those sessions to end or memory to free up, up to wait_min, then runs anyway (an engine that runs out of
    # memory fails and the member is told, as in turtle mode).
    import sessions

    def free() -> int:
        return int(proc.memory().get("available_mb") or 0)

    def room() -> bool:
        return free() >= need or not sessions.alive_readonly(root)
    if free() < need:
        if not _wait_for(room, wait_min):
            j["memory_note"] = f"ran with {free()} MB free (estimate {need} MB): sessions were still running"
        elif free() < need:
            try:
                if modelmod.stop_ours(root):
                    j["memory_note"] = "stopped this organism's text model to make room (no session was using it)"
            except (Exception, SystemExit):      # noqa: BLE001
                pass
    import slot as slotmod
    holder: list = []

    def take() -> bool:
        s = slotmod.try_take(root, f"image {member}", j["id"])
        if s is not None:
            holder.append(s)
        return s is not None
    if not _wait_for(take, wait_min):
        return fail(f"the machine was busy (another model session held it) for {wait_min:.0f} minutes")
    try:
        import reg
        try:
            mdir = reg.member_dir(root, reg.must_get(reg.load(root), member)) if member != "root" else root
        except SystemExit:
            mdir, member = root, "root"
        attempt = int(j.get("attempts") or 0) + 1
        out = mdir / "images" / f"{oc.utc_stamp()}-{slug(str(j.get('name') or j['prompt']))}.png"
        log = root / "logs" / f"image-{j['id']}.log"
        if mdir.resolve() not in out.resolve().parents or (root / "logs").resolve() != log.resolve().parent:
            return fail("picture path outside the organism", tell=False)
        j.update(status="RUNNING", attempts=attempt, started_at=oc.utc_now(), worker_pid=os.getpid())
        save_job(f, j)
        import organism_events as events
        events.emit(root, "image_started", member=member, job=j["id"], by="image", via="organism")
        try:
            res = make(j["prompt"], j["model"], j.get("given") or {}, out, log,
                       timeout=float(os.environ.get("ORGANISM_IMAGE_TIMEOUT_MIN") or 30) * 60)
        except (Exception, SystemExit) as e:      # noqa: BLE001
            res = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        err = str(res.get("error") or "")
        retry = not res.get("ok") and attempt < 2 and not res.get("missing") \
            and not any(w in err for w in ("needs macOS", "needs glibc", "no image engine", "REFUSED"))
        j.update(status="DONE" if res.get("ok") else "PENDING" if retry else "FAILED", result=res,
                 ended_at=oc.utc_now())
        # the wall first, then the job's end: whoever sees DONE/FAILED also finds the wall (was a race)
        if res.get("ok"):
            _tell(root, member, "IMAGE_READY", f"the picture you asked for is ready: {res['path']} (prompt: "
                  f"{str(j.get('prompt'))[:200]}); use it and finish the task",
                  {"job": j["id"], "path": res["path"], "prompt": str(j.get("prompt"))[:300]})
        elif not retry:
            _tell(root, member, "IMAGE_FAILED", f"the picture you asked for could not be made ({err[:240]}); finish "
                  "the task without it or say what is needed", {"job": j["id"], "prompt": str(j.get("prompt"))[:300]})
        save_job(f, j)
        events.emit(root, "image_done", member=member, job=j["id"], ok=bool(res.get("ok")), by="image", via="organism")
    finally:
        for s in holder:
            s.release()


def ask_hint(root: Path) -> str | None:
    """The one paragraph a session is given about pictures, the same in both run modes; None when no picture model
    is turned on or the owner turned pictures off."""
    on = enabled(root)
    if not on or not _caps_pictures(root):
        return None
    return ("If the task needs a picture, describe it and ask for it (do not try to draw it yourself): "
            "organism image ask --prompt \"<what, style, light, framing>\" [--width 1024 --height 1024] "
            f"(models: {', '.join(on)}). It is made on this machine as its own step, after you ask; when it is "
            "ready you are told where the file is (a new turn, or a wall addressed to you). Do not wait for it: "
            "finish what does not need the picture and end this session after asking.")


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
        look = opt("--in")
        return cmd_models(as_json, [look] if look else None)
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
        if os.environ.get("ORGANISM_CAP_PICTURES") == "0":
            raise SystemExit("image: the owner turned pictures off for the turtle (Settings > What Turtle can do)")
        f = ask(root, prompt or "", mid, given, name)
        print(f"image: asked ({f.stem}); " + ("the turtle makes it as its own step and gives you a turn with the file"
                                              if turtle_active(root) else "it is made on this machine as its own "
                                              "step; a wall to you says where the file is when it is ready"))
        return 0
    if cmd == "work":
        if not root:
            raise SystemExit("not inside an organism (cd into it, or --org DIR)")
        if turtle_active(root):
            print("image: not used in turtle mode (the turtle makes pictures)")
            return 0
        n = work(root)
        print(f"image: {n} picture job(s) handled")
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
