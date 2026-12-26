#!/usr/bin/env python3
"""Picture models are told apart from language models by their own headers, and Pictures lists the owner's own
picture-model files (regression: an owner's Mac, 2026-12, listed a Qwen-Image GGUF as a Main/Coding text model, and
Pictures offered a pinned download of the same name instead of the two Qwen-Image files already on the Mac).

Also: a GGUF built on an architecture the pinned llama.cpp does not know is flagged before use, and the engine's
load error is reported by the line that says why.

Hermetic: real GGUF v3 / safetensors headers written into sparse files (no disk used), temp HOME and data; no network.
  python3 tests/runtime/test_model_kinds.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
ORG = organism_cmd.organism(KIT)
W = Path(tempfile.mkdtemp(prefix="test-model-kinds-")).resolve()
H = W / "home"
HUB = H / ".cache" / "huggingface" / "hub"
GB = 1 << 30
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}" + (f"\n       {str(detail)[:900]}" if detail else ""))


# ------------------------------------------------------------------ real headers, sparse bodies
def _s(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def _kv(k: str, v) -> bytes:
    if isinstance(v, str):
        return _s(k) + struct.pack("<I", 8) + _s(v)
    if isinstance(v, list):          # array of strings (a tokenizer list)
        return _s(k) + struct.pack("<I", 9) + struct.pack("<IQ", 8, len(v)) + b"".join(_s(x) for x in v)
    return _s(k) + struct.pack("<I", 4) + struct.pack("<I", v)


def gguf(p: Path, size: int, kv: dict, tensors: list[tuple[str, tuple, int]]) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(kv)) + b"".join(_kv(k, v) for k, v in kv.items())
    for name, dims, t in tensors:
        head += _s(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims) \
            + struct.pack("<IQ", t, 0)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def safetensors(p: Path, size: int, shapes: dict) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    h = json.dumps({k: {"dtype": "BF16", "shape": v, "data_offsets": [0, 0]} for k, v in shapes.items()}).encode()
    with open(p, "wb") as f:
        f.write(struct.pack("<Q", len(h)) + h)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def hub(repo: str, rel: str) -> Path:
    """Where huggingface_hub puts a file (the link target is the file itself here: links are tested elsewhere)."""
    return HUB / ("models--" + repo.replace("/", "--")) / "snapshots" / "r1" / rel


def qwen_image(p: Path, size: int, txt_dim: int = 4096, with_arch: bool = True, q: int = 12) -> Path:
    pre = "model.diffusion_model."
    ts = [(pre + "img_in.weight", (64, 3072), 30), (pre + "txt_in.in_layer.weight", (txt_dim, 3072), q),
          (pre + "txt_norm.weight", (txt_dim,), 0)] + \
         [(pre + f"transformer_blocks.{i}.attn.to_q.weight", (3072, 3072), q) for i in range(6)] + \
         [(pre + "transformer_blocks.0.img_mlp.gate_up.weight", (3072, 24576), q)]
    kv = {"general.architecture": "qwen_image", "general.quantization_version": 2} if with_arch else {}
    return gguf(p, size, kv, ts)


def text_gguf(p: Path, size: int, arch: str, dim: int = 4096) -> Path:
    return gguf(p, size, {"general.architecture": arch, "general.name": p.stem, f"{arch}.block_count": 2,
                          f"{arch}.context_length": 32768, f"{arch}.embedding_length": dim,
                          "tokenizer.ggml.model": "gpt2", "tokenizer.ggml.tokens": ["a", "b", "c"]},
                [("token_embd.weight", (dim, 1000), 12), ("blk.0.attn_q.weight", (dim, dim), 12)])


def vae(p: Path, z: int) -> Path:
    return safetensors(p, 300 << 20, {"decoder.conv_in.weight": [1152, z, 3, 3], "encoder.conv_in.weight": [96, 3, 3, 3],
                                      "post_quant_conv.weight": [z, z, 1, 1]})


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN",
                      "HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME", "OLLAMA_MODELS", "LLAMA_CACHE")}
    e.update({"HOME": str(H), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "SEEDLING_ENGINE_PLATFORM": "darwin-arm64",
              "PYTHONDONTWRITEBYTECODE": "1"})
    e.update(kw)
    return e


def run(*a, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([*ORG, *a], cwd=str(cwd or W), env=env(), capture_output=True, text=True, timeout=120)


def main() -> int:
    H.mkdir()
    # the owner's Mac: two Qwen-Image 2.1 variants (Unsloth's Q4_K_M in the Hugging Face cache, a Q8_0 in ~/models),
    # Qwen-Image 2.1's text encoder under a name the pinned catalog does not use, its VAE; plus a real text model,
    # an sd.cpp-converted Qwen-Image GGUF without an architecture, an older Qwen-Image (Qwen2.5-VL encoder) and a
    # model built on an architecture the pinned llama.cpp does not know.
    v1 = qwen_image(hub("unsloth/Qwen-Image-2.1-Turbo-GGUF", "qwen-image-2.1-turbo-Q4_K_M.gguf"), 4 * GB)
    v2 = qwen_image(H / "models" / "qwen-image-2.1-Q8_0.gguf", 7 * GB, q=8)
    enc = text_gguf(hub("someone/my-encoders", "q3vl-8b-instruct-Q6_K.gguf"), 6 * GB, "qwen3vl", 4096)
    old_enc = text_gguf(hub("unsloth/Qwen2.5-VL-7B-Instruct-GGUF", "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"), 4 * GB,
                        "qwen2vl", 3584)
    vae21 = vae(hub("unsloth/Qwen-Image-2.1-FP8", "vae/qwen_image_2.1_vae_bf16.safetensors"), 64)
    vae_old = vae(H / "models" / "qwen_image_vae.safetensors", 16)
    chat = text_gguf(hub("unsloth/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf"), 5 * GB, "qwen3")
    noarch = qwen_image(H / "models" / "sdcpp" / "converted-q5_0.gguf", 3 * GB, with_arch=False)
    newer = text_gguf(H / "models" / "Qwen4-14B-Q4_K_M.gguf", 9 * GB, "qwen4zz")
    fl = [("img_in.weight", (64, 3072), 12), ("txt_in.weight", (4096, 3072), 12),
          ("double_blocks.0.img_attn.qkv.weight", (3072, 9216), 12), ("single_blocks.0.linear1.weight", (3072, 21504), 12)]
    flux = gguf(H / "models" / "flux1-dev-Q4_K_S.gguf", 6 * GB, {"general.architecture": "flux"}, fl)
    flux2 = gguf(H / "models" / "chroma-noarch-Q4_0.gguf", 5 * GB, {}, fl)
    edit = qwen_image(H / "models" / "qwen-image-edit-2509-Q4_K_M.gguf", 4 * GB)

    # ---- (1) text-model lists never offer picture models
    r = run("model", "found", "--json")
    rows = json.loads(r.stdout or "[]")
    paths = {e["path"] for e in rows}
    check("found: runs", r.returncode == 0, r.stderr[-400:])
    check("found: a Qwen-Image GGUF (general.architecture qwen_image) is not a text model",
          str(v1) not in paths and str(v2) not in paths, sorted(paths))
    check("found: a converted picture model with no architecture is told apart by its tensors", str(noarch) not in paths)
    check("found: the real text models are listed", str(chat) in paths and str(enc) in paths, sorted(paths))
    nw = [e for e in rows if e["path"] == str(newer)]
    check("found: a model the engine cannot load is listed as not runnable, naming its architecture",
          len(nw) == 1 and nw[0]["runs_here"] is False and "qwen4zz" in nw[0]["why"], nw)
    r = run("model", "import", str(v2))
    check("import: a picture model is refused as a text model, pointing to Pictures",
          r.returncode != 0 and "picture model" in r.stderr, r.stdout + r.stderr)
    r = run("model", "import", str(newer))
    check("import: an architecture the engine does not know is refused up front",
          r.returncode != 0 and "qwen4zz" in r.stderr and "newer engine" in r.stderr, r.stdout + r.stderr)
    # imported before this fix: hidden from the text-model list, never offered as Main
    ix = W / "data" / "models" / "index.json"
    ix.parent.mkdir(parents=True, exist_ok=True)
    ix.write_text(json.dumps({"models": {"qwen-image-2-1": {"path": str(v2), "format": "gguf", "source": "imported",
                                                             "name": v2.name}}}))
    r = run("model", "list", "--json")
    check("list: a picture model imported earlier is not a text-model choice",
          r.returncode == 0 and "qwen-image-2-1" not in r.stdout, r.stdout[-500:] + r.stderr[-300:])

    # ---- (2) Pictures lists the owner's own files
    r = run("image", "models", "--json")
    ms = json.loads(r.stdout).get("models", []) if r.returncode == 0 else []
    loc = [m for m in ms if m.get("local")]
    by = {m["path"]: m for m in loc}
    check("pictures: runs", r.returncode == 0, r.stderr[-500:])
    check("pictures: both of the owner's variants are listed", str(v1) in by and str(v2) in by, [m["path"] for m in loc])
    check("pictures: the converted one without an architecture is listed too", str(noarch) in by)
    a, b = by.get(str(v1), {}), by.get(str(v2), {})
    check("pictures: real size and quant of each", a.get("size_gb") == 4.0 and a.get("quant") == "Q4_K_M"
          and b.get("size_gb") == 7.0 and b.get("quant") == "Q8_0", (a.get("size_gb"), a.get("quant"),
                                                                       b.get("size_gb"), b.get("quant")))
    check("pictures: where each was found", "unsloth/Qwen-Image-2.1-Turbo-GGUF" in a.get("where", "")
          and "~/models" in b.get("where", ""), (a.get("where"), b.get("where")))
    labels = [m["label"] for m in loc]
    check("pictures: names tell variants apart", len(set(labels)) == len(labels) and "Q4_K_M" in a.get("label", "")
          and "Q8_0" in b.get("label", ""), labels)
    check("pictures: no pinned download offered while the owner's own are here",
          not [m for m in ms if not m["local"] and m.get("offer")], [m["id"] for m in ms if not m["local"]])
    check("pictures: Flux files (same txt_in/img_in names and width) are never taken for Qwen-Image",
          str(flux) not in by and str(flux2) not in by, [m["path"] for m in loc])
    check("pictures: an editing model is listed but not usable", (by.get(str(edit)) or {}).get("ready") is False
          and "editing" in ((by.get(str(edit)) or {}).get("blocked") or ""), by.get(str(edit)))
    pa = a.get("parts") or {}
    check("pictures: text encoder taken from this Mac by its header (qwen3vl, 4096 wide), whatever its name",
          (pa.get("llm") or {}).get("path") == str(enc), pa.get("llm"))
    check("pictures: the older encoder (3584 wide) is not paired with 2.1", (pa.get("llm") or {}).get("path") != str(old_enc))
    check("pictures: the 2.1 VAE (64 latent channels) taken, the older one (16) not",
          (pa.get("vae") or {}).get("path") == str(vae21), pa.get("vae"))
    check("pictures: ready, nothing to download", a.get("ready") is True and a.get("missing") == [], a)
    check("pictures: the turbo variant keeps its makers' 8-step settings; the other gets the base settings",
          a.get("params", {}).get("steps") == 8 and b.get("params", {}).get("steps") != 8
          and "--flow-shift" in (b.get("extra_args") or []), (a.get("params"), b.get("params")))

    # an older Qwen-Image (reads 3584-wide features) pairs with the older encoder and VAE
    old = qwen_image(H / "models" / "qwen-image-2512-Q4_0.gguf", 4 * GB, txt_dim=3584)
    r = run("image", "models", "--json")
    o = next((m for m in json.loads(r.stdout)["models"] if m.get("path") == str(old)), {})
    check("pictures: an older version is paired by width with its own encoder and VAE",
          (o.get("parts", {}).get("llm") or {}).get("path") == str(old_enc)
          and (o.get("parts", {}).get("vae") or {}).get("path") == str(vae_old), o.get("parts"))
    old_enc.unlink()
    r = run("image", "models", "--json")
    o = next((m for m in json.loads(r.stdout)["models"] if m.get("path") == str(old)), {})
    check("pictures: a missing part is said plainly, and not offered for download when no compatible one is pinned",
          o.get("missing") == ["llm"] and "Qwen2.5-VL" in (o.get("missing_words") or {}).get("llm", "")
          and o.get("can_get") == [] and o.get("ready") is False, {k: o.get(k) for k in ("missing", "missing_words",
                                                                                           "can_get")})
    r = run("image", "models")
    check("pictures: readable list says what is missing", r.returncode == 0 and "missing (needs Qwen2.5-VL" in r.stdout,
          r.stdout[-800:])

    # the same name twice: where it is is added
    dup = qwen_image(H / "models" / "backup" / "qwen-image-2.1-turbo-Q4_K_M.gguf", 4 * GB)
    r = run("image", "models", "--json")
    ls = [m["label"] for m in json.loads(r.stdout)["models"] if m.get("local") and m.get("quant") == "Q4_K_M"
          and m.get("size_gb") == 4.0 and m.get("generation") == "2.1" and not m.get("blocked")]
    check("pictures: two copies that look the same are told apart by where they are",
          len(ls) == 2 and len(set(ls)) == 2 and any("backup" in x for x in ls), ls)
    dup.unlink()

    # turning one on and running with it uses the owner's file
    rr = subprocess.run([*ORG, "init", str(W / "org")], cwd=str(W), env=env(), capture_output=True, text=True)
    check("org: created", rr.returncode == 0, rr.stderr[-300:])
    r = run("model", "roster", "add", b.get("id", "?"), "image", cwd=W / "org")
    check("roster: the owner's own variant can be turned on by its id", r.returncode == 0, r.stdout + r.stderr)
    os.environ.update({k: v for k, v in env().items() if k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME",
                                                                 "ORGANISM_MACHINE_DIR", "SEEDLING_ENGINE_PLATFORM")})
    for k in ("HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME"):
        os.environ.pop(k, None)
    sys.path.insert(0, str(KIT / "core" / "model"))
    import image as I
    import model as M
    rv = I.resolve(b["id"])
    argv = I.sd_argv(rv, rv["parts"], "a turtle", I.settings(rv, {}), W / "x.png")
    check("make: the engine is given the owner's diffusion file and the parts found here",
          argv[argv.index("--diffusion-model") + 1] == str(v2) and argv[argv.index("--llm") + 1] == str(enc)
          and argv[argv.index("--vae") + 1] == str(vae21), argv)
    v2.unlink()
    r = run("image", "make", "--model", b["id"], "--prompt", "x", "--json", cwd=W / "org")
    check("make: a variant no longer on this Mac is said plainly", r.returncode != 0 and "no longer" in r.stdout,
          r.stdout[-300:] + r.stderr[-300:])

    # nothing of the family here: the pinned download is offered
    for f in (v1, noarch, old, edit):
        f.unlink()
    r = run("image", "models", "--json")
    ms = [m for m in json.loads(r.stdout)["models"] if m["local"] or m.get("offer")]
    check("pictures: with none found here, the pinned download is offered (shared parts found here still used)",
          [m["local"] for m in ms] == [False] and ms[0]["missing"] == ["diffusion"]
          and (ms[0]["parts"].get("llm") or {}).get("path") == str(enc), [(m["id"], m.get("missing")) for m in ms])

    # ---- the engine: architectures it knows; why it stopped
    tag, names = M.engine_archs()
    lock = (KIT / "lib" / "install" / "engines.lock").read_text()
    check("engine: the architecture list is for the pinned llama.cpp version (regenerate on a bump)",
          re.search(rf"^version llama\.cpp {re.escape(tag)}$", lock, re.M) is not None and "qwen3" in names, tag)
    lg = W / "model.log"
    lg.write_text("main: loading model\nllama_model_load: error loading model: error loading model architecture: "
                  "unknown model architecture: 'qwen4zz'\nllama_model_load_from_file_impl: failed to load model\n"
                  "srv load_model: exiting\nmain: exiting due to model loading error\n")
    w = M.load_failure(lg) or ""
    check("engine: a load failure names the architecture and that a newer engine is needed",
          "qwen4zz" in w and "newer engine" in w, w)
    lg.write_text("main: loading model\nggml_metal_init: found device\nllama_model_load: error loading model: "
                  "missing tensor 'blk.0.attn_q.weight'\nmain: exiting due to model loading error\n")
    check("engine: otherwise the error line, not merely the last line", "missing tensor" in (M.load_failure(lg) or ""),
          M.load_failure(lg))

    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
