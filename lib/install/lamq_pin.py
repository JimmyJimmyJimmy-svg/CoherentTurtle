#!/usr/bin/env python3
"""lamq_pin.py: write lib/install/lamq_models.lock.json, the pinned file list of each LookAtMyQuant model in
models.json (format "lamq"): every file of the Hugging Face repo at the pinned revision, with its size and either its
sha256 (large files) or its git blob id (small files). organism model get checks every file against this list.

  python3 lib/install/lamq_pin.py            regenerate from the Hugging Face API (needs the network)
  python3 lib/install/lamq_pin.py --check    every lamq model in models.json has an entry at its revision
Stdlib only."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = HERE / "lamq_models.lock.json"
SKIP = {".gitattributes"}


def lamq_models() -> list[dict]:
    return [m for m in json.loads((HERE / "models.json").read_text())["models"] if m.get("format") == "lamq"]


def files(repo: str, rev: str) -> list[list]:
    url = f"https://huggingface.co/api/models/{repo}/revision/{rev}?blobs=true"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "organism-lamq-pin"}), timeout=60) as r:
        j = json.loads(r.read())
    if j.get("sha") != rev:
        raise SystemExit(f"{repo}: the API answered revision {j.get('sha')}, not {rev}")
    out = []
    for s in j["siblings"]:
        if s["rfilename"] in SKIP:
            continue
        lfs = s.get("lfs") or {}
        h = f"sha256:{lfs['sha256']}" if lfs.get("sha256") else f"git:{s['blobId']}"
        out.append([s["rfilename"], int(lfs.get("size") or s["size"]), h])
    return sorted(out)


def main(a: list[str]) -> int:
    ms = lamq_models()
    if a[:1] == ["--check"]:
        lk = json.loads(LOCK.read_text()) if LOCK.exists() else {}
        bad = [m["id"] for m in ms if (lk.get(m["id"]) or {}).get("revision") != m["revision"]
               or sum(f[1] for f in lk[m["id"]]["files"]) != m["size"]]
        print("lamq lock: " + ("ok" if not bad else "stale for " + ", ".join(bad)))
        return 1 if bad else 0
    lk = {m["id"]: {"repo": m["repo"], "revision": m["revision"], "files": files(m["repo"], m["revision"])} for m in ms}
    LOCK.write_text("{\n" + ",\n".join(
        f' {json.dumps(k)}: {{"repo": {json.dumps(v["repo"])}, "revision": {json.dumps(v["revision"])}, "files": [\n'
        + ",\n".join("  " + json.dumps(f) for f in v["files"]) + "\n ]}" for k, v in lk.items()) + "\n}\n")
    for m in ms:
        tot = sum(f[1] for f in lk[m["id"]]["files"])
        print(f"{m['id']}: {len(lk[m['id']]['files'])} files, {tot / 1e9:.2f} GB" + ("" if tot == m["size"] else
              f"  (models.json size {m['size']} differs: set it to {tot})"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
