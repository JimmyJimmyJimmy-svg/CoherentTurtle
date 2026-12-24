#!/usr/bin/env python3
"""hub.py — models from trusted Hugging Face accounts, one recommended quant per model for THIS Mac (0.1.8-test.4).

Owner 2026-12-23: "Make it dead simple (like Unsloth or TensorFold), which basically just fetch from trusted accounts /
quants on huggingface." The models and the trusted accounts are listed in lib/install/hub_models.json (with why each
account is trusted). For each model Turtle reads the account's file list (Hugging Face API, kept 24 h in
<data>/hub/), groups the GGUF files by quant (split files together) and recommends ONE: the best quality that runs on
this Mac at WORK_CTX (32K) or more, by the same memory rule as everything else (found.fit_context). The context it will
get is shown before anything is downloaded.

  organism model hub [--refresh] [--json]     the list (--refresh reads Hugging Face again; else the kept list)
  organism model use <hub id>                 downloads the quant (every file checked against the sha256 Hugging Face
                                              publishes for it, and its size), adds it, and uses it

Hub ids: <model id>--<account>--<quant, lower case>, e.g. qwen4-35b-a3b--unsloth--ud-iq3_xxs. Files go to
<data>/models/hub/<account>--<repo>--<quant>/ (deleted together). Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
FILE = KIT / "lib" / "install" / "hub_models.json"
API = "https://huggingface.co/api/models/{repo}/tree/main?recursive=1"
DL = "https://huggingface.co/{repo}/resolve/main/{path}"
TTL = 24 * 3600
SEP = "--"
SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
QUANT = re.compile(r"(?:^|[-_.])((?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32|MXFP4(?:_MOE)?|NVFP4))(?=[-_.]|$)", re.I)
SKIP = re.compile(r"(mmproj|mtp|dflash|imatrix|draft|eagle|nextn)", re.I)    # projectors, draft heads (any part of the path)
MIN_FILE = 1 << 30                 # a chat model quant is at least 1 GB (heads and adapters are smaller)
REC_MAX_BITS = 4                   # recommended: at most a 4-bit class quant (Unsloth Studio's default UD-Q4_K_XL; larger
                                   # ones cost memory and speed for little gain); larger sizes are listed, never pushed
NOT_OFFERED = re.compile(r"^(UD-)?IQ1_|^(BF16|F16|F32|NVFP4)$", re.I)   # 1-bit: too lossy for work; 16/32-bit: never
                                   # worth it; NVFP4: NVIDIA's 4-bit float, made for their GPUs (listed elsewhere, not here)


def families() -> dict:
    try:
        return json.loads(Path(os.environ.get("SEEDLING_HUB_MODELS") or FILE).read_text())
    except (OSError, ValueError):
        return {"accounts": [], "families": []}


def cache_dir(mm) -> Path:
    d = mm.data_home() / "hub"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_file(mm, repo: str) -> Path:
    return cache_dir(mm) / (repo.replace("/", SEP) + ".json")


def fetch(mm, repo: str, refresh: bool = False, timeout: float = 20) -> dict:
    """{files: [{path, size, sha256}], fetched_at, error?} for a repo: the kept list when younger than TTL (or when
    Hugging Face cannot be reached), else read again."""
    f = _cache_file(mm, repo)
    try:
        old = json.loads(f.read_text())
    except (OSError, ValueError):
        old = None
    if old and not refresh and time.time() - float(old.get("fetched_at") or 0) < TTL:
        return old
    req = urllib.request.Request(API.format(repo=repo), headers={"User-Agent": mm.UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            items = json.loads(r.read().decode())
    except (urllib.error.URLError, OSError, ValueError) as e:
        out = dict(old or {"files": []}, error=f"Hugging Face could not be reached ({type(e).__name__})")
        return out
    files = [{"path": x["path"], "size": int((x.get("lfs") or {}).get("size") or x.get("size") or 0),
              "sha256": (x.get("lfs") or {}).get("oid")}
             for x in items if isinstance(x, dict) and x.get("type") == "file" and str(x.get("path", "")).endswith(".gguf")]
    out = {"repo": repo, "files": files, "fetched_at": time.time()}
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(out))
    os.replace(tmp, f)
    return out


def quants(listing: dict) -> dict:
    """quant -> {files: [{path, size, sha256}] (split parts in order), size} for the chat-model GGUFs of a repo."""
    out: dict = {}
    for x in listing.get("files") or []:
        p = x["path"]
        if SKIP.search(p) or not x.get("sha256") or (x["size"] < MIN_FILE and not SPLIT.search(p)):
            continue                       # projectors, MTP/draft heads, unpinnable files
        name = p.rsplit("/", 1)[-1]
        m = QUANT.search(SPLIT.sub(".gguf", name))
        if not m:
            continue
        q = m.group(1).upper()
        e = out.setdefault(q, {"files": [], "size": 0})
        e["files"].append(x)
        e["size"] += x["size"]
    for q, e in list(out.items()):
        e["files"].sort(key=lambda x: x["path"])
        parts = [SPLIT.search(x["path"]) for x in e["files"]]
        if any(parts) and (not all(parts) or len(e["files"]) != int(parts[0][2])):
            out.pop(q)                     # an incomplete split set is never offered
    return out


def fit_for(mm, fam: dict, size: int, ram_mb: int) -> dict:
    """The finder's fit badge for a quant of this family, before download (found.fit_context with the family's KV,
    expert share and lazily read tables)."""
    fit = mm.fitmod
    w = max(0, size - int(fam.get("lazy_bytes") or 0))
    import finder
    return finder.fit_badge(fit, w, fam.get("kv_mb_per_1k"), fam.get("context"), ram_mb, None,
                            w * float(fam.get("expert_share") or 0) / (1 << 20))


def hub_id(fam: dict, repo: str, q: str) -> str:
    return SEP.join([fam["id"], repo.split("/")[0], q.lower()])


def parse_id(mid: str) -> tuple[dict, str, str] | None:
    """(family, repo, QUANT) for a hub id, or None."""
    p = (mid or "").split(SEP)
    if len(p) != 3:
        return None
    fam = next((f for f in families().get("families", []) if f["id"] == p[0]), None)
    if not fam:
        return None
    repo = next((r for r in fam.get("repos", []) if r.split("/")[0] == p[1]), None)
    return (fam, repo, p[2].upper()) if repo else None


def bits(q: str) -> int:
    m = re.search(r"(?:Q|FP)(\d+)", q.upper())
    return int(m[1]) if m else 16


def pick(rows: list[dict]) -> dict | None:
    """The recommended quant: the largest (best quality) of at most REC_MAX_BITS that runs here at WORK_CTX or more
    ('fits'), else the largest that runs at all ('tight', small Macs); 1-bit and 16/32-bit quants never."""
    ok = [r for r in rows if not NOT_OFFERED.search(r["quant"]) and bits(r["quant"]) <= REC_MAX_BITS]
    for state in ("fits", "tight"):
        c = [r for r in ok if r["fit"]["state"] == state]
        if c:
            return max(c, key=lambda r: r["size"])
    return None


def rows(mm, ram_mb: int, refresh: bool = False, offline: bool = True) -> tuple[list[dict], list[str]]:
    """One row per model (finder Row shape, source 'hub'): its recommended quant from the first trusted repo that has
    one, plus other sizes; notes for repos that could not be read. offline: kept lists only (no network)."""
    import finder
    out, notes = [], []
    for fam in families().get("families", []):
        cand = []
        for repo in fam.get("repos", []):
            f = _cache_file(mm, repo)
            if offline and not refresh:
                try:
                    listing = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
            else:
                listing = fetch(mm, repo, refresh)
                if listing.get("error"):
                    notes.append(f"{repo}: {listing['error']}")
            qs = [{"repo": repo, "quant": q, "size": e["size"], "files": e["files"],
                   "fit": fit_for(mm, fam, e["size"], ram_mb)} for q, e in quants(listing).items()]
            best = pick(qs)
            if best:
                cand = [best] + sorted((r for r in qs if r is not best and not NOT_OFFERED.search(r["quant"])),
                                       key=lambda r: -r["size"])
                break
            cand = cand or sorted((r for r in qs if not NOT_OFFERED.search(r["quant"])), key=lambda r: r["size"])[:1]
        if not cand:
            continue
        b = cand[0]
        name = f"{fam['name']} ({b['quant']})"
        out.append({"id": hub_id(fam, b["repo"], b["quant"]), "name": name, "family": fam["id"],
                    "badge": finder.badge(fam["name"], b["files"][0]["path"], b["repo"]), "format": "gguf",
                    "quant": b["quant"], "size_gb": round(b["size"] / (1 << 30), 1), "context_max": fam.get("context"),
                    "fit": b["fit"], "here": False, "in_use": False, "source": "hub", "experimental": False,
                    "tested": False, "licence": fam.get("licence"), "for": fam.get("for"),
                    "tags": finder.tags(fam["name"], b["size"]), "account": b["repo"].split("/")[0],
                    "repo": b["repo"], "catalog_id": fam.get("catalog_id"),
                    "other_sizes": [{"id": hub_id(fam, r["repo"], r["quant"]), "quant": r["quant"],
                                     "size_gb": round(r["size"] / (1 << 30), 1), "fit": r["fit"]}
                                    for r in cand[1:]]})
    return out, notes


def model_dir(mm, repo: str, q: str) -> Path:
    return mm.models_dir() / "hub" / SEP.join([repo.replace("/", SEP), q.lower()])


def get(mm, mid: str, say=print) -> str:
    """Download a hub quant (all parts, sha256 + size checked), add it to the index, return its id."""
    r = parse_id(mid)
    if not r:
        raise SystemExit(f"model: '{mid}' is not a model Turtle offers from Hugging Face (organism model hub)")
    fam, repo, q = r
    e = quants(fetch(mm, repo)).get(q)
    if not e:
        raise SystemExit(f"model: {repo} has no complete {q} files (organism model hub --refresh)")
    d = model_dir(mm, repo, q)
    d.mkdir(parents=True, exist_ok=True)
    need = sum(x["size"] for x in e["files"] if not (d / x["path"].rsplit("/", 1)[-1]).is_file())
    import shutil
    free = shutil.disk_usage(d).free
    if free < need + (2 << 30):
        raise SystemExit(f"not enough disk: {fam['name']} {q} needs {need >> 30} GB more and {free >> 30} GB are free")
    say(f"model: downloading {fam['name']} {q} from {repo} ({e['size'] / (1 << 30):.1f} GB, licence "
        f"{fam.get('licence') or 'see the model page'}) to {d}; an interrupted download resumes when you run this "
        "again", flush=True)
    for x in e["files"]:
        dest = d / x["path"].rsplit("/", 1)[-1]
        if dest.is_file() and dest.stat().st_size == x["size"]:
            continue
        mm.download(DL.format(repo=repo, path=x["path"]), dest, x["sha256"], x["size"])
    first = d / e["files"][0]["path"].rsplit("/", 1)[-1]
    ix = mm.index()
    ix["models"][mid] = {"path": str(first), "format": "gguf", "source": "hub", "repo": repo, "quant": q,
                         "name": f"{fam['name']} ({q})", "licence": fam.get("licence"),
                         "context": fam.get("context"), "added": mm.oc.utc_now(), "dir": str(d)}
    mm.save_index(ix)
    say(f"model: {mid} ready (every file matches the sha256 Hugging Face publishes)")
    return mid


def cli(mm, a: list[str], as_json: bool) -> int:
    ram = int(mm.recommend().get("total_mb") or 0)
    rs, notes = rows(mm, ram, refresh="--refresh" in a, offline="--refresh" not in a)
    if as_json:
        print(json.dumps({"rows": rs, "notes": notes,
                          "accounts": families().get("accounts", [])}, indent=1))
        return 0
    for r in rs:
        f = r["fit"]
        print(f"  {r['name']:<44} {r['size_gb']:>5} GB  {r['account']:<18} "
              f"{f['state']}{' at ' + str(f['context'] // 1024) + 'K' if f.get('context') else ''}  ({r['id']})")
    for n in notes:
        print("  note: " + n)
    if not rs:
        print("  no list kept yet: organism model hub --refresh")
    return 0
