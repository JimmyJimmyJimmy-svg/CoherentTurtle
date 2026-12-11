"""machine.py — memory first (owner goal 2026-12-11: "lowest possible RAM / VRAM usage for local machines to be able to
do incredible things by just letting the machine run").

  detect()            -> {ram_mb, ram_free_mb, cpus, gpus: [{name, vram_mb, vram_free_mb}]}
  pick(m, profiles)   -> the largest model profile that fits this machine with a safety margin (owner may override)
  rss_mb(pids)        -> resident memory of a set of processes
  vram_used_mb()      -> GPU memory in use (nvidia-smi), None without a GPU
  self_rss_mb()       -> this process's resident memory (the loop's own footprint)

Profiles are starting values, to be replaced by what the soak measures (docs/TURTLE.md, memory table). The loop holds
no model and no heavy runtime: one model server on the machine, sized to it, kept warm unless memory is short.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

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


def _meminfo() -> dict:
    out = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            out[k] = int(v.split()[0]) // 1024
    except OSError:
        pass
    return out


def gpus() -> list[dict]:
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
    mi = _meminfo()
    return {"ram_mb": mi.get("MemTotal"), "ram_free_mb": mi.get("MemAvailable"), "cpus": os.cpu_count(),
            "gpus": gpus()}


def pick(m: dict | None = None, profiles: list[dict] | None = None, reserved_mb: int = 0) -> dict:
    """The largest profile that fits: GPU profiles by total free VRAM, CPU profiles by available RAM (plus what the
    current model server already holds, reserved_mb, since it would be replaced)."""
    m = m or detect()
    profiles = profiles or PROFILES
    ram = (m.get("ram_free_mb") or 0) + reserved_mb
    vram = sum(g.get("vram_free_mb", 0) for g in m.get("gpus") or [])
    fit = None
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
    tot = 0
    for p in pids:
        try:
            for line in open(f"/proc/{p}/status"):
                if line.startswith("VmRSS:"):
                    tot += int(line.split()[1])
                    break
        except OSError:
            continue
    return tot // 1024


def self_rss_mb() -> int:
    return rss_mb([os.getpid()])


def vram_used_mb() -> int | None:
    g = gpus()
    if not g:
        return None
    return sum(x["vram_mb"] - x["vram_free_mb"] for x in g)


def server_pids(port: int) -> list[int]:
    """Processes listening on a local TCP port (the model server), from /proc/net/tcp and /proc/*/fd."""
    inodes = set()
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            for line in Path(f).read_text().splitlines()[1:]:
                parts = line.split()
                if parts[3] == "0A" and int(parts[1].split(":")[1], 16) == port:
                    inodes.add(parts[9])
        except (OSError, IndexError, ValueError):
            continue
    out = []
    if not inodes:
        return out
    for n in os.listdir("/proc"):
        if not n.isdigit():
            continue
        try:
            for fd in os.listdir(f"/proc/{n}/fd"):
                try:
                    link = os.readlink(f"/proc/{n}/fd/{fd}")
                except OSError:
                    continue
                if link.startswith("socket:[") and link[8:-1] in inodes:
                    out.append(int(n))
                    break
        except OSError:
            continue
    return out
