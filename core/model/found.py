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
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$")     # case as llama.cpp compares it (exact)
SPLIT_ANY = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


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


# ------------------------------------------------------------------ what a file is, from its own header
# A GGUF names its architecture (general.architecture) and lists its tensors; that, not the file name, says whether
# it is a language model, a picture model's diffusion part, or a vision projector. Picture-model GGUFs (Qwen-Image and
# others made for stable-diffusion.cpp / ComfyUI) use these architectures or no architecture at all (llama.cpp cannot
# load a GGUF without one), and diffusion tensor names.
DIFFUSION_ARCH = {"qwen_image", "flux", "sd1", "sd2", "sdxl", "sd3", "aura", "hidream", "wan", "ltxv", "hyvid",
                  "cosmos", "lumina2", "chroma", "hunyuan_image", "hunyuan_video", "z_image", "ovis_image", "pixart",
                  "stable_diffusion", "unet", "dit", "mmdit"}
NOT_TEXT_ARCH = {"clip", "clip_vision", "mmproj", "t5encoder", "vae"}
DIFFUSION_TENSOR = re.compile(r"(^|\.)(img_in|txt_in|double_blocks|single_blocks|joint_blocks|transformer_blocks|"
                              r"input_blocks|output_blocks|time_embed|time_text_embed|timestep_embedder|x_embedder|"
                              r"diffusion_model)\.")
GGML_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1", 8: "Q8_0", 9: "Q8_1", 10: "Q2_K",
              11: "Q3_K", 12: "Q4_K", 13: "Q5_K", 14: "Q6_K", 15: "Q8_K", 16: "IQ2_XXS", 17: "IQ2_XS", 18: "IQ3_XXS",
              19: "IQ1_S", 20: "IQ4_NL", 21: "IQ3_S", 22: "IQ2_S", 23: "IQ4_XS", 29: "IQ1_M", 30: "BF16", 34: "TQ1_0",
              35: "TQ2_0", 39: "MXFP4"}
_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_INFO_CACHE: dict = {}


# tokenizer keys read before the tokenizer's arrays: llama.cpp refuses a BPE model whose pre-tokenizer it does not know
TOKENIZER_KEEP = ("tokenizer.ggml.model", "tokenizer.ggml.pre")


def gguf_info(p: Path, tensors: bool | None = None) -> dict | None:
    """{arch, name, kv (scalars and strings only), tensors: {name: (dims, type)}, kind} from a GGUF header, or None
    when it is not a GGUF this reads (v2/v3). Reads only the header (tokenizer arrays are skipped, not kept).
    kind: 'text' (a language model llama.cpp runs), 'image' (a picture model's diffusion part), or 'other'
    (projector, encoder-only, unknown). tensors=None reads the tensor list only when the key-values do not settle it."""
    import struct
    try:
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime_ns, tensors)
    except OSError:
        return None
    if key in _INFO_CACHE:
        return _INFO_CACHE[key]
    info = None
    try:
        with open(p, "rb", buffering=1 << 20) as f:
            def u(fmt, n):
                b = f.read(n)
                if len(b) != n:
                    raise ValueError("short")
                return struct.unpack(fmt, b)[0]

            def s(keep=True):
                n = u("<Q", 8)
                if n > 1 << 24:
                    raise ValueError("string too long")
                if not keep or n > 4096:
                    f.seek(n, 1)
                    return None
                return f.read(n).decode("utf-8", "replace")
            if f.read(4) != GGUF_MAGIC or u("<I", 4) not in (2, 3):
                return None
            nt, nk = u("<Q", 8), u("<Q", 8)
            if nk > 1_000_000 or nt > 1_000_000:
                return None
            kv: dict = {}
            for _ in range(nk):
                k = s()
                a0 = kv.get("general.architecture")
                if (not tensors and k.startswith("tokenizer.") and k not in TOKENIZER_KEEP and isinstance(a0, str)
                        and a0.lower() not in DIFFUSION_ARCH | NOT_TEXT_ARCH and f"{a0}.block_count" in kv):
                    break           # a language model: the rest is its tokenizer (megabytes); what we need is read
                t = u("<I", 4)
                if t == 8:
                    v = s(len(k) < 200 and (not k.startswith("tokenizer.") or k in TOKENIZER_KEEP))
                elif t == 9:
                    et, n = u("<I", 4), u("<Q", 8)
                    if et == 8:
                        for _ in range(n):
                            s(False)
                    elif et in _SCALAR:
                        f.seek(struct.calcsize(_SCALAR[et]) * n, 1)
                    else:
                        return None
                    v = None
                elif t in _SCALAR:
                    v = u(_SCALAR[t], struct.calcsize(_SCALAR[t]))
                else:
                    return None
                if v is not None:
                    kv[k] = v
            arch = kv.get("general.architecture") if isinstance(kv.get("general.architecture"), str) else None
            kind = None
            if arch and arch.lower() in DIFFUSION_ARCH:
                kind = "image"
            elif arch and arch.lower() in NOT_TEXT_ARCH:
                kind = "other"
            elif arch and (f"{arch}.block_count" in kv or f"{arch}.context_length" in kv):
                kind = "text"
            ts: dict = {}
            if tensors or (tensors is None and kind is None):
                for _ in range(nt):
                    name = s()
                    nd = u("<I", 4)
                    if nd > 8:
                        return None
                    dims = tuple(u("<Q", 8) for _ in range(nd))
                    ts[name] = (dims, u("<I", 4))
                    f.seek(8, 1)
            if kind is None:
                diff = sum(1 for n in ts if DIFFUSION_TENSOR.search(n))
                if diff and diff * 4 >= len(ts) and "token_embd.weight" not in ts:
                    kind = "image"
                elif arch and "token_embd.weight" in ts:
                    kind = "text"
                else:
                    kind = "other"
            info = {"arch": arch, "name": kv.get("general.name"), "kv": kv, "tensors": ts, "kind": kind,
                    "n_tensors": nt}
    except (OSError, ValueError, struct.error, UnicodeDecodeError):
        info = None
    _INFO_CACHE[key] = info
    return info


def safetensors_header(p: Path) -> dict | None:
    """The JSON header of a .safetensors file (tensor name -> {dtype, shape}), or None."""
    import struct
    try:
        with open(p, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n > 100 << 20:
                return None
            h = json.loads(f.read(n))
        return h if isinstance(h, dict) else None
    except (OSError, ValueError, struct.error):
        return None


QUANT_RE = re.compile(r"(?:^|[-_.])((?:UD-)?(?:I?Q\d_[A-Z0-9_]*[A-Z0-9]|I?Q\d_\d|Q\d_K|BF16|F16|F32|FP8(?:_E4M3FN)?|"
                      r"FP16|MXFP4|E4M3FN))$", re.I)


def quant_of(p: Path, info: dict | None = None) -> str | None:
    """'Q4_K_M' from the file name; else the commonest tensor type in the header ('Q4_K')."""
    stem = re.sub(r"(-\d{5}-of-\d{5})?\.(gguf|safetensors)$", "", p.name, flags=re.I)
    m = QUANT_RE.search(stem)
    if m:
        return m.group(1).upper()
    ts = (info or {}).get("tensors") or {}
    if ts:
        from collections import Counter
        c = Counter(GGML_TYPES.get(t, "") for dims, t in ts.values() if len(dims) >= 2)
        c.pop("", None)
        if c:
            return c.most_common(1)[0][0]
    return None


def kind_of(p: Path) -> str | None:
    """'text' | 'image' | 'other' for a GGUF file; None when the header cannot be read (left to the engine)."""
    i = gguf_info(p)
    return i["kind"] if i else None


def split_parts(p: Path) -> list[Path]:
    """All parts of a split GGUF (name-00001-of-0000N.gguf ...) beside p, named as llama.cpp looks for them; [p] when
    p is not split."""
    m = SPLIT.search(p.name)
    if not m:
        return [p]
    return [p.with_name(p.name[:m.start()] + f"-{i:05d}-of-{m[2]}.gguf") for i in range(1, int(m[2]) + 1)]


def split_missing(p: Path) -> list[str]:
    """Names of the parts of a split GGUF that are not here as readable files (a link to a missing blob counts as
    missing); [] when all are, or when p is not split."""
    out = []
    for x in split_parts(p):
        try:
            if not x.is_file() or x.stat().st_size == 0:
                out.append(x.name)
        except OSError:
            out.append(x.name)
    return out


def split_problem(p: Path) -> str | None:
    """Why a GGUF that is one part of a split model cannot be loaded from this path, or None. llama.cpp finds the other
    parts by the name of the path it is given, so the file must be named name-00001-of-0000N.gguf (the header's
    split.count says whether it is split, whatever the name)."""
    m = SPLIT.search(p.name)
    if not m and SPLIT_ANY.search(p.name):
        return ("this is a part of a split model whose name ends in upper-case .GGUF; the model engine finds the "
                "other parts only by lower-case names (rename the parts to end in .gguf)")
    if m:
        if m[1] != "00001":
            return f"this is part {int(m[1])} of a split model; use {p.name[:m.start()]}-00001-of-{m[2]}.gguf"
        miss = split_missing(p)
        if miss:
            return (f"this model comes in {int(m[2])} parts and {len(miss)} {'is' if len(miss) == 1 else 'are'} not "
                    "here: " + ", ".join(miss[:3]) + " (wait for the download to finish)")
        return None
    if p.suffix.lower() == ".gguf" and "blobs" not in p.parts:
        return None     # a model file by its own name: a split part 1 renamed this way is rare; the engine then says
    i = gguf_info(p, tensors=True)          # split.* keys come after the tokenizer: read the whole header
    n = ((i or {}).get("kv") or {}).get("split.count")
    if isinstance(n, int) and n > 1:
        return (f"this is part 1 of a model split in {n} files, reached by a name llama.cpp cannot use to find the "
                "other parts; use it from the folder that holds all parts (for the Hugging Face cache: the file in "
                "the model's snapshots folder, named ...-00001-of-...gguf)")
    return None


def _gguf_entry(p: Path, label: str, name: str | None = None) -> dict | None:
    low = p.name.lower()
    if "mmproj" in low:
        return None
    m = SPLIT.search(p.name)
    size = _size(p)
    if not m and SPLIT_ANY.search(p.name):
        return None             # a split part named .GGUF: the engine could not find the other parts (split_problem)
    if m:
        if m[1] != "00001" or split_missing(p):
            return None         # a later part, or a model whose other parts are not all here (still downloading)
        # llama.cpp finds the other parts by the name of the path it is given, so a split model in the Hugging Face
        # cache (parts are links to blobs) runs from its snapshot folder, never from the resolved blob path
        size = sum(_size(x) for x in split_parts(p))
    if size < MIN_BYTES or not _is_gguf(p):
        return None
    kind = kind_of(p)
    if kind in ("image", "other"):
        return None       # a picture model's part or a projector: never offered as a model to talk to (Pictures lists it)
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


def found(extra: list[str] | None = None, ram_mb: int = 0, apple_silicon: bool = False,
          engine_cannot_run=None) -> list[dict]:
    """Every language model found, newest places first by source order; with whether this machine can run it
    (engine_cannot_run(path) -> reason, for a GGUF the pinned engine is too old for). Picture-model parts and
    projectors are not listed: they are told apart by their headers (organism image models lists picture models)."""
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
            elif e["format"] == "gguf" and engine_cannot_run and (ecr := engine_cannot_run(Path(e["path"]))):
                e["runs_here"], e["why"] = False, ecr
            elif e["format"] == "safetensors" and not apple_silicon:
                e["runs_here"], e["why"] = False, "this format runs on Apple silicon Macs only"
            elif ram_mb and need_mb > ram_mb * 0.75:
                e["runs_here"], e["why"] = False, f"needs about {need_mb // 1024 + 1} GB of memory; too big for this machine"
            else:
                e["runs_here"], e["why"] = True, ""
            e["size_gb"] = round(e["size_bytes"] / (1 << 30), 1)
            out.append(e)
    return out
