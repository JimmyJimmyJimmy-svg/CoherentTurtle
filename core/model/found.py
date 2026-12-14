"""found.py — models already on this machine, from the places other model apps keep them, so nobody has to hunt for
files in hidden folders. Read-only: it lists files and reads a few bytes; it never writes into another app's folder.
Used in place by `organism model import` (linked, never copied).

Places (each only if it exists): the Hugging Face cache ($HF_HUB_CACHE, $HF_HOME/hub, ~/.cache/huggingface/hub;
Unsloth, TensorFold, mlx-lm and transformers download there), LM Studio, Ollama (its manifests name the GGUF blobs),
Jan, GPT4All, llama.cpp's download cache, a few folders other apps use (TensorFold, Unsloth, ~/models), and any
folder given with --in. Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

GGUF_MAGIC = b"GGUF"
MIN_BYTES = 50 * 1024 * 1024          # smaller files are tests, adapters or projectors, not models to run
MAX_DEPTH = 7
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


def _home() -> Path:
    return Path(os.environ.get("HOME") or str(Path.home()))


def places(extra: list[str] | None = None) -> list[tuple[str, Path]]:
    """(source label, folder) in the order they are listed; duplicates by real path removed."""
    h = _home()
    sup = h / "Library" / "Application Support"
    hf = []
    if os.environ.get("HF_HUB_CACHE"):
        hf.append(Path(os.environ["HF_HUB_CACHE"]))
    if os.environ.get("HF_HOME"):
        hf.append(Path(os.environ["HF_HOME"]) / "hub")
    xdg = Path(os.environ.get("XDG_CACHE_HOME") or h / ".cache")
    hf.append(xdg / "huggingface" / "hub")
    cand = [("Hugging Face", p) for p in hf] + [
        ("LM Studio", h / ".lmstudio" / "models"), ("LM Studio", h / ".cache" / "lm-studio" / "models"),
        ("Ollama", Path(os.environ.get("OLLAMA_MODELS") or h / ".ollama" / "models")),
        ("Jan", h / "jan" / "models"), ("Jan", sup / "Jan" / "data" / "models"),
        ("Jan", sup / "Jan" / "data" / "llamacpp" / "models"),
        ("GPT4All", sup / "nomic.ai" / "GPT4All"), ("GPT4All", h / ".local" / "share" / "nomic.ai" / "GPT4All"),
        ("llama.cpp", Path(os.environ.get("LLAMA_CACHE") or h / "Library" / "Caches" / "llama.cpp")),
        ("llama.cpp", h / ".cache" / "llama.cpp"),
        ("TensorFold", h / ".tensorfold"), ("TensorFold", sup / "TensorFold"),
        ("Unsloth", h / ".unsloth"), ("Unsloth", h / "unsloth_studio"),
        ("Models folder", h / "models"),
    ]
    cand = [("Folder you chose", Path(e).expanduser()) for e in (extra or [])] + cand     # its label wins below
    out, seen = [], set()
    for label, p in cand:
        try:
            if not p.is_dir():
                continue
            rp = str(p.resolve())
        except OSError:
            continue
        if rp not in seen:
            seen.add(rp)
            out.append((label, p))
    return out


def _size(p: Path) -> int:
    try:
        return p.stat().st_size          # follows links (the Hugging Face snapshot links point at blobs)
    except OSError:
        return 0


def _is_gguf(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(4) == GGUF_MAGIC
    except OSError:
        return False


def _gguf_entry(p: Path, label: str, name: str | None = None) -> dict | None:
    low = p.name.lower()
    if "mmproj" in low:
        return None
    m = SPLIT.search(p.name)
    size = _size(p)
    if m:
        if m[1] != "00001":
            return None
        try:
            if p.resolve().name != p.name:
                return None     # a split model in the Hugging Face cache: its parts are blobs, llama.cpp cannot join them
        except OSError:
            return None
        size = sum(_size(p.with_name(p.name[:m.start()] + f"-{i:05d}-of-{m[2]}.gguf")) for i in range(1, int(m[2]) + 1))
    if size < MIN_BYTES or not _is_gguf(p):
        return None
    return {"path": str(p), "format": "gguf", "source": label, "name": name or re.sub(r"\.gguf$", "", p.name, flags=re.I),
            "size_bytes": size}


def _hf_name(p: Path) -> str | None:
    """org/name from a Hugging Face cache path (.../models--org--name/snapshots/<rev>/...)."""
    for part in p.parts:
        if part.startswith("models--"):
            return part[len("models--"):].replace("--", "/")
    return None


CUDA_ONLY = ("bitsandbytes", "gptq", "awq", "aqlm", "exl2", "fbgemm_fp8")


def _st_entry(d: Path, label: str) -> dict | None:
    st = list(d.glob("*.safetensors"))
    if not st or not (d / "config.json").is_file() or (d / "model_index.json").is_file():
        return None
    try:
        cfg = json.loads((d / "config.json").read_text(errors="replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict):
        return None
    arch = [a for a in (cfg.get("architectures") or []) if isinstance(a, str)]
    if not any(a.endswith(("ForCausalLM", "ForConditionalGeneration")) for a in arch):
        return None             # an embedding, speech, vision-only or diffusion part: not a model to talk to
    qc = cfg.get("quantization_config") if isinstance(cfg.get("quantization_config"), dict) else {}
    qm = str(qc.get("quant_method") or "").lower()
    size = sum(_size(f) for f in st)
    if size < MIN_BYTES:
        return None
    name = _hf_name(d) or d.name
    e = {"path": str(d), "format": "safetensors", "source": label, "name": name, "size_bytes": size}
    if qm in CUDA_ONLY or (qm and qm != "mlx" and "bnb" in name.lower()):
        e["blocked_why"] = "this model's compression only runs on NVIDIA graphics cards"
    return e


def _ollama(root: Path) -> list[dict]:
    out = []
    man = root / "manifests"
    if not man.is_dir():
        return out
    for f in sorted(man.rglob("*")):
        if not f.is_file():
            continue
        try:
            j = json.loads(f.read_text(errors="replace"))
        except (OSError, ValueError):
            continue
        rel = f.relative_to(man).parts       # registry/namespace/model/tag
        name = (rel[-2] + ":" + rel[-1]) if len(rel) >= 2 else f.name
        if len(rel) >= 3 and rel[-3] not in ("library",):
            name = rel[-3] + "/" + name
        for layer in j.get("layers") or []:
            if layer.get("mediaType") == "application/vnd.ollama.image.model":
                blob = root / "blobs" / str(layer.get("digest", "")).replace(":", "-")
                e = _gguf_entry(blob, "Ollama", name) if blob.is_file() else None
                if e:
                    out.append(e)
    return out


def _walk(root: Path, label: str) -> list[dict]:
    out: list[dict] = []
    hf = label == "Hugging Face" or root.name == "hub"
    root_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        depth = len(d.parts) - root_depth
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        # never descend into blob stores or hidden/partial folders; the Hugging Face cache is read via snapshots
        dirnames[:] = sorted(x for x in dirnames if not x.startswith(".") and x not in ("blobs", "refs", ".locks")
                             and not x.endswith(".incomplete"))
        if hf and d.parent.name == "snapshots":
            dirnames[:] = []            # one snapshot = one model revision; subfolders are rare and handled below
            try:
                snaps = sorted(d.parent.iterdir(), key=lambda x: x.stat().st_mtime if x.exists() else 0)
                subs = [d] + [x for x in d.iterdir() if x.is_dir()]
            except OSError:
                continue                # one unreadable snapshot does not hide the rest of the cache
            if snaps and snaps[-1] != d:
                continue                # only the newest revision of a repo
            for sub in subs:
                e = _st_entry(sub, label)
                if e:
                    out.append(e)
                for g in sorted(sub.glob("*.gguf")):
                    e = _gguf_entry(g, label, (_hf_name(g) or "") + " · " + re.sub(r"\.gguf$", "", g.name, flags=re.I))
                    if e:
                        out.append(e)
            continue
        e = _st_entry(d, label)
        if e:
            out.append(e)
            dirnames[:] = []
            continue
        for fn in sorted(filenames):
            if fn.lower().endswith(".gguf"):
                e = _gguf_entry(d / fn, label)
                if e:
                    out.append(e)
    return out


def found(extra: list[str] | None = None, ram_mb: int = 0, apple_silicon: bool = False) -> list[dict]:
    """Every model found, newest places first by source order; with whether this machine can run it."""
    out, seen = [], set()
    for label, root in places(extra):
        try:
            rows = _ollama(root) if label == "Ollama" else _walk(root, label)
        except OSError:
            continue
        for e in rows:
            try:
                key = str(Path(e["path"]).resolve())
            except OSError:
                continue
            if key in seen:
                continue
            seen.add(key)
            need_mb = int(e["size_bytes"] * 1.2 / (1 << 20))
            if e.get("blocked_why"):
                e["runs_here"], e["why"] = False, e.pop("blocked_why")
            elif e["format"] == "safetensors" and not apple_silicon:
                e["runs_here"], e["why"] = False, "this format runs on Apple silicon Macs only"
            elif ram_mb and need_mb > ram_mb * 0.75:
                e["runs_here"], e["why"] = False, f"needs about {need_mb // 1024 + 1} GB of memory; too big for this machine"
            else:
                e["runs_here"], e["why"] = True, ""
            e["size_gb"] = round(e["size_bytes"] / (1 << 30), 1)
            out.append(e)
    return out
