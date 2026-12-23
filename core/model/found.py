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
import platform
import re
import sys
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


# ------------------------------------------------------------------ what a language-model GGUF is for (C4)
# Not every 'text' GGUF is a model to talk to: Unsloth and others ship small draft / MTP heads (speculative decoding
# helpers, e.g. MTP/dflash-<model>-Q8_0.gguf) and embedding models (bge, nomic-embed, ...) beside chat models. Only
# 'chat' is offered for Main / Coding.
EMBED_ARCH = {"bert", "nomic-bert", "nomic-bert-moe", "jina-bert-v2", "jina-bert-v3", "neo-bert", "modern-bert",
              "eurobert", "t5encoder", "gemma-embedding", "gemma-embedding2", "llama-embed"}   # (b13171's embedding archs;
# 'pangu-embedded' is a chat model despite its name)
DRAFT_WORD = re.compile(r"(^|[^a-z0-9])(mtp|dflash|draft|eagle3?|nextn|medusa)([^a-z0-9]|$)", re.I)
DRAFT_ARCH = re.compile(r"(_mtp|-mtp|mtp$|dflash|eagle|nextn|medusa|draft)", re.I)
SMALL_BYTES = 3 << 30         # draft heads and embedding models are small; a full chat model with MTP layers is not
EMBED_WORD = re.compile(r"(^|[^a-z0-9])(bge|e5|gte|embed|embedding|embeddings|minilm|reranker|rerank)([^a-z0-9]|$)",
                        re.I)


def gguf_use(p: Path, info: dict | None = None) -> str:
    """'chat' | 'draft' | 'embedding' | 'projector' | 'image' | 'other' for a GGUF: from its header (architecture,
    general.type, pooling) and, for draft heads, the names its makers give them (MTP/dflash/draft folders)."""
    i = info if info is not None else gguf_info(p)
    low = str(p).lower()
    if "mmproj" in p.name.lower():
        return "projector"
    small = sum(_size(x) for x in split_parts(p)) < SMALL_BYTES       # a name alone never demotes a big model
    named_draft = bool(DRAFT_WORD.search(p.name) or DRAFT_WORD.search(p.parent.name))
    if not i:
        return "draft" if named_draft and small else "chat"
    if i["kind"] == "image":
        return "image"
    if i["kind"] == "other":
        return "projector" if (i.get("arch") or "").lower() in ("clip", "clip_vision", "mmproj") else "other"
    kv = i.get("kv") or {}
    arch = (i.get("arch") or "").lower()
    gtype = str(kv.get("general.type") or "").lower()
    if gtype in ("mmproj", "projector"):
        return "projector"
    if gtype in ("adapter", "imatrix", "draft", "mtp"):
        return "draft" if gtype in ("draft", "mtp") else "other"
    blocks = kv.get(f"{i.get('arch')}.block_count")
    if DRAFT_ARCH.search(arch) or (named_draft and (small or (isinstance(blocks, int) and blocks <= 4))):
        return "draft"
    if arch in EMBED_ARCH or f"{i.get('arch')}.pooling_type" in kv or (
            small and EMBED_WORD.search(p.name) and "instruct" not in low and "chat" not in low):
        return "embedding"
    return "chat"


USE_WHY = {
    "draft": "this is a draft / MTP head (a helper that speeds up its big model), not a model to talk to; use the "
             "big model it belongs to",
    "embedding": "this is an embedding model (it turns text into numbers for search), not a model to talk to",
    "projector": "this is a vision projector (mmproj), not a model to talk to; use the model file next to it",
    "image": "this is a picture model, listed under Settings > Pictures",
    "other": "this file is a part of another model, not a model to talk to",
}


# ------------------------------------------------------------------ will it fit: how llama.cpp actually loads
# llama.cpp maps the file (mmap: the weights are file pages the system can drop and read back, not copied memory) and,
# with --fit (on by default in the pinned b13171, used by Turtle's launch), places as many layers / experts on the GPU
# as fit and leaves the rest mapped for the CPU. So the limit is the Mac's memory minus what macOS and apps keep, not
# 75% of it. A mixture-of-experts model touches only its active experts per token: when the whole file is a little
# bigger than that budget, the experts it does not use stay on disk until needed (slower, still runs).
# bytes per block, elements per block (ggml-common.h)
GGML_BLOCK = {0: (4, 1), 1: (2, 1), 30: (2, 1), 2: (18, 32), 3: (20, 32), 6: (22, 32), 7: (24, 32), 8: (34, 32),
              9: (36, 32), 10: (84, 256), 11: (110, 256), 12: (144, 256), 13: (176, 256), 14: (210, 256),
              15: (292, 256), 16: (66, 256), 17: (74, 256), 18: (98, 256), 19: (50, 256), 20: (18, 32), 21: (110, 256),
              22: (82, 256), 23: (136, 256), 29: (56, 256), 34: (54, 256), 35: (66, 256), 39: (17, 32)}
EXPERT_TENSOR = re.compile(r"\.ffn_(gate|up|down|gate_up)_exps\.")
BLOCK_NO = re.compile(r"blk\.(\d+)\.")
OS_RESERVE_MB = 4096           # macOS + the owner's apps (at least; 15% of memory on bigger machines)
KV_MB_PER_1K = 40              # the KV cache (q8_0) per 1024 tokens when the model's header cannot tell (cautious)
MIN_CTX = 8192                 # the smallest context a turn can work with
WORK_CTX = 32768               # 0.1.8-test.4 (owner 2026-12-23: "set the bare minimum context to 32k"; at ~14K Turtle
                               # "can't even plan a task, it just keeps looping"): on machines above SMALL_MAC_MB a model
                               # is offered as the working model only at this context or more. Small Macs keep
                               # SMALL_CTX (owner 2026-12-17: an 8 GB Mac froze at 32K) and work in small steps.
METAL_MARGIN_MB = 512          # 0.1.8-test.4 MoE plan: kept free under Metal's line besides the estimate (unmeasured)
OFFLOAD_SOFT = 0.35            # Apple silicon, mixture-of-experts: the share of expert weights Turtle moves to the CPU
                               # before it prefers a smaller context (>= WORK_CTX); more is allowed when nothing else
                               # reaches WORK_CTX. CONVENTIONAL until the owner's Mac measures tokens/s per share.
LAUNCH_CTX = 32768             # the context a model is started with when it does not say (and nothing smaller fits)
SERVER_MB = 900                # the engine's own buffers (compute, logits, server). Measured 2026-12-17 (4B at 16k,
                               # llama.cpp b13171, CPU box, N=1): ~830 MB with the small-Mac arguments (-np 1 -ub 256),
                               # ~1,300 MB with the defaults bigger machines keep. GitHub's 7 GB macOS
                               # runner (run 50128745713, a VM with NO Metal GPU, CPU backend, N=1 per row): engine
                               # RSS exceeded this estimate by 350-460 MB at 8k/16k, while the machine's used-memory
                               # rise matched it within 70 MB; no swap even at 32k. Kept until a Metal Mac is measured:
                               # 1,360 MB here would leave 8 GB Macs no model at all (need 4B at 8k > 4,096 MB budget)
ENGINE_OVERHEAD_MB = 400       # what the engine took beyond that estimate on the 7 GB runner (small-mac run 50147888694,
                               # 4B, N=1 per row: engine RSS +300 to +950 MB over the prediction, 16k worst). Added to
                               # every prediction (0.1.6): an 8 GB Mac now gets 4B at 8k, not 16k; the memory guard
                               # stays the backstop for the larger readings until a Metal Mac is measured.
PROMPT_CACHE_MB = 1024         # llama-server --cache-ram above SMALL_MAC_MB (its default 8192 MiB was never limited: engines
                               # grew up to +7.6 GB per bench row, bench v4 2026-12-22). Measured 2026-12-22 (4B at 16k,
                               # -np 1, b13171, CPU box, N=1, scratch/cacheram): a 1.9K-token prompt, then a short other
                               # one, then the first again: 0 -> re-read in full (1,877 tokens, 94 s), 256 -> in full
                               # (129 s), 1024 -> 521 tokens (22 s), 8192 -> 521 (25 s); RSS at the end 3.8 / 4.5 / 4.5 /
                               # 4.6 GB. Only memory left in the model budget after the model at its context is given to
                               # it (prompt_cache_mb), never on small machines: memory and context before speed (Turtle
                               # binder). CONVENTIONAL until a Metal Mac is measured.
SMALL_MAC_MB = 9000            # machines up to this much memory are "small" (8 GB Macs report 8192)
SMALL_CTX = 16384              # small machines: the context is at most this (owner 2026-12-17: an 8 GB Mac swapped
                               # and froze with the 4B model at 32k; a user uninstalled)
CTX_STEPS = (262144, 131072, 65536, 49152, 32768, 24576, 16384, 12288, 8192)


def model_budget_mb(ram_mb: int) -> int:
    """Memory a model (weights + KV cache + engine buffers) may use on a machine with ram_mb: what is left after macOS
    and the owner's apps, and on 8-16 GB machines at most 55% / 60% of memory (owner 2026-12-17: never swap)."""
    b = ram_mb - max(OS_RESERVE_MB, ram_mb * 0.15)
    if ram_mb <= SMALL_MAC_MB:
        b = min(b, ram_mb * 0.55)
    elif ram_mb <= 17000:
        b = min(b, ram_mb * 0.60)
    return int(b)


def kv_mb_per_1k(p: Path | None) -> float | None:
    """The KV cache (q8_0, 34 bytes per 32 values) per 1024 tokens of context, from a GGUF header: attention layers x
    (K heads x key length + V heads x value length). Hybrid models (Qwen3.5: full_attention_interval 4) keep a cache
    for their attention layers only. None when the header does not tell."""
    i = gguf_info(p) if p and Path(p).is_file() else None
    if not i:
        return None
    kv, a = i.get("kv") or {}, i.get("arch") or ""
    n, h = kv.get(f"{a}.block_count"), kv.get(f"{a}.attention.head_count_kv")
    if isinstance(h, list):
        h = max([x for x in h if isinstance(x, int)] or [0])
    if not (isinstance(n, int) and isinstance(h, int) and n > 0 and h > 0):
        return None
    emb, heads = kv.get(f"{a}.embedding_length"), kv.get(f"{a}.attention.head_count")
    dflt = emb // heads if isinstance(emb, int) and isinstance(heads, int) and heads else None
    kl, vl = kv.get(f"{a}.attention.key_length") or dflt, kv.get(f"{a}.attention.value_length") or dflt
    if not (isinstance(kl, int) and isinstance(vl, int)):
        return None
    hk = kv.get(f"{a}.attention.head_count_kv")
    if isinstance(hk, list):
        # 0.1.8-test.4: a per-layer list (hybrid models write 0 for their recurrent / linear-attention layers): only the
        # layers with KV heads keep a cache, each with its own head count
        per = sum(x for x in hk if isinstance(x, int) and x > 0)
        if per > 0:
            return per * (kl + vl) * 34 / 32 * 1024 / (1 << 20)
    every = kv.get(f"{a}.full_attention_interval")
    layers = n // every if isinstance(every, int) and every > 1 else n
    if not (isinstance(every, int) and every > 1):
        # 0.1.8-test.4: a hybrid model whose header does not say which layers attend (new architectures, e.g. Qwen4's
        # qwen4exp): the layers that carry K projections in the tensor list are the ones with a cache (recurrent /
        # linear-attention layers have none); 25% added for side caches (Qwen4's attention indexer keys)
        s = tensor_summary(Path(p))
        if s and 0 < len(s["attn_layers"]) < n:
            return len(s["attn_layers"]) * h * (kl + vl) * 34 / 32 * 1024 / (1 << 20) * 1.25
    return layers * h * (kl + vl) * 34 / 32 * 1024 / (1 << 20)


def need_mb(weights_mb: float, kv1k: float | None, ctx: int) -> int:
    """Memory a text model needs loaded at a context: weights (the file size: mmap), KV cache, engine buffers and the
    measured engine overhead. The prompt cache is not in it: it only gets memory left over (prompt_cache_mb)."""
    return int(weights_mb + (kv1k if kv1k is not None else KV_MB_PER_1K) * ctx / 1024 + SERVER_MB + ENGINE_OVERHEAD_MB)


APPLE_SILICON = sys.platform == "darwin" and platform.machine() == "arm64"


def metal_limit_mb(ram_mb: int) -> int:
    """0.1.7 (owner's 32 GB Mac crashed loading the 35B-A3B, 2026-12-21): on Apple silicon llama.cpp puts the whole
    model file in GPU buffers macOS keeps wired; Metal's working-set limit is about 2/3 of memory up to 36 GB and about
    3/4 above. Past it the Mac can stall or restart, so nothing is started past this line (mixture-of-experts models
    count in full here: their idle experts are not paged out on Metal)."""
    return int(ram_mb * (2 / 3 if ram_mb <= 36 * 1024 else 0.75)) - 512


def moe_plan(weights_mb: float, kv1k: float | None, ram_mb: int, want: int, expert_mb: float,
             layers_mb: list[float] | None = None) -> dict | None:
    """0.1.8-test.4, Apple silicon, mixture-of-experts GGUF (owner 2026-12-23: Unsloth Studio runs the 35B-A3B at ~200K
    on his 32 GB Mac, Turtle at ~14K). Before, the WHOLE file counted against Metal's wired line (metal_limit_mb), so
    a 19-22 GB file left almost nothing for the KV cache. llama.cpp can keep the experts of the first N layers on the
    CPU (--n-cpu-moe N): those stay in the mapped file, which macOS can page, and only the rest is wired for the GPU.
    So two lines hold, each for what it limits:
      everything (weights + KV + engine) <= model_budget_mb   (the Mac's memory after macOS and the owner's apps)
      GPU part (weights - experts on CPU + KV + engine) <= metal_limit_mb   (Metal's wired line: past it the Mac can
                                                                             stall or restart, 2026-12-21)
    The largest context step <= want is taken whose CPU share of the experts stays <= OFFLOAD_SOFT (speed), among
    steps >= WORK_CTX; then any share; then steps below WORK_CTX. {context, n_cpu_moe, offload, gpu_mb, need_mb};
    n_cpu_moe from layers_mb (expert MB per layer, layer order) when given, else from an even split. None: no step
    from MIN_CTX up fits either line."""
    steps = [want] + [s for s in CTX_STEPS if s < want]
    tries = [(c, soft) for soft in (True, False) for c in steps if c >= WORK_CTX] + \
            [(c, False) for c in steps if MIN_CTX <= c < WORK_CTX]
    for c, soft in tries:
        pl = moe_at(weights_mb, kv1k, ram_mb, c, expert_mb, layers_mb)
        if pl and not (soft and pl["offload"] > OFFLOAD_SOFT):
            return pl
    return None


def moe_at(weights_mb: float, kv1k: float | None, ram_mb: int, ctx: int, expert_mb: float,
           layers_mb: list[float] | None = None) -> dict | None:
    """moe_plan at exactly this context: {context, n_cpu_moe, offload, gpu_mb, need_mb}, or None when it passes the
    model budget or even every expert on the CPU leaves the GPU part past Metal's line."""
    need = need_mb(weights_mb, kv1k, ctx)
    if need > model_budget_mb(ram_mb):
        return None
    # what stays on the GPU must also leave room the estimate does not see at large contexts (attention mask and
    # compute buffers grow with the context; recurrent state): METAL_MARGIN_MB + 1 MB per 1K tokens (check M4)
    move = max(0.0, need - (metal_limit_mb(ram_mb) - METAL_MARGIN_MB - ctx // 1024))   # MB of experts to the CPU
    if move > expert_mb:
        return None
    n, moved = 0, 0.0
    if move > 0:
        per = layers_mb or [expert_mb / 48] * 48
        while moved < move and n < len(per):
            moved += per[n]
            n += 1
        if moved < move:
            return None
    return {"context": ctx, "n_cpu_moe": n, "offload": round(moved / expert_mb, 3) if expert_mb else 0.0,
            "gpu_mb": int(need - moved), "need_mb": need}


def metal_context(weights_mb: float, kv1k: float | None, ram_mb: int, want: int,
                  expert_mb: float = 0) -> int | None:
    """The largest context step <= want whose need stays under metal_limit_mb; None when not even MIN_CTX does.
    A mixture-of-experts model (expert_mb > 0) may keep part of its experts on the CPU (moe_plan)."""
    if expert_mb:
        pl = moe_plan(weights_mb, kv1k, ram_mb, want, expert_mb)
        return pl["context"] if pl else None
    for c in [want] + [s for s in sorted(CTX_STEPS, reverse=True) if MIN_CTX <= s < want]:
        if need_mb(weights_mb, kv1k, c) <= metal_limit_mb(ram_mb):
            return c
    return None


def fit_context(weights_mb: float, kv1k: float | None, ram_mb: int, want: int | None = None,
                expert_mb: float = 0) -> int | None:
    """The largest context (<= want, the model's own default; at most SMALL_CTX on small machines) at which the model
    fits this machine's model budget; None when it does not fit even at MIN_CTX. ram_mb 0 (unknown) = want.
    expert_mb: a mixture-of-experts model's expert weights; on Apple silicon part of them may stay on the CPU
    (moe_plan), so Metal's line limits only the rest."""
    want = int(want or LAUNCH_CTX)
    if not ram_mb:
        return want
    if ram_mb <= SMALL_MAC_MB:
        want = min(want, SMALL_CTX)
    if APPLE_SILICON and expert_mb:
        pl = moe_plan(weights_mb, kv1k, ram_mb, want, expert_mb)
        return pl["context"] if pl else None
    budget = model_budget_mb(ram_mb)
    if APPLE_SILICON:                  # 0.1.7: advice, lists and the start gate say the same thing (metal_limit_mb)
        budget = min(budget, metal_limit_mb(ram_mb))
    for c in [want] + [s for s in CTX_STEPS if s < want]:
        if c >= MIN_CTX and need_mb(weights_mb, kv1k, c) <= budget:
            return c
    return None


NATIVE_CTX_MAX = 262144        # a model's own context (its header) is used up to this; beyond it the KV cache and the
                               # prompt time grow for jobs Turtle splits anyway


def native_context(p: Path | None) -> int | None:
    """0.1.8-test.4: the context a GGUF says it was trained for ({arch}.context_length), at most NATIVE_CTX_MAX; None
    when the header does not say. A model from another app's folder used to start at LAUNCH_CTX (32K) at most,
    whatever it supports (Unsloth Studio runs the same files at ~200K)."""
    i = gguf_info(Path(p)) if p and Path(p).is_file() else None
    c = ((i or {}).get("kv") or {}).get(f"{(i or {}).get('arch')}.context_length")
    return min(int(c), NATIVE_CTX_MAX) if isinstance(c, int) and c >= MIN_CTX else None


def below_floor(ctx: int | None, ram_mb: int) -> bool:
    """A model that runs here only below WORK_CTX is not offered as the working model on machines above SMALL_MAC_MB
    (owner 2026-12-23); small machines keep their smaller cap and work in small steps."""
    return bool(ctx) and bool(ram_mb) and ram_mb > SMALL_MAC_MB and int(ctx) < WORK_CTX


def floor_why(ctx: int) -> str:
    return (f"runs here only at {int(ctx) // 1024}K of context; Turtle needs at least {WORK_CTX // 1024}K to plan and "
            "work. Choose a smaller version (quant) of it or a smaller model")


def prompt_cache_mb(weights_mb: float, kv1k: float | None, ctx: int, ram_mb: int) -> int:
    """llama-server's prompt cache (--cache-ram, MiB) for a model at ctx on a machine with ram_mb: PROMPT_CACHE_MB when
    that much is left in the model budget (and under Metal's line on Apple silicon) after the model at its context,
    else 0. The model and its context come first; the cache only speeds up a prompt that comes back after another one
    (measured: at 256 MiB nothing was reused, so a smaller cache is not offered). 0 on small machines and when
    the memory is unknown."""
    if not ram_mb or ram_mb <= SMALL_MAC_MB:
        return 0
    budget = model_budget_mb(ram_mb)
    if APPLE_SILICON:
        budget = min(budget, metal_limit_mb(ram_mb))
    return PROMPT_CACHE_MB if budget - need_mb(weights_mb, kv1k, ctx) >= PROMPT_CACHE_MB else 0


def tensor_bytes(dims: tuple, t: int) -> int | None:
    b = GGML_BLOCK.get(t)
    if not b:
        return None
    n = 1
    for d in dims:
        n *= int(d)
    return n * b[0] // b[1]


LAZY_MIN_BYTES = 4 << 30       # llama.cpp --lazy-mode auto (default; b13171 has it): lookup tables such as Qwen4's
LAZY_MIN_ROWS = 1_000_000      # 20B-parameter n-gram / per-layer embedding (11.52 GB in every Unsloth quant's 2nd
                               # shard) are read row by row from disk, never wired for the GPU (Unsloth Studio does
                               # not count them either: reports/RESEARCH_018_TEST4_CONTEXT.md 3.1). Rule: one tensor of at
                               # least 4 GiB with at least a million rows (a lookup, not a weight matrix)
ATTN_KV_TENSOR = re.compile(r"^blk\.(\d+)\.(attn_k|attn_kv_a_mqa|attn_k_b|attn_qkv)\.weight$")


def tensor_summary(p: Path) -> dict | None:
    """{total, expert, layer_expert: {layer: bytes}, lazy, attn_layers: set} over all parts of a GGUF, from the tensor
    lists; None when a header or a tensor type cannot be read."""
    tot = exp = lazy = 0
    per: dict[int, int] = {}
    attn: set = set()
    for part in split_parts(p):
        j = gguf_info(part, tensors=True)
        if not j:
            return None
        for name, (dims, t) in (j.get("tensors") or {}).items():
            b = tensor_bytes(dims, t)
            if b is None:
                return None
            tot += b
            if EXPERT_TENSOR.search("." + name):
                exp += b
                m = BLOCK_NO.match(name)
                if m:
                    per[int(m[1])] = per.get(int(m[1]), 0) + b
            elif b >= LAZY_MIN_BYTES and dims and max(int(d) for d in dims) >= LAZY_MIN_ROWS:
                lazy += b
            a = ATTN_KV_TENSOR.match(name)
            if a:
                attn.add(int(a[1]))
    return {"total": tot, "expert": exp, "layer_expert": per, "lazy": lazy, "attn_layers": attn}


def lazy_bytes(p: Path) -> int:
    """Bytes of a GGUF (all parts) the engine reads from disk on demand (LAZY_MIN_BYTES); 0 when none or unreadable."""
    try:
        s = tensor_summary(p) if p.is_file() else None
    except OSError:
        s = None
    return int((s or {}).get("lazy") or 0)


def charged_bytes(p: Path, size: int | None = None) -> int:
    """What a GGUF costs in memory when loaded: the size of all its parts minus what is read lazily from disk."""
    if size is None:
        size = sum(x.stat().st_size for x in split_parts(p) if x.is_file())
    return max(0, int(size) - lazy_bytes(p))


def moe_split(p: Path) -> dict | None:
    """{experts, used, total_bytes, expert_bytes, active_bytes} for a mixture-of-experts GGUF (all parts of a split),
    from the tensor list; None for a dense model or when the header cannot tell."""
    i = gguf_info(p)
    if not i or i.get("kind") != "text":
        return None
    kv = i.get("kv") or {}
    a = i.get("arch") or ""
    n, used = kv.get(f"{a}.expert_count"), kv.get(f"{a}.expert_used_count")
    if not (isinstance(n, int) and isinstance(used, int) and n > 1 and 0 < used < n):
        return None
    s = tensor_summary(p)
    if not s:
        return None
    tot, exp, per = s["total"] - s["lazy"], s["expert"], s["layer_expert"]
    if not tot or not exp:
        return None
    blocks = kv.get(f"{a}.block_count")
    nb = blocks if isinstance(blocks, int) and blocks > 0 else (max(per) + 1 if per else 0)
    return {"experts": n, "used": used, "total_bytes": tot, "expert_bytes": exp,
            "active_bytes": tot - exp + exp * used // n,
            # expert bytes per layer in layer order (llama.cpp --n-cpu-moe N moves the first N layers' experts)
            "layer_expert_bytes": [per.get(i, 0) for i in range(nb)]}


def gguf_fit(p: Path, size: int, ram_mb: int, want: int | None = None) -> dict:
    """{ok, how: 'fits'|'moe'|'too_big'|'unknown', why, need_mb, budget_mb, context} for a GGUF on a machine with ram_mb
    of memory, as llama.cpp loads it (mmap + --fit; MoE active experts) at the context fit_context picks (want: the
    model's own context; LAUNCH_CTX when not given). ram_mb 0 = unknown machine: ok."""
    if not ram_mb:
        return {"ok": True, "how": "unknown", "why": "", "need_mb": None, "budget_mb": None, "context": None}
    budget = model_budget_mb(ram_mb)
    size = max(0, size - lazy_bytes(p))       # lookup tables read from disk on demand are not loaded
    w = size / (1 << 20)
    kv1k = kv_mb_per_1k(p)
    m = moe_split(p) if p.is_file() else None
    if APPLE_SILICON and m:
        # 0.1.8-test.4: part of the experts may stay on the CPU (moe_plan); the context it gets and the share moved
        pl = apple_plan(p, size, ram_mb, want, m)
        if pl:
            moved = pl["n_cpu_moe"] > 0
            return {"ok": True, "how": "moe" if moved else "fits", "need_mb": pl["need_mb"], "budget_mb": budget,
                    "context": pl["context"], "n_cpu_moe": pl["n_cpu_moe"], "offload": pl["offload"],
                    "why": (f"runs at {pl['context'] // 1024}K of context with {round(pl['offload'] * 100)}% of its "
                            "experts on the CPU (a little slower; the rest on the GPU)") if moved else ""}
    ctx = fit_context(w, kv1k, ram_mb, want)
    if ctx and not (APPLE_SILICON and m):
        return {"ok": True, "how": "fits", "why": "", "need_mb": need_mb(w, kv1k, ctx), "budget_mb": budget,
                "context": ctx}
    need = need_mb(w, kv1k, MIN_CTX)
    if m and w <= ram_mb * 0.95 and not APPLE_SILICON:     # Metal keeps every expert in wired GPU memory
        actx = fit_context(m["active_bytes"] / (1 << 20), kv1k, ram_mb, want)
        if actx:
            return {"ok": True, "how": "moe", "need_mb": need, "budget_mb": budget, "context": actx,
                    "why": (f"runs: a mixture-of-experts model ({m['used']} of {m['experts']} experts per word); the "
                            "parts it is not using are read from disk when needed, so it is slower than a model that "
                            "fits")}
    if APPLE_SILICON:              # the line that refused it (test.4: the model budget alone overstated the room)
        budget = min(budget, metal_limit_mb(ram_mb))
    return {"ok": False, "how": "too_big", "need_mb": need, "budget_mb": budget, "context": None,
            "why": f"needs about {need // 1024 + 1} GB of memory and this machine has about {budget // 1024} GB for "
                   "models; too big for this machine"}


def apple_plan(p: Path, size: int, ram_mb: int, want: int | None = None, m: dict | None = None) -> dict | None:
    """moe_plan for a GGUF file on this machine (exact expert bytes per layer from its tensor list); None for a dense
    model, an unreadable header, or when it does not fit. want None = LAUNCH_CTX; small machines cap at SMALL_CTX."""
    m = m if m is not None else (moe_split(p) if p.is_file() else None)
    if not m or not ram_mb:
        return None
    w = size / (1 << 20)
    want = int(want or LAUNCH_CTX)
    if ram_mb <= SMALL_MAC_MB:
        want = min(want, SMALL_CTX)
    layers = [b / (1 << 20) for b in m.get("layer_expert_bytes") or []] or None
    return moe_plan(w, kv_mb_per_1k(p), ram_mb, want, m["expert_bytes"] / (1 << 20), layers)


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
    use = gguf_use(p)
    if use in ("image", "projector", "other"):
        return None       # a picture model's part or a projector: never offered as a model to talk to (Pictures lists it)
    e = {"path": str(p), "format": "gguf", "source": label, "name": name or re.sub(r"\.gguf$", "", p.name, flags=re.I),
         "size_bytes": size, "kind": use}
    if use != "chat":
        e["blocked_why"] = USE_WHY[use]       # listed (the owner sees what it is), never offered for Main / Coding
    return e


def _hf_name(p: Path) -> str | None:
    """org/name from a Hugging Face cache path (.../models--org--name/snapshots/<rev>/...)."""
    for part in p.parts:
        if part.startswith("models--"):
            return part[len("models--"):].replace("--", "/")
    return None


CUDA_ONLY = ("bitsandbytes", "gptq", "awq", "aqlm", "exl2", "fbgemm_fp8")


ST_MARKERS = ("modules.json", "config_sentence_transformers.json", "1_Pooling")   # sentence-transformers layout


def st_use(d: Path, cfg: dict | None = None, name: str | None = None) -> str:
    """'chat' | 'embedding' for a safetensors (MLX / Hugging Face) folder (check m5): embedding models are often built on
    a causal LM and declare e.g. Qwen3ForCausalLM (Qwen3-Embedding), so the architecture alone does not tell. They are
    told by the sentence-transformers files their makers ship (modules.json, config_sentence_transformers.json,
    1_Pooling/) or by their name (Qwen3-Embedding-8B, bge-m3, gte-Qwen2-7B-instruct, ...-reranker)."""
    if any((d / m).exists() for m in ST_MARKERS):
        return "embedding"
    if cfg is None:
        try:
            cfg = json.loads((d / "config.json").read_text(errors="replace"))
        except (OSError, ValueError):
            cfg = {}
    arch = " ".join(a for a in ((cfg or {}).get("architectures") or []) if isinstance(a, str))
    if re.search(r"(Embedding|ForSequenceClassification|Reranker)", arch):
        return "embedding"
    nm = name or _hf_name(d) or d.name
    if EMBED_WORD.search(nm) and "chat" not in nm.lower():
        return "embedding"
    return "chat"


def _lamq_entry(d: Path, label: str) -> dict | None:
    """A LookAtMyQuant packed model folder (lamq.info): runs with the lamq engine, Apple silicon only."""
    import lamq
    li = lamq.info(d)
    if not li:
        return None
    size = sum(_size(f) for f in d.rglob("*") if f.is_file())
    return {"path": str(d), "format": "lamq", "source": label, "name": _hf_name(d) or d.name, "size_bytes": size,
            "kind": "chat", "resident_mb": li["resident_mb"], "streams": li["streams"], "lamq_format": li["format"]}


def _st_entry(d: Path, label: str) -> dict | None:
    e = _lamq_entry(d, label)
    if e:
        return e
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
    e["kind"] = st_use(d, cfg, name)      # m5: an embedding model on a causal-LM base is never offered for chat
    e["model_type"] = cfg.get("model_type") if isinstance(cfg.get("model_type"), str) else None
    tc = cfg.get("text_config") if isinstance(cfg.get("text_config"), dict) else {}
    e["text_model_type"] = tc.get("model_type") if isinstance(tc.get("model_type"), str) else None
    if e["kind"] != "chat":
        e["blocked_why"] = USE_WHY[e["kind"]]   # listed (the owner sees what it is), never offered for Main / Coding
    elif qm in CUDA_ONLY or (qm and qm != "mlx" and "bnb" in name.lower()):
        e["blocked_why"] = "this model's compression only runs on NVIDIA graphics cards"
    elif is_tfq(d, cfg):
        e["blocked_why"] = TFQ_WHY
    return e


# TensorFold's own quantization ('TFQ', e.g. Qwen4-35B-A3B-TFQ-4.60): its weights are packed for TensorFold's engine
# (tensorfold serve); mlx-lm and llama.cpp, the engines Turtle ships, cannot load them.
TFQ_WHY = ("this copy uses TensorFold's own compression (TFQ), which only TensorFold's engine runs; Turtle's engines "
           "cannot load it (use a GGUF or MLX copy of the same model)")


def is_tfq(d: Path, cfg: dict) -> bool:
    qc = cfg.get("quantization_config") if isinstance(cfg.get("quantization_config"), dict) else {}
    qm = str(qc.get("quant_method") or qc.get("format") or "").lower()
    return bool(re.search(r"(^|[^a-z])tfq([^a-z]|$)", d.name.lower()) or "tfq" in qm or "tensorfold" in qm)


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
          engine_cannot_run=None, mlx_cannot_run=None) -> list[dict]:
    """Every language model found, newest places first by source order; with whether this machine can run it
    (engine_cannot_run(path) -> reason, for a GGUF the pinned engine is too old for; mlx_cannot_run(folder) -> reason,
    for an MLX folder whose model_type the pinned mlx-lm has no code for). Picture-model parts and projectors are not
    listed: they are told apart by their headers (organism image models lists picture models). Draft / MTP heads and
    embedding models are listed with their kind and never as runnable (C4)."""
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
            e.setdefault("kind", "chat")
            need_mb = int(e["size_bytes"] * 1.2 / (1 << 20))
            if e.get("blocked_why"):
                e["runs_here"], e["why"] = False, e.pop("blocked_why")
            elif e["format"] == "gguf" and engine_cannot_run and (ecr := engine_cannot_run(Path(e["path"]))):
                e["runs_here"], e["why"] = False, ecr
            elif e["format"] == "lamq":
                import lamq
                f = lamq.fit(e["resident_mb"], ram_mb, apple_silicon, e.get("streams", False))
                e["runs_here"], e["why"] = f["ok"], f["why"]
                if f["note"]:
                    e["note"] = f["note"]
            elif e["format"] == "safetensors" and not apple_silicon:
                e["runs_here"], e["why"] = False, "this format runs on Apple silicon Macs only"
            elif e["format"] == "safetensors" and mlx_cannot_run and (mcr := mlx_cannot_run(Path(e["path"]))):
                e["runs_here"], e["why"] = False, mcr
            elif e["format"] == "gguf":
                fit = gguf_fit(Path(e["path"]), e["size_bytes"], ram_mb)
                e["runs_here"], e["fit"] = fit["ok"], fit["how"]
                e["why"] = fit["why"] if not fit["ok"] else ""
                if fit["ok"] and fit["how"] == "moe":
                    e["note"] = fit["why"]
            elif ram_mb and need_mb > ram_mb * 0.75:        # MLX loads all weights into GPU memory (wired limit ~75%)
                e["runs_here"], e["why"] = False, f"needs about {need_mb // 1024 + 1} GB of memory; too big for this machine"
            else:
                e["runs_here"], e["why"] = True, ""
            e["size_gb"] = round(e["size_bytes"] / (1 << 30), 1)
            out.append(e)
    for e in out:          # an MLX copy that cannot run: point at a copy of the same model that can (owner 2026-12-14)
        if not e["runs_here"] and e.get("kind") == "chat":
            k = family(e["name"])
            alt = next((x for x in out if x is not e and x["runs_here"] and x.get("kind") == "chat" and k
                        and family(x["name"]) == k), None)
            if alt:
                e["alternative"] = alt["path"]
                e["why"] += f"; the {alt['format'].upper()} copy can run: {alt['name']}"
    return out


FAMILY = re.compile(r"([a-z][a-z0-9.]*?-?\d+(?:\.\d+)?b(?:-a\d+(?:\.\d+)?b)?)(?![a-z0-9])", re.I)


def family(name: str) -> str | None:
    """'qwen4-35b-a3b' from 'unsloth/Qwen4-35B-A3B-GGUF · Qwen4-35B-A3B-UD-IQ2_M' or 'Qwen4-35B-A3B-TFQ-4.60': the same
    model in another format or compression."""
    base = name.split("·")[-1].split("/")[-1].strip().lower()
    m = FAMILY.search(base)
    return m.group(1) if m else None
