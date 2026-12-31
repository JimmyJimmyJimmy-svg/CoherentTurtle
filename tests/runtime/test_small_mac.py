#!/usr/bin/env python3
"""test_small_mac.py: 8 GB Macs (owner 2026-12-17: the recommended model froze an 8 GB Mac and a user uninstalled).
  - fit: the KV cache is read from the GGUF header (Qwen3.5 hybrid: attention layers only); the model budget is at most
    55% of memory on 8 GB, 60% on 16 GB; small machines start at most 16k, and 8 GB at 8k once the measured engine overhead is added (0.1.6)
  - recommend: 8 GB -> Qwen3.5 4B at 8k; 16 GB -> 9B at 128k; 48 GB -> 35B-A3B at 256k (0.1.8-test.4 catalog contexts)
  - refit: a 0.1.5 choice that carried 32k on an 8 GB Mac starts at 8k (choice and endpoint), a context you set stays
  - memory guard: critical pressure for 10 s, or warn + 1 GB of swap growth, stops the engine and lowers the context
    one step; at the smallest context it records an engine problem that says to choose a smaller model
  - LookAtMyQuant: packed folders are recognised (manifest / split.json), never as plain MLX; fit by the build's own
    peak memory; Apple silicon only; never recommended (experimental until measured); started as `lamq serve` behind
    the keyed proxy; every catalog build has a pinned file list; the engine is pinned (commit + sha256)
Runs anywhere (memory and pressure are given to the code, nothing is started)."""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-small-mac-")).resolve()
os.environ["ORGANISM_DATA_HOME"] = str(W / "data")
os.environ.pop("ORGANISM_ROOT", None)
for d in ("core/model", "core/turtle", "lib", "lib/install"):
    sys.path.insert(0, str(KIT / d))
import found as F  # noqa: E402
import model as M  # noqa: E402
REAL_CATALOG = M.catalog
import turtle as TT  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"\n       {str(detail)[:600]}"))
    if not cond:
        FAILS.append(name)


def _s(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def gguf(p: Path, size: int, kv: dict) -> Path:
    def item(k, v):
        if isinstance(v, str):
            return _s(k) + struct.pack("<I", 8) + _s(v)
        return _s(k) + struct.pack("<I", 4) + struct.pack("<I", v)
    head = b"GGUF" + struct.pack("<IQQ", 3, 1, len(kv)) + b"".join(item(k, v) for k, v in kv.items())
    head += _s("blk.0.attn_q.weight") + struct.pack("<I", 2) + struct.pack("<QQ", 64, 64) + struct.pack("<IQ", 1, 0)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(head)
        f.truncate(size)
    return p


# the Qwen3.5 4B header as published (read 2026-12-17 from unsloth/Qwen3.5-4B-GGUF @ e87f176)
QWEN35_4B = {"general.architecture": "qwen35", "qwen35.block_count": 32, "qwen35.embedding_length": 2560,
             "qwen35.attention.head_count": 16, "qwen35.attention.head_count_kv": 4,
             "qwen35.attention.key_length": 256, "qwen35.attention.value_length": 256,
             "qwen35.full_attention_interval": 4, "tokenizer.ggml.model": "gpt2"}
g4 = gguf(W / "m" / "Qwen3.5-4B-Q4_K_M.gguf", 2740937888, QWEN35_4B)
dense = dict(QWEN35_4B)
dense.pop("qwen35.full_attention_interval")
gd = gguf(W / "m" / "dense.gguf", 2740937888, dense)

print("1. fit")
check("KV per 1k tokens from the header: 8 attention layers x 4 heads x 512 x q8_0 = 17 MB", abs(F.kv_mb_per_1k(g4) - 17.0) < 0.01,
      F.kv_mb_per_1k(g4))
check("a dense model of the same shape: all 32 layers (68 MB)", abs(F.kv_mb_per_1k(gd) - 68.0) < 0.01, F.kv_mb_per_1k(gd))
check("budget: 8 GB Mac <= 55% (and macOS reserve)", F.model_budget_mb(8192) <= 8192 * 0.55, F.model_budget_mb(8192))
check("budget: 16 GB Mac <= 60%", F.model_budget_mb(16384) <= 16384 * 0.60, F.model_budget_mb(16384))
check("budget: 64 GB unchanged (memory minus 15%)", F.model_budget_mb(65536) == int(65536 - 65536 * 0.15))
c8 = F.gguf_fit(g4, g4.stat().st_size, 8192)
check("4B on 8 GB: fits at 8k with the measured engine overhead (0.1.6; never 32k on a small Mac)", c8["ok"] and c8["context"] == 8192, c8)
check("4B on 8 GB: need within the budget", c8["need_mb"] <= c8["budget_mb"], c8)
c7 = F.gguf_fit(g4, g4.stat().st_size, 7168)
check("4B on the 7 GB CI runner: too big by the rule (the measurement says what really happens)", not c7["ok"], c7)

g9 = gguf(W / "m" / "Qwen3.5-9B-Q4_K_M.gguf", 5680522464, dict(QWEN35_4B, **{"qwen35.embedding_length": 4096}))
check("review 1: a model's own 64k is kept where it fits (16 GB, 64 GB)",
      M.fitted_context(str(g9), "gguf", 65536, 16384) == 65536 and M.fitted_context(str(g9), "gguf", 65536, 65536) == 65536,
      (M.fitted_context(str(g9), "gguf", 65536, 16384), M.fitted_context(str(g9), "gguf", 65536, 65536)))
check("review 1: gguf_fit passes the model's own context through", F.gguf_fit(g9, g9.stat().st_size, 65536, 65536)["context"] == 65536)

print("2. recommend")
for ram, mid, ctx in ((8192, "qwen3.5-4b", 8192), (16384, "qwen3.5-9b", 131072), (49152, "qwen3.5-35b-a3b", 262144)):
    r = M.recommend({"ram_mb": ram, "gpus": [{"unified": True}]})
    check(f"{ram // 1024} GB -> {mid} at {ctx // 1024}k", r["model"]["id"] == mid and r["context"] == ctx, r)

print("3. refit")
org = W / "org"
(org / ".organism").mkdir(parents=True)
real_mem = M.proc.memory
M.proc.memory = lambda: {"total_mb": 8192, "available_mb": 3000, "pressure": "normal"}
M.catalog = lambda: [{"id": "qwen3.5-4b", "context": 32768, "size": g4.stat().st_size, "min_total_mb": 0,
                      "kv_mb_per_1k": 17}]
ch = {"model": "qwen3.5-4b", "api_model": "qwen3.5-4b", "path": str(g4), "format": "gguf", "engine": "llama.cpp",
      "port": 18999, "context": 32768, "set_at": "2026-12-01T00:00:00Z"}       # a 0.1.5 choice: no context_by
M.choice_path(org).parent.mkdir(parents=True, exist_ok=True)
M.choice_path(org).write_text(json.dumps(ch))
said = []
new = M.refit(org, say=said.append)
ep = json.loads((org / ".organism" / "open_endpoints.json").read_text())["endpoints"]["engine"]
check("0.1.5 choice with 32k on an 8 GB Mac: starts at 8k", new["context"] == 8192 and M.choice(org)["context"] == 8192,
      new)
check("the endpoint the harness reads follows (context 8k, output 2k: a quarter of the context, as before)", ep["context"] == 8192 and ep["output"] == 2048, ep)
check("one plain line says so", said and "8k" in said[0], said)
said.clear()
check("refit again: nothing changes, nothing said", M.refit(org, say=said.append)["context"] == 8192 and not said)
M.choice_path(org).write_text(json.dumps(dict(ch, context_by="you")))
check("a context you set is kept", M.refit(org, say=said.append)["context"] == 32768)
M.proc.memory = lambda: {"total_mb": 65536, "available_mb": 30000, "pressure": "normal"}
M.choice_path(org).write_text(json.dumps(ch))
check("on a 64 GB Mac the model's own 32k stays", M.refit(org, say=said.append)["context"] == 32768)
M.choice_path(org).write_text(json.dumps(dict(ch, context=16384)))
check("review 2: a 0.1.5 choice of 16k (perhaps set by the person) is never raised", M.refit(org, say=said.append)["context"] == 16384)
M.proc.memory = lambda: {"total_mb": 8192, "available_mb": 3000, "pressure": "normal"}
M.choice_path(org).write_text(json.dumps(dict(ch, context=12288, context_by="memory guard", context_cap=12288, downshifted_at="2026-01-01T00:00:00Z")))
check("review 6: the guard's cap expires after a week (back to the fit)", M.refit(org, say=said.append)["context"] == 8192)

M.proc.memory = lambda: {"total_mb": 8192, "available_mb": 3000, "pressure": "normal"}
M.choice_path(org).write_text(json.dumps(ch))            # 0.1.5 choice at 32k, its engine still warm
stopped = []
real_h, real_s = M.holders, M._stop_pids
M.holders = lambda r, c: ([4242], [])
M._stop_pids = lambda pids, r, c, by="": stopped.extend(pids)
new = M.restart_if_refit(org, json.loads(M.choice_path(org).read_text()), say=said.append)
check("review 3: a warm 0.1.5 engine at 32k is stopped so it restarts at 8k", stopped == [4242] and new["context"] == 8192,
      (stopped, new))
stopped.clear()
M.restart_if_refit(org, M.choice(org), say=said.append)
check("... and left alone once it runs with the fitted context", stopped == [])
M.holders, M._stop_pids = real_h, real_s

print("4. memory guard")
TT.proc.memory = lambda: {"total_mb": 8192, "available_mb": 300, "pressure": "critical"}
TT.GUARD_CRIT_SEC = 0.2
g: dict = {}
check("critical: not at the first sample", TT.memory_guard(g) is None)
time.sleep(0.3)
check("critical for the guard's time: stop", "critical" in (TT.memory_guard(g) or ""), g)
os.environ["ORGANISM_TEST_SWAPUSAGE"] = "total = 2048.00M  used = 100.00M  free = 1948.00M  (encrypted)"
TT.proc.memory = lambda: {"total_mb": 8192, "available_mb": 300, "pressure": "warn"}
TT.GUARD_WARN_SEC = 0.2
g = {}
check("warn, swap steady: no stop", TT.memory_guard(g) is None)
time.sleep(0.3)
check("warn, swap steady for long: no stop (the engine itself may hold warn)", TT.memory_guard(g) is None, g)
os.environ["ORGANISM_TEST_SWAPUSAGE"] = "total = 3072.00M  used = 1.20G  free = 1.8G  (encrypted)"
check("warn + 1 GB more swap: stop", "swapped" in (TT.memory_guard(g) or ""), g)
TT.proc.memory = lambda: {"total_mb": 8192, "available_mb": 5000, "pressure": "normal"}
g = {}
check("normal pressure: never", TT.memory_guard(g) is None)
os.environ.pop("ORGANISM_TEST_SWAPUSAGE")

print("5. downshift (a 16 GB Mac: the fit there is above the steps tested)")
M.proc.memory = lambda: {"total_mb": 16384, "available_mb": 3000, "pressure": "normal"}
M.choice_path(org).write_text(json.dumps(dict(ch, context=16384, context_by="fit")))
check("one step down: 16k -> 12k", M.downshift(org, "test") == 12288 and M.choice(org)["context"] == 12288)
check("the next start keeps the guard's cap (refit does not raise it again)", M.refit(org, say=said.append)["context"] == 12288)
check("12k -> 8k", M.downshift(org, "test") == 8192)
check("at 8k: no lower step", M.downshift(org, "again") is None)
pr = M.engine_problem(org)
check("... the engine problem says to choose a smaller model", pr and pr["kind"] == "out_of_memory"
      and pr["fix"] == "choose_model" and "smaller model" in pr["line"], pr)

print("5b. the guard's lower context recovers (owner 2026-12-31: 200K Mac stuck at 48K)")
import datetime as _dt  # noqa: E402
ago = lambda s: (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")
base = dict(ch, context_by="fit")
base.pop("context", None)
fit = M.normal_context(base)
check("the fit on this 16 GB Mac is above 12k (the steps below test recovery)", fit > 12288, fit)
M.pressure_path(org).unlink(missing_ok=True)
legacy = dict(base, context=8192, context_cap=8192, context_by="fit", downshifted_at=ago(3600), downshift_why="x")
M.choice_path(org).write_text(json.dumps(legacy))
said.clear()
r = M.refit(org, say=said.append)
check("a 0.2.4 cap (context_cap + downshifted_at) after an hour of calm: one step up, 8k -> 12k",
      r["context"] == 12288 and r.get("guard_cap") == 12288 and "context_cap" not in r and r.get("raised_at"), r)
check("... said in plain words, once", len(said) == 1 and "memory is free again" in said[0], said)
check("right after a step up: no second step yet", M.refit(org, say=said.append)["context"] == 12288)
M.proc.memory = lambda: {"total_mb": 16384, "available_mb": 3000, "pressure": "warn"}
M.choice_path(org).write_text(json.dumps(dict(M.choice(org), raised_at=ago(3600))))
check("memory pressure now: no step up", M.refit(org, say=said.append)["context"] == 12288)
M.proc.memory = lambda: {"total_mb": 16384, "available_mb": 3000, "pressure": "normal"}
M.note_pressure(org, "critical")
check("pressure seen a moment ago: no step up", M.refit(org, say=said.append)["context"] == 12288)
M.pressure_path(org).unlink()
said.clear()
r = M.refit(org, say=said.append)
check("calm again: back up toward the fit", r["context"] > 12288 and r["context"] <= fit, r)
for _ in range(10):
    c = M.choice(org)
    if not c.get("guard_cap"):
        break
    M.choice_path(org).write_text(json.dumps(dict(c, raised_at=ago(3600))))
    r = M.refit(org, say=said.append)
check("... step by step to the machine's own fit, then the guard is gone",
      r["context"] == fit and not any(k in M.choice(org) for k in M._GUARD_KEYS), M.choice(org))
check("... and 'back to normal' said", any("back to normal" in x for x in said), said)
check("never above the machine's fit", M.refit(org, say=said.append)["context"] == fit)
M.choice_path(org).write_text(json.dumps(dict(base, context=24576, context_by="fit")))
M.downshift(org, "t")
M.choice_path(org).write_text(json.dumps(dict(M.choice(org), raised_at=ago(10))))
M.downshift(org, "t2")
check("lowered again soon after a step up: the calm wait doubles (no flapping)",
      M.choice(org)["guard_wait"] == 2 * M.RECOVER_SEC, M.choice(org))
M.proc.memory = lambda: {"total_mb": 16384, "available_mb": 300, "pressure": "critical"}
rr = M.reset_context(org)
check("Reset to normal while memory is tight: refused, says why", not rr["ok"] and "other apps" in rr["why"]
      and M.choice(org).get("guard_cap"), rr)
M.proc.memory = lambda: {"total_mb": 16384, "available_mb": 3000, "pressure": "normal"}
gs = M.guard_state(org)
check("Settings sees the lowered context and the normal one", gs and gs["context"] == 12288 and gs["normal"] == fit, gs)
rr = M.reset_context(org)
check("Reset to normal with memory calm: cleared, normal named", rr["ok"] and rr["changed"] and rr["normal"] == fit
      and not M.choice(org).get("guard_cap"), rr)
check("... the next start runs at the normal context", M.refit(org, say=said.append)["context"] == fit)
check("Reset when nothing is lowered: ok, unchanged", M.reset_context(org) == dict(M.reset_context(org), ok=True, changed=False))
M.proc.memory = real_mem

print("6. LookAtMyQuant")
import lamq as L  # noqa: E402
q = W / "hub" / "models--shinmegamiboson--Qwen4-35B-A3B-LookAtMyQuant-3.5-17.1GB" / "snapshots" / "abc"
q.mkdir(parents=True)
(q / "manifest.json").write_text(json.dumps({"format": "qwen4-packed-1-split", "peak_ram_est_bytes": 3499692080,
                                             "runtime_min_version": "0.6.2"}))
(q / "config.json").write_text(json.dumps({"architectures": ["Qwen4ForCausalLM"], "model_type": "qwen4_moe"}))
with open(q / "layer_00_packed.safetensors", "wb") as f:
    f.truncate(200 << 20)
ink = W / "ink"
ink.mkdir()
(ink / "split.json").write_text(json.dumps({"format": "inkling2-split-v2", "ram_budget_bytes": 3880000000}))
li = L.info(q)
check("manifest qwen4-packed-1-split: a lamq model that streams, 3.3 GB in memory",
      li and li["streams"] and li["resident_mb"] == 3337, li)
check("Inkling split.json: recognised", (L.info(ink) or {}).get("resident_mb") == 3700, L.info(ink))
check("a plain MLX folder is not lamq", L.info(W / "m") is None)
d = M.detect(q)
check("detect: format lamq (never offered to mlx-lm)", d.get("format") == "lamq" and "disk" in d.get("note", ""), d)
rows = F.found([str(W / "hub")], 8192, True)
r = next((x for x in rows if x["path"] == str(q)), {})
check("found in a Hugging Face cache: lamq, runs on an 8 GB Mac, with the plain disk note",
      r.get("format") == "lamq" and r.get("runs_here") is True and "disk" in r.get("note", ""), r)
rows = F.found([str(W / "hub")], 8192, False)
r = next((x for x in rows if x["path"] == str(q)), {})
check("... not on a Mac without Apple silicon", r.get("runs_here") is False and "Apple silicon" in r.get("why", ""), r)
check("fit: 11.8 GB build on 16 GB: too big (budget 60%)", not L.fit(11733, 16384, True)["ok"])
check("fit: 11.8 GB build on 24 GB: fits", L.fit(11733, 24576, True)["ok"])
cat = json.loads((KIT / "lib" / "install" / "models.json").read_text())["models"]
lam = [c for c in cat if c["format"] == "lamq"]
check("catalog: lamq builds are experimental (never recommended until measured)", lam and all(c.get("experimental") for c in lam))
lk = json.loads((KIT / "lib" / "install" / "lamq_models.lock.json").read_text())
check("catalog: every lamq build has a pinned file list at its revision with the same total size",
      all(lk[c["id"]]["revision"] == c["revision"] and sum(f[1] for f in lk[c["id"]]["files"]) == c["size"]
          for c in lam))
check("pinned files: every one has a sha256 or a git blob id, no paths out",
      all(f[2].startswith(("sha256:", "git:")) and ".." not in f[0] and not f[0].startswith("/")
          for v in lk.values() for f in v["files"]))
M.catalog = lambda: cat
for ram in (8192, 16384, 32768):
    rid = M.recommend({"ram_mb": ram, "gpus": [{"unified": True}]})["model"]["id"]
    check(f"recommend on {ram // 1024} GB stays a GGUF model ({rid})", not rid.startswith("lamq"))
vers, lrows = M.lock("engines.lock")
check("engine pinned: lookatmyquant commit + sha256", vers.get("lamq", "").endswith("1b114ad")
      and lrows.get(("lamq", "darwin-arm64"), ("", ""))[1].endswith("1b114adb6c3d6b04d7356fb02a86dea097866f2c.tar.gz"))
check("lamq.lock: hashed requirements only", all("--hash=sha256:" in ln for ln in
      (KIT / "lib" / "install" / "lamq.lock").read_text().splitlines() if ln and not ln.startswith("#")))
check("engine for a lamq model is lamq", M.engine_for("lamq") == "lamq")
(org / ".env").write_text("ORGANISM_ENGINE_KEY=k" + "x" * 40 + "\n")
av = M.serve_argv(org, {"engine": "lamq", "port": 18999, "path": str(q), "context": 16384, "model": "x"})
i = av.index("--")
check("serve: keyed proxy in front, `python -m runtime_mlx.cli serve <dir>` on loopback with the context",
      av[1].endswith("keyed_proxy.py") and av[i + 2:i + 5] == ["-m", "runtime_mlx.cli", "serve"]
      and av[av.index("--host") + 1] == "127.0.0.1" and av[av.index("--context") + 1] == "16384", av)
gch = {"engine": "llama.cpp", "port": 18999, "path": str(g4), "context": 16384, "model": "qwen3.5-4b"}
M.choice_bin = lambda ch: W / "llama-server"
M.engine_has_fit = lambda b: True
real_knows = M._binary_knows
M._binary_knows = lambda d, words: words == ["--cache-ram"]      # an engine build that has --cache-ram
M.proc.memory = lambda: {"total_mb": 8192, "available_mb": 3000, "pressure": "normal"}
a8 = M.serve_argv(org, gch)
M.proc.memory = lambda: {"total_mb": 65536, "available_mb": 30000, "pressure": "normal"}
a64 = M.serve_argv(org, gch)
M.proc.memory = lambda: {"total_mb": 12288, "available_mb": 8000, "pressure": "normal"}
a16 = M.serve_argv(org, gch)
a16_32 = M.serve_argv(org, {**gch, "context": 262144})        # the model at a context that leaves no room over
M._binary_knows = lambda d, words: False                     # an older build without --cache-ram
a64_old = M.serve_argv(org, gch)
M._binary_knows = real_knows
M.proc.memory = real_mem
j8, j64 = " ".join(a8), " ".join(a64)
check("llama.cpp on an 8 GB Mac: one slot, no prompt cache, smaller batches (-np 1 --cache-ram 0 -ub 256 -b 1024)",
      " -np 1 --cache-ram 0 -ub 256 -b 1024" in j8, a8)
check("0.1.8: bigger Macs also run one slot with a bounded prompt cache (llama-server's default keeps 8 GB)",
      " -np 1 --cache-ram 1024" in j64 and "-ub" not in a64, a64)
check("... 12 GB with room left after the model: 1024; at a context that leaves none: 0 (model first)",
      a16[a16.index("--cache-ram") + 1] == "1024" and a16_32[a16_32.index("--cache-ram") + 1] == "0", (a16, a16_32))
check("... an engine without --cache-ram is not given it (one slot still)", "--cache-ram" not in a64_old
      and "-np" in a64_old, a64_old)
w4 = g4.stat().st_size / (1 << 20)
check("prompt cache: never on small Macs, never with unknown memory",
      F.prompt_cache_mb(w4, F.kv_mb_per_1k(g4), 8192, 8192) == 0 and F.prompt_cache_mb(w4, None, 8192, 0) == 0)
check("prompt cache: the fit rules are unchanged by it (need_mb has no cache term)",
      F.need_mb(w4, 17, 16384) == int(w4 + 17 * 16 + F.SERVER_MB + F.ENGINE_OVERHEAD_MB))
ink3 = W / "ink3"
ink3.mkdir()
(ink3 / "split.json").write_text(json.dumps({"format": "inkling2-split-v3", "ram_budget_bytes": 3880000000}))
check("review 9: a split format the pinned runtime does not know is not offered", L.info(ink3) is None)
check("review 4: lamq on a small Mac serves one request at a time (--max-batch 1)",
      L.serve_args("d", 1, 16384, small=True)[-2:] == ["--max-batch", "1"] and "--max-batch" not in L.serve_args("d", 1, 16384))
M.choice_path(org).write_text(json.dumps({"engine": "unsloth", "port": 18999, "model": "unsloth"}))
check("review 6: the memory guard never acts for Unsloth's server", TT._own_engine_port(org) is None)
M.choice_path(org).write_text(json.dumps(dict(ch, engine="llama.cpp")))
check("... and does for the turtle's own engine", TT._own_engine_port(org) == 18999)
check("small Mac: a lamq model starts at most at 16k", M.fitted_context(str(q), "lamq", 32768, 8192) == 16384)

# ---- lamq install (small-mac run 50128745713): the pinned lookatmyquant archive has one link that climbs with '..'
# to a plain file inside it (runtime_mlx/inkling/_format_metadata.py -> ../../runtime_cuda/format_metadata.py)
import tarfile  # noqa: E402


def _tgz(name: str, links: list[tuple[str, str]], files=("top/a/real.py", "top/d/x.txt")) -> Path:
    tgz = W / f"{name}.tgz"
    pay = W / "pay.txt"
    pay.write_text("print('real')\n")
    with tarfile.open(tgz, "w:gz") as t:
        for f in files:
            t.add(pay, arcname=f)
        for nm, ln in links:
            ti = tarfile.TarInfo(nm)
            ti.type = tarfile.SYMTYPE
            ti.linkname = ln
            t.addfile(ti)
    return tgz


def _try(tgz: Path) -> tuple[str, Path]:
    out = W / ("x-" + tgz.stem)
    out.mkdir()
    try:
        M._untar(tgz, out)
        return "extracted", out
    except SystemExit as e:
        return str(e), out


res, out = _try(_tgz("inlink", [("top/b/c/mirror.py", "../../a/real.py")]))
mir = out / "b" / "c" / "mirror.py"
check("lamq install: a link that climbs to a file inside the archive is written as a copy of it",
      res == "extracted" and mir.is_file() and not mir.is_symlink() and mir.read_text() == "print('real')\n", res)
res, out = _try(_tgz("missing_target", [("top/b/mirror.py", "../a/real.py")], files=()))
check("... a link to a file that is not in the archive is refused, nothing copied",
      "REFUSED" in res and not (out / "b" / "mirror.py").exists(), res)
res, out = _try(_tgz("outlink", [("top/b/out.py", "../../escape.txt")]))
check("... a link that climbs out of the folder is still refused", "REFUSED" in res and "out of its folder" in res, res)
res, out = _try(_tgz("dirlink", [("top/b/dir", "../d")]))
check("... a climbing link to a folder is refused", "REFUSED" in res, res)
res, out = _try(_tgz("linklink", [("top/q", "a/real.py"), ("top/b/m.py", "../q")]))
check("... a climbing link to another link is refused", "REFUSED" in res, res)
res, out = _try(_tgz("abs", [("top/b/m.py", "/etc/passwd")]))
check("... an absolute link is refused", "REFUSED" in res and "out of its folder" in res, res)
res, out = _try(_tgz("plainlink", [("top/a/alias.py", "real.py")]))
check("... a plain in-folder link (llama.cpp dylibs) is kept as a link, as before",
      res == "extracted" and (out / "a" / "alias.py").is_symlink(), res)
res, out = _try(_tgz("dstlink", [("top/b/m.py", "../a/real.py"), ("top/b", "a")], files=("top/a/real.py",)))
check("... a copy is never written through a link at its destination", "REFUSED" in res, res)
_lq = os.environ.get("LAMQ_ARCHIVE")      # optional: the real pinned archive (sha256 from engines.lock)
if _lq:
    res, out = _try(Path(_lq))
    f = out / "runtime_mlx" / "inkling" / "_format_metadata.py"
    check("the pinned lookatmyquant archive unpacks; its one link becomes a copy",
          res == "extracted" and f.is_file() and not f.is_symlink() and (out / "runtime_mlx" / "cli.py").is_file()
          and not any(p.is_symlink() for p in out.rglob("*")), res)

print("7. 0.1.6: never recommend above the budget; LookAtMyQuant needs Metal")
M.catalog = REAL_CATALOG
r7 = M.recommend({"ram_mb": 7168, "gpus": [{"unified": True}]})
check("7 GB (nothing fits): the smallest model, marked as not fitting, said plainly",
      r7["model"]["id"] == "qwen3.5-4b" and r7["fits"] is False and "more memory" in r7["why"], r7)
for ram in (8192, 16384, 49152):
    r = M.recommend({"ram_mb": ram, "gpus": [{"unified": True}]})
    c = r["model"]
    need = F.need_mb(c["size"] / (1 << 20), c.get("kv_mb_per_1k"), r["context"])
    check(f"{ram // 1024} GB: the recommended model at its context is within the budget ({need} <= "
          f"{F.model_budget_mb(ram)} MB)", r["fits"] and need <= F.model_budget_mb(ram), r)
os.environ["SEEDLING_LAMQ_METAL"] = "0"
check("no Metal GPU: LookAtMyQuant does not run here, with the reason", not L.fit(3000, 16384, True)["ok"]
      and "Metal" in L.fit(3000, 16384, True)["why"])
os.environ["SEEDLING_LAMQ_METAL"] = "1"
check("... with Metal it fits as before", L.fit(3000, 16384, True)["ok"])
os.environ.pop("SEEDLING_LAMQ_METAL")

print(f"\n{N - len(FAILS)}/{N} passed")
sys.exit(1 if FAILS else 0)
