#!/usr/bin/env python3
"""0.1.8-test.4: the context Turtle starts a model with (owner 2026-12-23, 32 GB Apple-silicon Mac: "I can run Qwen4 35
on Unsloth with a context window of ~200K. On Turtle, the context window is ~14k and turtle can't even plan a task. It
just keeps looping").

  1. mixture-of-experts GGUF on Apple silicon: only what stays on the GPU counts against Metal's wired line; the
     experts of the first N layers stay on the CPU (--n-cpu-moe N) when the context needs the room (found.moe_plan)
  2. lookup tables llama.cpp reads from disk on demand (Qwen4's 11.52 GB n-gram table, 2nd shard) are not loaded memory
  3. hybrid models whose header does not say which layers attend: the KV cache counts the layers with K projections
  4. 32K floor above small Macs: a model that runs here only below 32K is not offered as the working model
  5. a session whose start alone fills the context ends at once (context_too_small) and the request waits on the
     model; context-full sessions that change no work end the chain after CTX_STALL_MAX (no loop)

Hermetic: sparse GGUF files with real header layouts (no disk used), simulated Macs, a temp organism; no engine, no AI
session; process-ending calls replaced by no-ops.  python3 tests/runtime/test_context_018.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-context-018-")).resolve()
FAILS: list[str] = []
N = 0
GB = 1 << 30
MB = 1 << 20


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


def gguf(p: Path, size: int, kv: dict, tensors: list) -> Path:
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(kv)) + b"".join(_kv(k, v) for k, v in kv.items())
    for name, dims, t in tensors:
        head += _s(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims) + \
            struct.pack("<IQ", t, 0)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def f16(name: str, nbytes: int) -> tuple:
    return (name, (65536, max(1, nbytes // 2 // 65536)), 1)


def moe_model(p: Path, arch: str, size: int, expert_bytes: int, interval: bool, layers: int = 40) -> Path:
    """A hybrid MoE text model like Qwen3.5/Qwen4-35B-A3B: attention (a K projection) every 4th layer, 2 KV heads x
    256, experts spread over the layers, the rest of the file in one dense tensor."""
    kv = {"general.architecture": arch, "general.name": p.stem, f"{arch}.block_count": layers,
          f"{arch}.context_length": 262144, f"{arch}.embedding_length": 2048, f"{arch}.attention.head_count": 16,
          f"{arch}.attention.head_count_kv": 2, f"{arch}.attention.key_length": 256,
          f"{arch}.attention.value_length": 256, f"{arch}.expert_count": 256, f"{arch}.expert_used_count": 8}
    if interval:
        kv[f"{arch}.full_attention_interval"] = 4
    kv.update({"tokenizer.ggml.model": "gpt2", "tokenizer.ggml.pre": "qwen35", "tokenizer.ggml.tokens": ["a", "b"]})
    per = expert_bytes // layers // 3
    t = []
    for i in range(layers):
        for w in ("gate", "up", "down"):
            t.append(f16(f"blk.{i}.ffn_{w}_exps.weight", per))
        if (i + 1) % 4 == 0:
            t.append(f16(f"blk.{i}.attn_k.weight", MB))
    t.append(f16("token_embd.weight", max(MB, size - expert_bytes - 64 * MB)))
    return gguf(p, size, kv, t)


def main() -> int:
    sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "model")]
    import found as F
    import model as M
    import finder as FD
    import context_budget as CB

    def old_fit_apple(w_mb: float, kv1k, ram: int, want: int):
        """test.3's rule on Apple silicon (the whole file under Metal's line)"""
        lim = min(F.model_budget_mb(ram), F.metal_limit_mb(ram))
        for c in [want] + [s for s in F.CTX_STEPS if s < want]:
            if c >= F.MIN_CTX and F.need_mb(w_mb, kv1k, c) <= lim:
                return c
        return None

    old_apple = F.APPLE_SILICON
    F.APPLE_SILICON = True
    try:
        print("1. mixture of experts on a 32 GB Apple-silicon Mac (Qwen3.5-35B-A3B Q4_K_M layout)")
        q35 = moe_model(W / "Qwen3.5-35B-A3B-Q4_K_M.gguf", "qwen35moe", 22016023168, 19 * GB, interval=True)
        size = q35.stat().st_size
        kv1k = F.kv_mb_per_1k(q35)
        check("hybrid KV from the header: 10 attention layers x 2 x (256+256), q8_0 (~10.6 MB per 1K)",
              10 < kv1k < 11, kv1k)
        check("test.3 rule: not offered on 32 GB at all (the whole file under Metal's line)",
              old_fit_apple(size / MB, kv1k, 32768, 262144) is None)
        g = F.gguf_fit(q35, size, 32768, 262144)
        check("test.4: it runs on 32 GB at 256K with part of the experts on the CPU (<= 35%)",
              g["ok"] and g["context"] == 262144 and g["n_cpu_moe"] > 0 and g["offload"] <= F.OFFLOAD_SOFT, g)
        pl = F.apple_plan(q35, size, 32768, 262144)
        check("the GPU part stays under Metal's line, everything under the model budget",
              pl["gpu_mb"] <= F.metal_limit_mb(32768) and pl["need_mb"] <= F.model_budget_mb(32768), pl)
        ch = {"model": "q35", "path": str(q35), "format": "gguf", "engine": "llama.cpp", "port": 18999,
              "context": 262144}
        check("launch: --n-cpu-moe is the plan's N at the chosen context",
              M._cpu_moe_for(ch, 32768, apple=True) == pl["n_cpu_moe"], (M._cpu_moe_for(ch, 32768, apple=True), pl))
        check("launch: 0 on a 64 GB Mac (all on the GPU) and 0 off Apple silicon",
              M._cpu_moe_for(ch, 65536, apple=True) == 0 and M._cpu_moe_for(ch, 32768, apple=False) == 0)
        out = M.metal_guard(W, dict(ch), apple=True, ram_mb=32768)
        check("start gate: the 35B starts at 256K on 32 GB (no longer refused)", out["context"] == 262144, out)
        pj = W / "mmproj-F16.gguf"
        with open(pj, "wb") as fh:
            sparse_files.sparse(fh)
            fh.truncate(857 << 20)
        oldp = M.projector_for
        M.projector_for = lambda c: pj
        try:
            withp = M.metal_guard(W, dict(ch), apple=True, ram_mb=32768)
            ncp = M._cpu_moe_for(withp, 32768, apple=True)
        finally:
            M.projector_for = oldp
        pmb = 857
        plp = F.moe_at(size / MB + pmb, kv1k, 32768, withp["context"], F.moe_split(q35)["expert_bytes"] / MB,
                       [b / MB for b in F.moe_split(q35)["layer_expert_bytes"]])
        check("a vision projector next to the model counts on Metal's line too (check B1)",
              plp and ncp == plp["n_cpu_moe"] and ncp >= pl["n_cpu_moe"]
              and plp["gpu_mb"] <= F.metal_limit_mb(32768) - F.METAL_MARGIN_MB, (withp, ncp, plp, pl))
        check("24 GB: the Q4_K_M does not fit (too big for the memory, not only for Metal)",
              not F.gguf_fit(q35, size, 24576, 262144)["ok"])
        check("16 GB: does not fit", not F.gguf_fit(q35, size, 16384, 262144)["ok"])

        print("2. Qwen4-35B-A3B (Unsloth: 2 shards, the 2nd is the 11.52 GB n-gram table)")
        d = W / "q4"
        d.mkdir()
        table = 11520258240
        rows = table // 2 // 512

        def qwen4(quant: str, s1: int, experts: int) -> Path:
            a = moe_model(d / f"Qwen4-35B-A3B-{quant}-00001-of-00002.gguf", "qwen4exp", s1, experts, interval=False)
            gguf(d / f"Qwen4-35B-A3B-{quant}-00002-of-00002.gguf", table, {"general.architecture": "qwen4exp"},
                 [("blk.2.ple_value.weight", (512, rows), 1)])
            return a

        a = qwen4("UD-IQ3_XXS", 17214963808, int(15.5 * GB))
        check("the table is read lazily (not loaded memory)", abs(F.lazy_bytes(a) - table) < 64 * MB, F.lazy_bytes(a))
        check("charged size = the first shard", abs(F.charged_bytes(a) - 17214963808) < 64 * MB, F.charged_bytes(a))
        kq = F.kv_mb_per_1k(a)
        check("no attention-interval key: KV from the 10 layers with K projections (+25% side caches)",
              12 < kq < 14.5, kq)
        tot = sum(x.stat().st_size for x in F.split_parts(a))
        check("test.3 rule (both shards, 40 MB/1K fallback): refused on 32 GB",
              old_fit_apple(tot / MB, None, 32768, 262144) is None)
        g = F.gguf_fit(a, tot, 32768, 262144)
        check("test.4: Qwen4 UD-IQ3_XXS runs on 32 GB at >= 192K", g["ok"] and g["context"] >= 196608, g)
        b = qwen4("UD-Q4_K_XL", 24719106144, int(22.5 * GB))
        gb = F.gguf_fit(b, sum(x.stat().st_size for x in F.split_parts(b)), 32768, 262144)
        check("Qwen4 UD-Q4_K_XL (24.7 GB + table) runs on 32 GB at >= 32K with experts on the CPU",
              gb["ok"] and gb["context"] >= F.WORK_CTX and gb.get("n_cpu_moe", 0) > 0, gb)

        check("a file from another app starts from its own context (header, at most 256K), not 32K",
              F.native_context(a) == 262144 and F.native_context(W / "missing.gguf") is None)

        print("3. 32K floor")
        dense = gguf(W / "Dense-30B-Q5.gguf", int(17.5 * GB), {
            "general.architecture": "llama", "llama.block_count": 52, "llama.attention.head_count": 32,
            "llama.attention.head_count_kv": 8, "llama.embedding_length": 6656, "llama.context_length": 131072,
            "tokenizer.ggml.model": "gpt2", "tokenizer.ggml.tokens": ["a"]}, [f16("token_embd.weight", 64 * MB)])
        fb = FD.fit_badge(F, dense.stat().st_size, None, 131072, 32768, dense)
        check("a model that runs only below 32K on 32 GB is not offered (won't fit, its context and the reason)",
              fb["state"] == "wont_fit" and fb["context"] and fb["context"] < F.WORK_CTX and "32K" in fb["why"], fb)
        small = gguf(W / "Small-4B.gguf", 2740937888, {
            "general.architecture": "qwen35", "qwen35.block_count": 32, "qwen35.attention.head_count": 16,
            "qwen35.attention.head_count_kv": 4, "qwen35.attention.key_length": 256,
            "qwen35.attention.value_length": 256, "qwen35.full_attention_interval": 4,
            "qwen35.embedding_length": 2560, "tokenizer.ggml.model": "gpt2", "tokenizer.ggml.tokens": ["a"]},
            [f16("token_embd.weight", 64 * MB)])
        fs = FD.fit_badge(F, small.stat().st_size, None, 65536, 8192, small)
        check("8 GB Mac: the 4B at 8K stays usable (small steps; the floor is for bigger Macs)",
              fs["state"] in ("fits", "tight") and fs["context"] == 8192, fs)
        r = M.recommend({"ram_mb": 32768, "gpus": [{"unified": True}]})
        check("recommend on 32 GB: the 35B-A3B at 256K (test.3: the 9B at 64K)",
              r["model"]["id"] == "qwen3.5-35b-a3b" and r["context"] == 262144, (r["model"]["id"], r["context"]))
        lam = FD.lamq_badge(M.lamq, {"resident_mb": 5054, "context": 16384, "streams": True}, 32768, True, F)
        check("a 16K LookAtMyQuant build is not the working model on 32 GB", lam["state"] == "wont_fit", lam)
    finally:
        F.APPLE_SILICON = old_apple

    print("4. a session that cannot start")
    b = {"budget": 12600}
    m = CB.session_marks(b, 11700)
    check("start uses >= 90% of the budget: hopeless (ended at once, not continued)", m["too_small"] and m["hopeless"], m)
    m = CB.session_marks(b, 9500)
    check("start uses 75%: too small, but it may still do a step (small Macs)", m["too_small"] and not m["hopeless"], m)

    print("5. the turtle: no loop")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))]:
        os.environ.pop(k, None)
    sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "core" / "water")]
    import turtle as T
    import sense
    # nothing in this test may end a process (box scope: other organisms' turns and bench engines run here)
    T.slotmod.sweep = lambda *a, **k: []
    T.stop_scope = lambda *a, **k: None
    T.watch.end = lambda *a, **k: None
    cred = T.member_facts(root, "root").get("credential")
    p = T.enqueue(root, "root", "owner_input", why="plan the CSV tool", by="owner")
    ref = sense.OWNER_REF + p.name

    def conts():
        return [(f, q) for f, q in sense.open_requests(root)
                if q.get("kind") == "again" and q.get("member") == "root" and q.get("continuation")]

    small = True

    def ctx_turn(i: int, refs: list[str], progress: bool):
        cur = {"turn_id": f"s{i}", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
               "refs": refs, "why": "root - plan", "started_at": T.oc.utc_now()}
        rec = {"turn_id": cur["turn_id"], "member": "root", "outcome": "context_budget", "seconds": 60.0, "rc": 0,
               "pipe": cur["pipe"], "credential": cred, "kinds": cur["kinds"], "why": cur["why"],
               "started_at": cur["started_at"], "ended_at": T.oc.utc_now(), "progress": {"progress": progress},
               "cut_off": True, "context_full": True,
               "context": {"peak": 12000, "budget": 12600, "first": 8000 if small else 3000},
               "reason": "the session used its context budget"}
        T.add_turn(root, rec)
        T.Loop(root).account(rec, cur)

    small = False
    for i in (101, 102, 103):
        ctx_turn(i, [ref] + [sense.ref(root, f) for f, _ in conts()], progress=False)
    check("sessions with room that change no file (reading, planning) are NOT a loop: still continued",
          len(conts()) == 1 and p.is_file(), [f.name for f, _ in conts()])
    small = True
    ctx_turn(1, [ref] + [sense.ref(root, f) for f, _ in conts()], progress=True)
    check("a context-full session that changed work is continued", len(conts()) == 1)
    ctx_turn(2, [ref] + [sense.ref(root, f) for f, _ in conts()], progress=False)
    check("one session without work: still continued", len(conts()) == 1)
    ctx_turn(3, [ref] + [sense.ref(root, f) for f, _ in conts()], progress=False)
    q = T.rj(p, {}) if p.is_file() else T.rj(p.parent / "done" / p.name, {})
    check(f"{T.CTX_STALL_MAX} context-full sessions in a row without work: the chain ends, no new continuation",
          not conts(), [f.name for f, _ in conts()])
    check("... and the request says why, in plain words (larger context, 32K)",
          q.get("outcome") == "cut_off" and "without changing any work" in (q.get("reason") or "")
          and "32K" in (q.get("reason") or ""), q)

    p3 = T.enqueue(root, "root", "owner_input", why="next job", by="owner")
    ctx_turn(4, [sense.OWNER_REF + p3.name], progress=False)
    check("after a stall the count starts again: the next request gets its own two tries (check M1)",
          p3.is_file() and len(conts()) == 1, (p3.is_file(), [f.name for f, _ in conts()]))
    for f, _ in conts():
        f.unlink()
    p3.unlink()

    p2 = T.enqueue(root, "root", "owner_input", why="build the CSV tool", by="owner")
    ref2 = sense.OWNER_REF + p2.name
    cur = {"turn_id": "tz1", "member": "root", "pipe": "open:engine", "credential": cred, "kinds": ["owner"],
           "refs": [ref2], "why": "root - build", "started_at": T.oc.utc_now()}
    (root / "logs").mkdir(exist_ok=True)
    with open(root / "logs" / "usage.jsonl", "a") as fh:
        fh.write(json.dumps({"turn": "tz1", "member": "root", "outcome": {"kind": "context_too_small"},
                             "context": {"first": 11800, "budget": 12600, "too_small": True}}) + "\n")
    why = T.ended_why(root, cur, "context_too_small", 0, None, T.time.time())
    check("too small: the turn waits on the model with the plain reason (start used 11,800 of 12,600)",
          why.get("engine_problem") and why.get("waiting_on") == "model" and "11,800" in (why.get("reason") or "")
          and "32K" in why.get("reason", ""), why)
    rec = {"turn_id": "tz1", "member": "root", "outcome": "context_too_small", "seconds": 5.0, "rc": 0,
           "pipe": cur["pipe"], "credential": cred, "kinds": cur["kinds"], "why": cur["why"],
           "started_at": cur["started_at"], "ended_at": T.oc.utc_now(), "progress": {"progress": False}, **why}
    T.add_turn(root, rec)
    T.Loop(root).account(rec, cur)
    q2 = T.rj(p2, {})
    check("... the request stays open, waiting on the model; no continuation is queued",
          q2.get("waiting_on") == "model" and not conts(), (q2, [f.name for f, _ in conts()]))

    print(f"\n{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
