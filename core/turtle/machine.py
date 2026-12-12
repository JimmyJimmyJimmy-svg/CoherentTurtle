"""machine.py — memory first (owner goal 2026-12-11: "lowest possible RAM / VRAM usage for local machines to be able to
do incredible things by just letting the machine run").

  detect()            -> {ram_mb, ram_free_mb, cpus, gpus: [{name, vram_mb, vram_free_mb}]}
  pick(m, profiles)   -> the largest model profile that fits this machine with a safety margin (owner may override)
  rss_mb(pids)        -> resident memory of a set of processes
  vram_used_mb()      -> GPU memory in use (nvidia-smi), None without a GPU (and on Apple Silicon: the GPU shares the
                         machine's memory, so a model's use shows up in rss_mb of the server instead)
  self_rss_mb()       -> this process's resident memory (the loop's own footprint)

Profiles are starting values, to be replaced by what the soak measures (docs/TURTLE.md, memory table). The loop holds
no model and no heavy runtime: one model server on the machine, sized to it, kept warm unless memory is short.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import organism_proc as proc  # noqa: E402

# (id, needs RAM MB without GPU, needs VRAM MB with GPU, model file hint, context, KV cache type, notes)
# Sizes: Q4_K_M weights + KV cache at the given context with q8_0 KV + ~600 MB server overhead, rounded up.
PROFILES = [
    {"id": "tiny-cpu", "ram_mb": 4500, "vram_mb": None, "model": "Qwen3.5-4B Q4_K_M (~2.7 GB)", "context": 16384,
     "kv": "q8_0", "for": "8 GB RAM, no GPU: proves the loop, slow (a few tokens/s)"},
    {"id": "small-cpu", "ram_mb": 6500, "vram_mb": None, "model": "Qwen3.5-4B Q4_K_M (~2.7 GB)", "context": 32768,
     "kv": "q8_0", "for": "12-16 GB RAM, no GPU"},
    {"id": "mid-cpu", "ram_mb": 10500, "vram_mb": None, "model": "Qwen3.5-9B Q4_K_M (~6 GB)", "context": 32768,
     "kv": "q8_0", "for": "16 GB RAM, no GPU: better work, slower"},
    {"id": "gpu-8", "ram_mb": 3000, "vram_mb": 7500, "model": "Qwen3.5-9B Q4_K_M (~6 GB)", "context": 32768,
     "kv": "q8_0", "for": "8 GB VRAM"},
    {"id": "gpu-16", "ram_mb": 3000, "vram_mb": 15000, "model": "Qwen3.5-9B Q4_K_M (~6 GB)", "context": 65536,
     "kv": "q8_0", "for": "16 GB VRAM (e.g. one T4)"},
    {"id": "gpu-32", "ram_mb": 4000, "vram_mb": 30000, "model": "Qwen3.5-35B-A3B Q4_K_M (~22 GB)", "context": 65536,
     "kv": "q8_0", "for": "2 x 16 GB VRAM (e.g. Kaggle 2 x T4)"},
]
SAFETY = 0.85      # use at most 85% of what is free when picking


def apple_silicon() -> bool:
    """A Mac with Apple's own chip: one memory pool shared by the CPU and the GPU (Metal)."""
    return proc.backend().startswith("darwin") and (
        platform.machine() == "arm64" or os.environ.get("ORGANISM_TEST_APPLE_SILICON") == "1")


def gpus() -> list[dict]:
    if apple_silicon():
        m = proc.memory()
        if m.get("total_mb"):
            return [{"name": "Apple GPU (shares the machine's memory)", "unified": True,
                     "vram_mb": m["total_mb"], "vram_free_mb": m.get("available_mb") or 0}]
        return []
    if not shutil.which("nvidia-smi"):
        return []
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) == 3 and parts[1].isdigit():
            out.append({"name": parts[0], "vram_mb": int(parts[1]), "vram_free_mb": int(parts[2])})
    return out


def detect() -> dict:
    mi = proc.memory()
    return {"ram_mb": mi.get("total_mb"), "ram_free_mb": mi.get("available_mb"), "cpus": os.cpu_count(),
            "gpus": gpus()}


def pick(m: dict | None = None, profiles: list[dict] | None = None, reserved_mb: int = 0) -> dict:
    """The largest profile that fits: GPU profiles by total free VRAM, CPU profiles by available RAM (plus what the
    current model server already holds, reserved_mb, since it would be replaced)."""
    m = m or detect()
    profiles = profiles or PROFILES
    ram = (m.get("ram_free_mb") or 0) + reserved_mb
    fit = None
    if any(g.get("unified") for g in m.get("gpus") or []):
        # Apple Silicon: weights, KV cache and the server all come out of the same free memory
        for p in profiles:
            if p["ram_mb"] + (p["vram_mb"] or 0) <= ram * SAFETY:
                if fit is None or p["ram_mb"] + (p["vram_mb"] or 0) >= fit["ram_mb"] + (fit["vram_mb"] or 0):
                    fit = p
        if fit is None:
            fit = dict(profiles[0], warning="this machine has less free memory than the smallest profile needs")
        return fit
    vram = sum(g.get("vram_free_mb", 0) for g in m.get("gpus") or [])
    for p in profiles:
        if p["vram_mb"]:
            if vram and p["vram_mb"] <= vram * SAFETY and p["ram_mb"] <= ram * SAFETY:
                fit = p
        elif p["ram_mb"] <= ram * SAFETY and not vram:
            fit = p
    if fit is None:
        fit = profiles[0]
        fit = dict(fit, warning="this machine has less free memory than the smallest profile needs")
    return fit


def rss_mb(pids: list[int]) -> int:
    return sum(proc.rss_kb(p) or 0 for p in pids) // 1024


def self_rss_mb() -> int:
    return rss_mb([os.getpid()])


def vram_used_mb() -> int | None:
    g = [x for x in gpus() if not x.get("unified")]
    if not g:
        return None
    return sum(x["vram_mb"] - x["vram_free_mb"] for x in g)


def server_pids(port: int) -> list[int]:
    """Processes listening on a local TCP port (the model server): /proc on Linux, lsof on macOS."""
    return proc.port_pids(port)
