#!/usr/bin/env python3
"""organism model found: models other apps keep on this machine are listed, read-only, and import uses them in place
(sparse files stand in for multi-GB models)."""
import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-model-found-")).resolve()
H = W / "home"
fails = 0
passed = 0


def check(name, ok, detail=""):
    global fails, passed
    if ok:
        passed += 1
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name} {detail}")


def gguf(p: Path, mb: int = 60) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"GGUF")
        sparse_files.sparse(f)
        f.truncate(mb << 20)
    return p


def tree() -> dict:
    t = {}
    for dp, _, fns in os.walk(H):
        for fn in fns:
            p = Path(dp) / fn
            t[str(p)] = os.lstat(p).st_mtime_ns
    return t


def run(*a):
    return subprocess.run([*organism_cmd.organism(KIT), "model", *a], env=env, capture_output=True, text=True,
                          cwd=str(W))


# Hugging Face cache: snapshot links to blobs (a GGUF repo with a projector, an MLX safetensors repo)
hub = H / ".cache" / "huggingface" / "hub"
blob = gguf(hub / "models--unsloth--Qwen3-8B-GGUF" / "blobs" / "aaa111")
snap = hub / "models--unsloth--Qwen3-8B-GGUF" / "snapshots" / "rev2"
snap.mkdir(parents=True)
(snap / "Qwen3-8B-Q4_K_M.gguf").symlink_to(blob)
gguf(snap / "mmproj-F16.gguf")
mlx = hub / "models--mlx-community--Llama-3.2-3B-4bit" / "snapshots" / "r1"
mlx.mkdir(parents=True)
(mlx / "config.json").write_text(json.dumps({"architectures": ["LlamaForCausalLM"],
                                             "quantization": {"group_size": 64, "bits": 4}}))
with open(mlx / "model.safetensors", "wb") as f:
    sparse_files.sparse(f)
    f.truncate(70 << 20)
# Unsloth's usual bitsandbytes download (cannot run on a Mac), an embedding model (not a chat model), a diffusion repo
for repo, cfg in (("models--unsloth--Llama-3.1-8B-Instruct-bnb-4bit",
                   {"architectures": ["LlamaForCausalLM"], "quantization_config": {"quant_method": "bitsandbytes"}}),
                  ("models--BAAI--bge-m3", {"architectures": ["XLMRobertaModel"]})):
    d = hub / repo / "snapshots" / "r1"
    d.mkdir(parents=True)
    (d / "config.json").write_text(json.dumps(cfg))
    with open(d / "model.safetensors", "wb") as f:
        sparse_files.sparse(f)
        f.truncate(70 << 20)
dif = hub / "models--Qwen--Qwen-Image" / "snapshots" / "r1"
(dif / "transformer").mkdir(parents=True)
(dif / "model_index.json").write_text("{}")
(dif / "transformer" / "config.json").write_text(json.dumps({"architectures": ["QwenImageTransformer2DModel"]}))
with open(dif / "transformer" / "diffusion.safetensors", "wb") as f:
    sparse_files.sparse(f)
    f.truncate(70 << 20)
# a split GGUF in the Hugging Face cache: its parts are links to blobs; llama.cpp finds part 2 by the name of the
# path it is given, so it runs from the snapshot link (verified with llama.cpp b13171, 2026-12-14)
sb = hub / "models--x--Split-GGUF"
s1 = gguf(sb / "blobs" / "p1")
gguf(sb / "blobs" / "p2")
ss = sb / "snapshots" / "r1"
ss.mkdir(parents=True)
(ss / "Split-00001-of-00002.gguf").symlink_to(s1)
(ss / "Split-00002-of-00002.gguf").symlink_to(sb / "blobs" / "p2")
# LM Studio: a split model (listed once, sized as both parts) and a tiny test file (skipped)
lm = H / ".lmstudio" / "models" / "lmstudio-community" / "Big"
gguf(lm / "Big-Q4-00001-of-00002.gguf", 60)
gguf(lm / "Big-Q4-00002-of-00002.gguf", 60)
gguf(lm / "tiny.gguf", 1)
# Ollama: a manifest naming a GGUF blob
ol = H / ".ollama" / "models"
dig = "sha256:" + hashlib.sha256(b"x").hexdigest()
gguf(ol / "blobs" / dig.replace(":", "-"))
man = ol / "manifests" / "registry.ollama.ai" / "library" / "llama3.2" / "latest"
man.parent.mkdir(parents=True)
man.write_text(json.dumps({"layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": dig},
                                      {"mediaType": "application/vnd.ollama.image.license", "digest": "sha256:0"}]}))
# a folder only the person knows about
mine = gguf(W / "elsewhere" / "Mistral-7B.Q5.gguf")

env = {**os.environ, "HOME": str(H), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_CACHE_HOME": str(H / ".cache")}
for k in ("HF_HOME", "HF_HUB_CACHE", "OLLAMA_MODELS", "LLAMA_CACHE", "ORGANISM_ROOT", "WATERING_DOMAIN",
          "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN"):
    env.pop(k, None)
before = tree()
r = run("found", "--json")
check("found: runs", r.returncode == 0, r.stderr[-400:])
rows = json.loads(r.stdout or "[]")
by = {(e["source"], e["name"]): e for e in rows}
names = sorted(e["name"] for e in rows)
check("found: Hugging Face GGUF named by repo and file",
      ("Hugging Face", "unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M") in by, names)
check("found: projector files are not offered", not any("mmproj" in n.lower() for n in names), names)
check("found: MLX folder from the Hugging Face cache",
      any(e["format"] == "safetensors" and e["name"] == "mlx-community/Llama-3.2-3B-4bit" for e in rows), names)
big = [e for e in rows if e["name"].startswith("Big-Q4")]
check("found: a split model once, sized as all its parts", len(big) == 1 and big[0]["size_bytes"] == 120 << 20, str(big))
check("found: tiny files skipped", "tiny" not in names, names)
bnb = [e for e in rows if "bnb-4bit" in e["name"]]
check("found: a bitsandbytes model is listed as not runnable here, with why",
      len(bnb) == 1 and bnb[0]["runs_here"] is False and "NVIDIA" in bnb[0]["why"], str(bnb))
check("found: embedding and diffusion parts are not offered as chat models",
      not any("bge" in n or "Qwen-Image" in n or "transformer" in n for n in names), names)
sp = [e for e in rows if e["name"].endswith("Split-00001-of-00002")]
check("found: a split GGUF in the cache is offered once, by its snapshot link (not the blob)",
      len(sp) == 1 and sp[0]["path"] == str(ss / "Split-00001-of-00002.gguf"), sp)
check("found: Ollama model by its name", ("Ollama", "llama3.2:latest") in by, names)
check("found: every row says whether this machine can run it", all("runs_here" in e for e in rows))
check("found: nothing changed in other apps' folders", tree() == before)
r = run("found", "--json", "--in", str(W / "elsewhere"))
check("found --in: a folder you choose", any(e["path"] == str(mine) for e in json.loads(r.stdout or "[]")),
      r.stdout[-300:] + r.stderr[-300:])
r = run("found")
check("found: readable list grouped by place", r.returncode == 0 and "Hugging Face" in r.stdout and "Ollama" in r.stdout,
      r.stdout[-400:])
link = snap / "Qwen3-8B-Q4_K_M.gguf"
r = run("import", str(link))
check("import: a Hugging Face link is named after the file", "qwen3-8b-q4-k-m" in r.stdout, r.stdout + r.stderr)
check("import: in place (nothing copied)",
      not any(p.stat().st_size > (1 << 20) for p in (W / "data").rglob("*") if p.is_file()), r.stdout)
q = [e for e in json.loads(run("found", "--json").stdout or "[]") if e["name"].endswith("Qwen3-8B-Q4_K_M")]
check("found: an imported model says under which id", bool(q) and q[0].get("imported_as") == "qwen3-8b-q4-k-m", str(q))
print(f"test_model_found: {passed} passed, {fails} failed")
sys.exit(1 if fails else 0)
