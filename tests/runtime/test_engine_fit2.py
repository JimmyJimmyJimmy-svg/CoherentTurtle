#!/usr/bin/env python3
"""Engine fit 2 (owner blocked 2026-12-14; DESIGN_ENGINE_FIT_2.md C1, C2, C4, C5).

  - GGUF fit follows how llama.cpp loads (mmap + --fit, MoE active experts), not 'file x 1.2 > 75% of memory': the
    owner's Unsloth Qwen4-35B-A3B UD-IQ2_M split (24.8 GB) runs on a 32 GB Mac; a MoE a little bigger than the
    budget runs (experts read from disk); a dense model that size does not
  - the launch uses --fit on (no fixed -ngl 99) when the engine build has --fit
  - C4: draft / MTP heads, embedding models (bge) and projectors are never offered as chat models; an MLX copy whose
    model_type the pinned mlx-lm has no code for (qwen4_moe), and a TensorFold TFQ copy, are flagged with the runnable
    GGUF copy named; import refuses them; nemotron_h MLX runs
  - C2: ready = a real 1-token completion; a server that answers /v1/models but fails completions is not ready; a
    loading server (503) is waited for
  - C1: the engine's own error line is recorded (mlx 'Model type qwen4_moe not supported', llama.cpp unknown
    architecture, out of memory) with kind + fix; cleared when the engine next answers
  - C5: Unsloth Studio's running server is listed and used as it is (nothing started)

Hermetic: sparse files with real GGUF v3 headers, a stand-in llama-server (Python) in a sha256-pinned local tarball,
temp HOME / data / state; no network, no model.
  python3 tests/runtime/test_engine_fit2.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import hashlib
import json
import os
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
ORG = organism_cmd.organism(KIT)
W = Path(tempfile.mkdtemp(prefix="test-engine-fit2-")).resolve()
GB = 1 << 30
MB = 1 << 20
FAILS: list[str] = []
N = 0
PORT = 18581
TAG = "b13171"


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}" + (f"\n       {str(detail)[:900]}" if detail else ""))


# ------------------------------------------------------------------ GGUF writer (v3 header + tensor infos, sparse)
def _s(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def _kv(k: str, v) -> bytes:
    if isinstance(v, str):
        return _s(k) + struct.pack("<I", 8) + _s(v)
    if isinstance(v, list):
        return _s(k) + struct.pack("<I", 9) + struct.pack("<IQ", 8, len(v)) + b"".join(_s(x) for x in v)
    return _s(k) + struct.pack("<I", 4) + struct.pack("<I", v)


def gguf(p: Path, size: int, kv: dict, tensors: list | None = None) -> Path:
    tensors = tensors or [("blk.0.attn_q.weight", (64, 64), 1)]
    p.parent.mkdir(parents=True, exist_ok=True)
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(kv)) + b"".join(_kv(k, v) for k, v in kv.items())
    for name, dims, t in tensors:
        head += _s(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims) + \
            struct.pack("<IQ", t, 0)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def lm(p: Path, arch: str, size: int, extra: dict | None = None, tensors=None, pre: str = "qwen4") -> Path:
    kv = {"general.architecture": arch, "general.name": p.stem, f"{arch}.block_count": 40,
          f"{arch}.context_length": 262144, f"{arch}.embedding_length": 2048}
    kv.update(extra or {})
    kv.update({"tokenizer.ggml.model": "gpt2", "tokenizer.ggml.pre": pre, "tokenizer.ggml.tokens": ["a", "b"]})
    return gguf(p, size, kv, tensors)


def f16(name: str, nbytes: int):
    """an F16 tensor of about nbytes (dims 65536 x k)"""
    return (name, (65536, max(1, nbytes // 2 // 65536)), 1)


def safetensors_dir(d: Path, cfg: dict, size: int) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text(json.dumps(cfg))
    h = json.dumps({"w": {"dtype": "U32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    with open(d / "model.safetensors", "wb") as f:
        f.write(struct.pack("<Q", len(h)) + h)
        sparse_files.sparse(f)
        f.truncate(size)
    return d


# ------------------------------------------------------------------ stand-in llama-server with modes
FAKE = r'''#!/usr/bin/env python3
import json, sys, time, http.server
a = sys.argv[1:]
def opt(n, d=None):
    return a[a.index(n) + 1] if n in a else d
open(sys.argv[0] + ".argv", "w").write(json.dumps(a))
try:
    mode = open(sys.argv[0] + ".mode").read().strip()
except OSError:
    mode = "ok"
print("build: 13171 (fake)", flush=True)
if mode == "badarch":
    print("llama_model_load: error loading model: unknown model architecture: 'qwen9zz'", flush=True); sys.exit(1)
if mode == "oom":
    print("ggml_metal_buffer_init: error: failed to allocate buffer, size = 24000.00 MiB", flush=True); sys.exit(1)
if mode == "mlxdead":
    print("ModuleNotFoundError: No module named 'mlx_lm.models.qwen4_moe'", flush=True)
    print("ValueError: Model type qwen4_moe not supported.", flush=True)
    print("generation thread died: Model type qwen4_moe not supported", flush=True)
kf = opt("--api-key-file"); key = open(kf).read().strip() if kf else None
t0 = time.time()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def send(self, code, j):
        b = json.dumps(j).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def ok(self):
        if key and self.headers.get("Authorization") != "Bearer " + key:
            self.send(401, {"error": {"message": "Invalid API Key"}}); return False
        return True
    def do_GET(self):
        if self.ok(): self.send(200, {"object": "list", "data": [{"id": opt("-a", "m")}]})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        if not self.ok(): return
        open(sys.argv[0] + ".post", "a").write(json.dumps(body) + "\n")
        if mode == "mlxdead":
            return self.send(404, {"error": {"message": "generation thread died"}})
        if mode == "loading" and time.time() - t0 < 3:
            return self.send(503, {"error": {"message": "Loading model", "code": 503}})
        self.send(200, {"choices": [{"message": {"role": "assistant", "content": "OK"}, "finish_reason": "length"}]})
http.server.ThreadingHTTPServer(("127.0.0.1", int(opt("--port"))), H).serve_forever()
'''


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN")}
    e.update({"SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "HOME": str(W / "home"),
              "SEEDLING_ENGINES_LOCK": str(W / "engines.lock"), "SEEDLING_MODELS_CATALOG": str(W / "models.json"),
              "SEEDLING_ENGINE_PLATFORM": "linux-x64", "PYTHONDONTWRITEBYTECODE": "1",
              "SEEDLING_TEST_ENGINE_INTERPRETER": os.path.realpath(sys.executable)})
    e.update(kw)
    return e


def run(*a, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([*ORG, "model", *a], cwd=str(W / "org"), env=env(**kw), capture_output=True,
                          text=True, timeout=180)


def setup() -> None:
    (W / "home").mkdir()
    b = W / "build" / f"llama-{TAG}"
    b.mkdir(parents=True)
    (b / "llama-server").write_text(FAKE)
    (b / "llama-server").chmod(0o755)
    (b / "libllama-common.dylib").write_bytes(b"\x00junk\x00--fit\x00--fit-target\x00--fit-ctx\x00")
    tgz = W / "engine.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        t.add(b, arcname=f"llama-{TAG}")
    (W / "engines.lock").write_text(f"version llama.cpp {TAG}\nversion mlx-lm 0.32.2\n"
                                    f"llama.cpp linux-x64 {sha(tgz)} file://{tgz}\n")
    (W / "models.json").write_text(json.dumps({"models": [
        {"id": "tiny", "name": "Tiny", "format": "gguf", "licence": "x", "file": "Tiny.gguf", "size": 1,
         "sha256": "0" * 64, "url": "file:///nope", "min_total_mb": 0, "context": 4096, "for": "tests"}]}))
    r = subprocess.run([*ORG, "init", str(W / "org")], cwd=str(W), env=env(), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def main() -> int:
    setup()
    os.environ.update({k: v for k, v in env().items() if k.startswith(("SEEDLING_", "XDG_", "ORGANISM_MACHINE"))
                       or k == "HOME"})
    sys.path.insert(0, str(KIT / "core" / "model"))
    import model as M
    import found as F

    H = W / "home"
    hub = H / ".cache" / "huggingface" / "hub"
    snap = hub / "models--unsloth--Qwen4-35B-A3B-GGUF" / "snapshots" / "3260a77d"
    # the owner's split Qwen4 (MoE, 24.8 GB in two parts), its MTP draft head and its vision projector
    moe_kv = {"qwen4exp.expert_count": 256, "qwen4exp.expert_used_count": 8}
    q1 = lm(snap / "UD-IQ2_M" / "Qwen4-35B-A3B-UD-IQ2_M-00001-of-00002.gguf", "qwen4exp", int(12.4 * GB),
            dict(moe_kv, **{"split.count": 2}))
    lm(snap / "UD-IQ2_M" / "Qwen4-35B-A3B-UD-IQ2_M-00002-of-00002.gguf", "qwen4exp", int(12.4 * GB), moe_kv)
    lm(snap / "MTP" / "dflash-Qwen4-35B-A3B-Q8_0.gguf", "qwen4exp", int(0.4 * GB), {"qwen4exp.block_count": 1})
    gguf(snap / "mmproj-F16.gguf", 900 * MB, {"general.architecture": "clip"})
    bge = hub / "models--unsloth--bge-small-en-v1.5-GGUF" / "snapshots" / "r1" / "bge-small-en-v1.5-f16.gguf"
    gguf(bge, 67 * MB, {"general.architecture": "bert", "bert.block_count": 12, "bert.pooling_type": 2,
                        "tokenizer.ggml.model": "bert"})
    nemo = safetensors_dir(hub / "models--TensorFold--NVIDIA-Nemotron-3.5-Lightning-30B-A3B-MLX-4bit" / "snapshots"
                           / "r1", {"model_type": "nemotron_h", "architectures": ["NemotronHForCausalLM"]},
                           int(17.3 * GB))
    q_mlx = safetensors_dir(H / "models" / "Qwen4-35B-A3B-MLX-4bit",
                            {"model_type": "qwen4_moe", "architectures": ["Qwen4MoeForCausalLM"]}, 19 * GB)
    tfq = safetensors_dir(H / "models" / "Qwen4-35B-A3B-TFQ-4.60",
                          {"model_type": "qwen4_moe", "architectures": ["Qwen4MoeForCausalLM"],
                           "quantization_config": {"quant_method": "tfq", "bits": 4.6}}, int(7.2 * GB))
    # m5: embedding models on a causal-LM base (Qwen3-Embedding declares Qwen3ForCausalLM)
    emb_st = safetensors_dir(hub / "models--Qwen--Qwen3-Embedding-0.6B" / "snapshots" / "r1",
                             {"model_type": "qwen3", "architectures": ["Qwen3ForCausalLM"]}, 1 * GB)
    (emb_st / "modules.json").write_text("[]")
    emb_name = safetensors_dir(H / "models" / "Qwen3-Embedding-4B-4bit-DWQ",       # an MLX copy without the ST files
                               {"model_type": "qwen3", "architectures": ["Qwen3ForCausalLM"]}, int(2.3 * GB))
    gte = safetensors_dir(H / "models" / "gte-Qwen2-7B-instruct-mlx",
                          {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]}, 4 * GB)
    chat_st = safetensors_dir(H / "models" / "Qwen3-4B-Instruct-2507-MLX-4bit",
                              {"model_type": "qwen3", "architectures": ["Qwen3ForCausalLM"]}, int(2.3 * GB))
    # sizing cases outside the usual places (found --in)
    sz = W / "sizes"
    moe29 = lm(sz / "Big-MoE-80B-A3B-Q2.gguf", "qwen3moe", 29 * GB, {"qwen3moe.expert_count": 128,
               "qwen3moe.expert_used_count": 8}, [f16("blk.0.attn_q.weight", 2 * GB),
                                                   f16("blk.0.ffn_gate_exps.weight", 9 * GB),
                                                   f16("blk.0.ffn_up_exps.weight", 9 * GB),
                                                   f16("blk.0.ffn_down_exps.weight", 9 * GB)], pre="qwen2")
    dense29 = lm(sz / "Big-Dense-40B-Q5.gguf", "qwen3", 29 * GB, pre="qwen2")

    ecr = lambda q: M.engine_cannot_run(q, other_ok=True)          # noqa: E731
    rows = F.found(None, 32 * 1024, True, ecr, M.mlx_cannot_run)
    by = {Path(r["path"]).name: r for r in rows}
    q = by.get(q1.name, {})
    print("rows:", json.dumps({k: (v["kind"], v["runs_here"], v.get("fit"), v["why"][:70]) for k, v in by.items()},
                             indent=0)[:1600])
    # ---- C4 + fit on the owner's 32 GB Mac
    check("fit: owner's Qwen4 UD-IQ2_M split (24.8 GB) runs on 32 GB (was 'needs about 30 GB; too big')",
          q.get("runs_here") is True and q.get("kind") == "chat" and q.get("fit") in ("fits", "moe"), q)
    check("fit: the old rule would have refused it (regression guard: 1.2 x size > 75% of 32 GB)",
          int(q.get("size_bytes", 0) * 1.2 / MB) > 32 * 1024 * 0.75, q.get("size_bytes"))
    d = by.get("dflash-Qwen4-35B-A3B-Q8_0.gguf", {})
    check("C4: the MTP/dflash draft head is listed as kind 'draft', never runnable", d.get("kind") == "draft"
          and d.get("runs_here") is False and "draft" in d.get("why", ""), d)
    e = by.get(bge.name, {})
    check("C4: bge-small is kind 'embedding', never runnable", e.get("kind") == "embedding"
          and e.get("runs_here") is False, e)
    check("C4: the vision projector is not listed", "mmproj-F16.gguf" not in by, list(by))
    m = next((r for r in rows if r["path"] == str(q_mlx)), {})
    check("C4: MLX copy of type qwen4_moe flagged with mlx-lm's own words and the runnable GGUF copy named",
          m.get("runs_here") is False and "qwen4_moe" in m.get("why", "") and "not supported" in m.get("why", "")
          and m.get("alternative") == str(q1), m)
    t = next((r for r in rows if r["path"] == str(tfq)), {})
    check("TFQ: TensorFold-compressed copy says only TensorFold's engine runs it",
          t.get("runs_here") is False and "TensorFold" in t.get("why", "") and t.get("alternative") == str(q1), t)
    nm = next((r for r in rows if r["path"] == str(nemo)), {})
    check("MLX: nemotron_h (in the pinned mlx-lm) runs", nm.get("runs_here") is True and nm.get("kind") == "chat", nm)
    check("C4: every row has a kind", all(r.get("kind") for r in rows), rows)
    for d_, how in ((emb_st, "sentence-transformers files"), (emb_name, "its name"), (gte, "its name (gte, instruct)")):
        x = next((r for r in rows if r["path"] == str(d_)), {})
        check(f"m5: MLX embedding model told by {how}: kind 'embedding', never runnable",
              x.get("kind") == "embedding" and x.get("runs_here") is False and "embedding" in x.get("why", ""), x)
    x = next((r for r in rows if r["path"] == str(chat_st)), {})
    check("m5: an MLX chat model on the same base stays 'chat'", x.get("kind") == "chat" and x.get("runs_here") is True, x)

    rows2 = {Path(r["path"]).name: r for r in F.found([str(sz)], 32 * 1024, True, ecr, M.mlx_cannot_run)}
    mo, de = rows2.get(moe29.name, {}), rows2.get(dense29.name, {})
    check("fit: a 29 GB MoE (8 of 128 experts) runs on 32 GB, read from disk as needed (fit 'moe', note says so)",
          mo.get("runs_here") is True and mo.get("fit") == "moe" and "disk" in mo.get("note", ""), mo)
    check("fit: a 29 GB dense model is too big for 32 GB", de.get("runs_here") is False and de.get("fit") == "too_big"
          and "too big" in de.get("why", ""), de)
    rows3 = {Path(r["path"]).name: r for r in F.found([str(sz)], 64 * 1024, True, ecr, M.mlx_cannot_run)}
    check("fit: the dense 29 GB model fits a 64 GB machine", rows3.get(dense29.name, {}).get("runs_here") is True)
    ms = F.moe_split(moe29)
    check("fit: MoE active bytes = non-expert + experts x used/count",
          ms and abs(ms["active_bytes"] - (2 * GB + 27 * GB * 8 // 128)) < 64 * MB, ms)

    # ---- import refuses what cannot be a chat model here
    for p, word in ((snap / "MTP" / "dflash-Qwen4-35B-A3B-Q8_0.gguf", "draft"), (bge, "embedding"),
                    (q_mlx, "qwen4_moe"), (tfq, "TensorFold"), (emb_st, "embedding"), (emb_name, "embedding")):
        r = run("import", str(p))
        check(f"import: {p.name} refused ({word})", r.returncode != 0 and word in r.stderr, r.stdout + r.stderr)
    r = run("import", str(q1))
    check("import: the Qwen4 split imports", r.returncode == 0, r.stdout + r.stderr)

    # ---- an MTP head imported before this fix: shown as a draft, never used
    ix = json.loads((W / "data" / "models" / "index.json").read_text())
    ix["models"]["old-mtp"] = {"path": str(snap / "MTP" / "dflash-Qwen4-35B-A3B-Q8_0.gguf"), "format": "gguf",
                               "source": "imported", "name": "dflash"}
    (W / "data" / "models" / "index.json").write_text(json.dumps(ix))
    lst = {x["id"]: x for x in json.loads(run("list", "--json").stdout)}
    check("list: an imported draft head shows kind 'draft', runs_here false", lst.get("old-mtp", {}).get("kind") ==
          "draft" and lst["old-mtp"]["runs_here"] is False, lst.get("old-mtp"))
    r = run("use", "old-mtp")
    check("use: a draft head is refused", r.returncode != 0 and "draft" in r.stderr, r.stderr)

    # ---- launch: --fit on, no fixed -ngl; C2 + C1 with the stand-in engine
    small = lm(W / "own" / "Small-Q4.gguf", "qwen3", 300 * MB, pre="qwen2")
    r = run("import", str(small), "--name", "small")
    r = run("use", "small", "--port", str(PORT))
    check("use small: ok", r.returncode == 0, r.stdout + r.stderr)
    ed = W / "data" / "engines" / "llama.cpp" / TAG
    srv = ed / "llama-server"

    def mode(m: str) -> None:
        (ed / "llama-server.mode").write_text(m)
    org = W / "org"
    os.environ["ORGANISM_ROOT"] = str(org)
    mode("ok")
    r = run("start", "--timeout", "30")
    argv = json.loads((ed / "llama-server.argv").read_text()) if (ed / "llama-server.argv").exists() else []
    check("start: ready after a real completion", r.returncode == 0 and "real completion" in r.stdout,
          r.stdout + r.stderr)
    check("serve: --fit on and no fixed -ngl 99 (this build has --fit)", "--fit" in argv and
          argv[argv.index("--fit") + 1] == "on" and "-ngl" not in argv, argv)
    post = (ed / "llama-server.post").read_text().splitlines() if (ed / "llama-server.post").exists() else []
    check("C2: the readiness probe was a 1-token completion", post and json.loads(post[-1]).get("max_tokens") == 1,
          post)
    run("stop")
    check("M.engine_has_fit: no --fit in an old build -> False", not M.engine_has_fit(W / "build" / "x" / "llama-server"))

    mode("mlxdead")
    r = run("start", "--timeout", "20")
    p = M.engine_problem(org)
    check("C2: a server answering /v1/models but failing completions is NOT ready", r.returncode != 0, r.stdout)
    check("C1: the engine's own line recorded (Model type qwen4_moe not supported), unsupported_model, choose_model",
          p and "Model type qwen4_moe not supported" in p["line"] and p["kind"] == "unsupported_model"
          and p["fix"] == "choose_model" and p["engine"] == "llama.cpp" and p["model"] == "small", p)
    j = json.loads(run("problem", "--json").stdout or "null")
    check("CLI: organism model problem --json returns C1", j == p, j)
    st = json.loads(run("status", "--json").stdout)
    check("status --json carries engine_problem", st.get("engine_problem") == p, st.get("engine_problem"))
    run("stop")

    mode("badarch")
    r = run("start", "--timeout", "20")
    p = M.engine_problem(org)
    check("C1: llama.cpp load failure (unknown architecture) recorded with its own line",
          r.returncode != 0 and p and "unknown model architecture: 'qwen9zz'" in p["line"]
          and p["kind"] == "unsupported_model", p)
    mode("oom")
    r = run("start", "--timeout", "20")
    p = M.engine_problem(org)
    check("C1: out of memory -> kind out_of_memory, fix free_memory", p and p["kind"] == "out_of_memory"
          and p["fix"] == "free_memory" and "failed to allocate" in p["line"], p)

    mode("loading")
    r = run("start", "--timeout", "30")
    check("C2: a loading engine (503) is waited for, then ready; C1 cleared", r.returncode == 0
          and M.engine_problem(org) is None and not M.problem_path(org).exists(), r.stdout + r.stderr)
    r = run("ready", "--json")
    check("CLI: organism model ready --json", json.loads(r.stdout or "{}").get("ready") is True, r.stdout + r.stderr)
    run("stop")

    # ---- C1 helpers (python API for T and the app)
    M.set_engine_problem(org, model="x", engine="mlx-lm", line="generation thread died")
    p = M.engine_problem(org)
    check("C1 API: set -> kind load_failed, fix choose_model, at present", p["kind"] == "load_failed"
          and p["fix"] == "choose_model" and p["at"] and p["engine"] == "mlx-lm", p)
    M.clear_engine_problem(org)
    check("C1 API: clear removes it", M.engine_problem(org) is None)
    check("C1 file lives in the turtle's private state (not the organism)", org not in M.problem_path(org).parents)

    # ---- C5: Unsloth Studio's running server
    ub = H / ".unsloth" / "llama.cpp" / "build" / "bin" / "llama-server"
    ub.parent.mkdir(parents=True)
    ub.write_text(FAKE)
    ub.chmod(0o755)
    kf = H / ".unsloth" / "studio" / "auth" / "llama_api_key_abc"
    kf.parent.mkdir(parents=True)
    kf.write_text("xxxxxxxxxxxxxxxxxxxx\n")
    up = subprocess.Popen([sys.executable, str(ub), "-m", str(q1), "--port", str(PORT + 7), "--alias",
                           "unsloth/Qwen4-35B-A3B-GGUF", "-a", "unsloth/Qwen4-35B-A3B-GGUF", "--fit", "on",
                           "--api-key-file", str(kf), "-c", "65536"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        time.sleep(1.5)
        j = json.loads(run("unsloth", "--json").stdout or "[]")
        check("C5: organism model unsloth lists the running server", len(j) == 1 and j[0]["port"] == PORT + 7
              and j[0]["name"] == "unsloth/Qwen4-35B-A3B-GGUF", j)
        fr = json.loads(run("found", "--json").stdout or "[]")
        check("C5: found lists it first, engine 'unsloth', use_id 'unsloth'", fr and fr[0].get("engine") == "unsloth"
              and fr[0].get("use_id") == "unsloth" and fr[0]["runs_here"] is True, fr[:1])
        r = run("use", "unsloth")
        ch = json.loads((M.choice_path(org)).read_text())
        eps = json.loads((org / ".organism" / "open_endpoints.json").read_text())["endpoints"]["engine"]
        envt = (org / ".env").read_text()
        check("C5: use unsloth records engine 'unsloth' at its port; key in .env, not printed",
              r.returncode == 0 and ch.get("engine") == "unsloth" and eps["base_url"] ==
              f"http://127.0.0.1:{PORT + 7}/v1" and "=".join(("ORGANISM_UNSLOTH_KEY", "xxxxxxxxxxxxxxxxxxxx")) in envt
              and "xxxxxxxxxxxxxxxxxxxx" not in r.stdout + r.stderr, r.stdout + r.stderr)
        r = run("ready", "--json")
        check("C5: ready through Unsloth's server (real completion)", json.loads(r.stdout or "{}").get("ready") is True,
              r.stdout + r.stderr)
        check("C5: Turtle started no engine of its own", not M.engine_pids(org, ch) and M.foreign_holder(org) is None)
        r = run("stop")
        check("C5: organism model stop leaves Unsloth's server running", up.poll() is None, r.stdout)
    finally:
        os.killpg(up.pid, signal.SIGTERM)
        up.wait()
    r = run("ready", "--json", "--timeout", "5")
    p = M.engine_problem(org)
    check("C5: Unsloth's server gone -> not ready, C1 says so", json.loads(r.stdout or "{}").get("ready") is False
          and p and p["engine"] == "unsloth" and "Unsloth" in p["line"], p)

    # ---- pins this list follows
    real = {}
    for ln in (KIT / "lib" / "install" / "engines.lock").read_text().splitlines():
        ps = ln.split()
        if ps[:1] == ["version"]:
            real[ps[1]] = ps[2]
    check("MLX model list matches the pinned mlx-lm version", real.get("mlx-lm") == M.MLX_LM_LIST_VERSION, real)
    check("MLX list: qwen4_moe absent, nemotron_h present (mlx-lm 0.32.2 wheel)",
          "qwen4_moe" not in M.MLX_LM_MODELS and "nemotron_h" in M.MLX_LM_MODELS)

    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        subprocess.run(["pkill", "-f", str(W)], capture_output=True)
