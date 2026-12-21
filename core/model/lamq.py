"""lamq.py: LookAtMyQuant models (owner 2026-12-17: run large models on 8 GB Macs). Stdlib only.

A LookAtMyQuant model is a folder in the runtime's own packed format (not GGUF, not plain MLX): manifest.json with a
'format' of a packed family (qwen4-packed-1[-split], turbo4-packed-1, inkling2-packed-*, inkling-stacked-*), or an
Inkling split's split.json. Split builds keep part of the model in memory and read the rest from the disk as they
work. It runs with the lamq engine (lookatmyquant, MIT, Apple silicon only), pinned in engines.lock and started by
`organism model serve` behind the toolkit's keyed proxy, like mlx-lm.

  info(folder) -> {format, family, streams, resident_mb, runtime_min} or None
  fit(resident_mb, ram_mb, apple) -> {ok, why, note}
  get(entry, dest, download) -> downloads every pinned file (lamq_models.lock.json), each checked
  serve_args(dir, port, context) -> argv after the engine's python"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
LOCK = KIT / "lib" / "install" / "lamq_models.lock.json"
FAMILIES = ("qwen4-packed", "turbo4-packed", "inkling2-packed", "inkling-stacked", "inkling2-split")
SPLITS = ("inkling2-split-v1", "inkling2-split-v2")      # the runtime's INKLING_SPLITS (runtime_cuda/inspection.py)
PROC_MB = 400          # the engine's Python + MLX beside what the build says it needs (starting value; measured by
                       # tests/mac/mem_small_mac.py)
STREAM_NOTE = "reads part of the model from the disk as it works, so it is slower than a model that fits in memory"


def _json(p: Path) -> dict:
    try:
        j = json.loads(p.read_text(errors="replace"))
    except (OSError, ValueError):
        return {}
    return j if isinstance(j, dict) else {}


def info(d: Path) -> dict | None:
    d = Path(d)
    if not d.is_dir():
        return None
    m = _json(d / "manifest.json") if (d / "manifest.json").is_file() else {}
    fmt = str(m.get("format") or "")
    if not fmt.startswith(FAMILIES) and (d / "split.json").is_file():
        m = _json(d / "split.json")
        fmt = str(m.get("format") or "")
        if fmt not in SPLITS:
            return None
    if not fmt.startswith(FAMILIES) or fmt.startswith("inkling2-split") and fmt not in SPLITS:
        return None
    streams = "split" in fmt or "stacked" in fmt
    res = m.get("peak_ram_est_bytes") or m.get("ram_budget_bytes")
    if not res and m.get("ram_weights_gb"):
        res = float(m["ram_weights_gb"]) * 1e9 + float(m.get("kv_and_runtime_gb") or 0.45) * 1e9
    if not res and m.get("packed_text_bytes"):
        res = int(m["packed_text_bytes"]) + 0.45e9
    if not res:          # turbo4: the weights it loads
        res = sum(f.stat().st_size for f in d.glob("*.safetensors") if f.is_file() and not f.name.startswith("mtp_"))
    return {"format": fmt, "family": next(f for f in FAMILIES if fmt.startswith(f)), "streams": streams,
            "resident_mb": int(float(res) / (1 << 20)), "runtime_min": m.get("runtime_min_version")}


_METAL: list = []


def metal() -> bool:
    """Whether this Mac reports a Metal GPU (GitHub's macOS runner is a VM without one: small-mac run 50147888694, CPU
    fallback, critical memory pressure). Asked once per process; SEEDLING_LAMQ_METAL=0/1 decides in tests. Off macOS
    (tests that pretend to be a Mac) it is not asked."""
    v = os.environ.get("SEEDLING_LAMQ_METAL")
    if v in ("0", "1"):
        return v == "1"
    if sys.platform != "darwin":
        return True
    if not _METAL:
        try:
            out = subprocess.run(["system_profiler", "SPDisplaysDataType"], capture_output=True, text=True,
                                 timeout=60).stdout
            _METAL.append("Metal" in out)
        except (OSError, subprocess.SubprocessError):
            _METAL.append(True)     # cannot tell: do not hide the builds; the memory guard stays the backstop
    return _METAL[0]


def fit(resident_mb: int, ram_mb: int, apple: bool, streams: bool = False) -> dict:
    import found as foundmod       # the same model budget as every other model (found.model_budget_mb)
    if not apple:
        return {"ok": False, "why": "LookAtMyQuant models run on Apple silicon Macs only", "note": ""}
    if not metal():
        return {"ok": False, "why": "LookAtMyQuant models need the Mac's GPU (Metal), and none was found", "note": ""}
    note = STREAM_NOTE if streams else ""
    if not ram_mb:
        return {"ok": True, "why": "", "note": note}
    budget = min(foundmod.model_budget_mb(ram_mb), foundmod.metal_limit_mb(ram_mb))   # 0.1.7: the start gate's line
    need = int(resident_mb) + PROC_MB
    if need <= budget:
        return {"ok": True, "why": "", "note": note}
    return {"ok": False, "note": "",
            "why": f"needs about {need / 1024:.1f} GB of memory and this Mac has about {budget / 1024:.1f} GB for models"}


def pinned(mid: str) -> dict | None:
    try:
        return json.loads(LOCK.read_text()).get(mid)
    except (OSError, ValueError):
        return None


def file_sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def git_blob_sha1(p: Path) -> str:
    h = hashlib.sha1(b"blob %d\0" % p.stat().st_size)
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def missing(mid: str, dest: Path) -> list[list]:
    pin = pinned(mid) or {}
    return [f for f in pin.get("files", []) if not ((dest / f[0]).is_file() and (dest / f[0]).stat().st_size == f[1])]


def get(c: dict, dest: Path, download, say=print) -> None:
    """Download every pinned file of catalog entry c into dest (resumable per file; each checked by sha256 or git blob
    id; refused before anything is written when the disk lacks room). dest/.complete marks a whole model."""
    pin = pinned(c["id"])
    if not pin or pin.get("revision") != c.get("revision"):
        raise SystemExit(f"model: {c['id']} has no pinned file list for revision {c.get('revision')} "
                         "(lib/install/lamq_pin.py)")
    todo = missing(c["id"], dest)
    need = sum(f[1] for f in todo)
    dest.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(dest).free
    if free < need + (2 << 30):
        raise SystemExit(f"not enough disk: {c['id']} needs {need / (1 << 30):.1f} GB more and "
                         f"{free / (1 << 30):.1f} GB are free (keep 2 GB spare)")
    say(f"model: downloading {c['name']} ({c['size'] / (1 << 30):.1f} GB in {len(pin['files'])} files, licence "
        f"{c['licence']}) to {dest}; an interrupted download resumes when you run this again")
    base = f"https://huggingface.co/{pin['repo']}/resolve/{pin['revision']}/"
    for name, size, h in todo:
        out = dest / name
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise SystemExit(f"REFUSED: {name} is not a plain path inside the model folder")
        out.parent.mkdir(parents=True, exist_ok=True)
        kind, val = h.split(":", 1)
        if kind == "sha256":
            download(base + name, out, val, size, quiet=size < (64 << 20))
        else:
            download(base + name, out, None, size, quiet=True)
            if git_blob_sha1(out) != val:
                out.unlink()
                raise SystemExit(f"REFUSED: {name} does not match its pinned git blob id (deleted; nothing used)")
    fresh = {f[0] for f in todo}
    for name, size, h in pin["files"]:      # small files again (a run cut between rename and check left one unchecked)
        kind, val = h.split(":", 1)
        if kind == "git" and git_blob_sha1(dest / name) != val:
            (dest / name).unlink()
            raise SystemExit(f"REFUSED: {name} does not match its pinned git blob id (deleted; run again)")
        # F11 (0.1.6 review): a file left from an earlier run was taken by its size alone; hash it before .complete
        if kind == "sha256" and name not in fresh and file_sha256(dest / name) != val:
            (dest / name).unlink()
            raise SystemExit(f"REFUSED: {name} does not match its pinned sha256 (deleted; run again to download it)")
    (dest / ".complete").write_text(f"{pin['repo']} {pin['revision']}\n")


def serve_args(d: str, port: int, context: int, small: bool = False) -> list[str]:
    """`lamq serve` as a module of the engine's Python: loopback only, the toolkit's proxy owns the keyed port. Small
    Macs: one request at a time (--max-batch 1; the default 32 keeps KV pools for parallel requests)."""
    return ["-m", "runtime_mlx.cli", "serve", str(d), "--host", "127.0.0.1", "--port", str(port),
            "--context", str(int(context)), "--model-id", "default_model"] + (["--max-batch", "1"] if small else [])


def env() -> dict:
    """No downloads while serving (the files are pinned and here), no telemetry."""
    return {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
