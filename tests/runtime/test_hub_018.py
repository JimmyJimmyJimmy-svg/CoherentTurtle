#!/usr/bin/env python3
"""0.1.8-test.4: one model picker fed by trusted Hugging Face accounts (core/model/hub.py, lib/install/hub_models.json).

  - one recommended quant per model for this Mac: the best (largest, at most 4-bit class) that runs at 32K or more; the
    context it will get is in the row before anything is downloaded
  - 1-bit, 16/32-bit and NVFP4 quants, projectors and draft heads are never recommended; incomplete split sets never
    offered
  - a download is checked file by file against the sha256 Hugging Face publishes, then added (source hub) and listed by
    the finder as a model on this Mac; a wrong file is refused; deleting removes its whole folder
  - the finder (the one picker's data) carries the hub rows; a tested catalog copy already here stays the one shown

Hermetic: the file lists are written into the kept-list cache (no network); downloads come from a local HTTP server on
127.0.0.1.  python3 tests/runtime/test_hub_018.py
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-hub-018-")).resolve()
FAILS: list[str] = []
N = 0
GB = 1 << 30


def check(name: str, cond, detail="") -> None:
    global N
    N += 1
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}" + (f"\n       {str(detail)[:900]}" if detail else ""))


def main() -> int:
    os.environ["SEEDLING_DATA_HOME"] = str(W / "data")
    sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "model")]
    import model as M
    import found as F
    import hub as H
    import finder as FD

    def listing(repo: str, files: list[tuple[str, int]]) -> None:
        f = H._cache_file(M, repo)
        f.write_text(json.dumps({"repo": repo, "fetched_at": 4e9, "files": [
            {"path": p, "size": s, "sha256": hashlib.sha256(p.encode()).hexdigest()} for p, s in files]}))

    q = "unsloth/Qwen3.5-35B-A3B-GGUF"
    listing(q, [("Qwen3.5-35B-A3B-UD-IQ1_S.gguf", int(9.0 * GB)),
                ("Qwen3.5-35B-A3B-UD-IQ2_XXS.gguf", 10656955008),
                ("Qwen3.5-35B-A3B-UD-IQ3_XXS.gguf", 13080066688),
                ("Qwen3.5-35B-A3B-UD-Q4_K_XL.gguf", 22241950336),
                ("Qwen3.5-35B-A3B-Q8_0.gguf", int(34.4 * GB)),
                ("BF16/Qwen3.5-35B-A3B-BF16-00001-of-00002.gguf", 34 * GB),
                ("BF16/Qwen3.5-35B-A3B-BF16-00002-of-00002.gguf", 34 * GB),
                ("Q6_K/Qwen3.5-35B-A3B-Q6_K-00001-of-00002.gguf", 14 * GB),      # part 2 missing: never offered
                ("mmproj-F16.gguf", 900 << 20),
                ("MTP/mtp-Qwen3.5-35B-A3B-Q4_K.gguf", int(1.5 * GB))])
    q4 = "unsloth/Qwen4-35B-A3B-GGUF"
    listing(q4, [(f"{d}/Qwen4-35B-A3B-{d}-0000{i}-of-00002.gguf", s if i == 1 else 11520258240)
                 for d, s in (("UD-IQ1_S", 9752076384), ("UD-IQ3_XXS", 17214963808), ("UD-Q4_K_XL", 24719106144))
                 for i in (1, 2)])
    old = F.APPLE_SILICON
    F.APPLE_SILICON = True
    try:
        rows = {r["family"]: r for r in H.rows(M, 32768)[0]}
        r = rows.get("qwen3.5-35b-a3b-hub") or {}
        check("32 GB: Qwen3.5 35B-A3B -> UD-Q4_K_XL (the best 4-bit that reaches 32K+), context shown before download",
              r.get("quant") == "UD-Q4_K_XL" and r["fit"]["state"] == "fits" and r["fit"]["context"] >= 131072, r)
        others = [o["quant"] for o in r.get("other_sizes", [])]
        check("other sizes listed; never 1-bit, BF16, an incomplete split, a projector or a draft head",
              "Q8_0" in others and "UD-IQ3_XXS" in others and not any(x in others for x in
                                                                     ("UD-IQ1_S", "BF16", "Q6_K", "F16", "Q4_K")),
              others)
        r4 = rows.get("qwen4-35b-a3b") or {}
        check("32 GB: Qwen4 -> UD-Q4_K_XL; its 11.5 GB lookup table is not counted as memory",
              r4.get("quant") == "UD-Q4_K_XL" and r4["fit"]["context"] >= F.WORK_CTX, r4)
        r24 = {x["family"]: x for x in H.rows(M, 24576)[0]}.get("qwen4-35b-a3b") or {}
        check("24 GB: Qwen4 -> UD-IQ3_XXS (a smaller quant, still >= 32K)",
              r24.get("quant") == "UD-IQ3_XXS" and r24["fit"]["context"] >= F.WORK_CTX, r24)
        r16 = {x["family"]: x for x in H.rows(M, 16384)[0]}.get("qwen4-35b-a3b") or {}
        check("16 GB: nothing of Qwen4 runs; shown as won't fit (the smallest usable quant, never 1-bit)",
              r16.get("fit", {}).get("state") == "wont_fit" and r16.get("quant") == "UD-IQ3_XXS", r16)
    finally:
        F.APPLE_SILICON = old
    check("hub ids name the model, the account and the quant", H.parse_id("qwen4-35b-a3b--unsloth--ud-q4_k_xl")
          == (next(f for f in H.families()["families"] if f["id"] == "qwen4-35b-a3b"), q4, "UD-Q4_K_XL")
          and H.parse_id("qwen4-35b-a3b--someone--q4_k_m") is None and H.parse_id("qwen3.5-9b") is None)
    pubs = {p["account"] for p in H.families()["accounts"]}
    repos = {r.split("/")[0] for f in H.families()["families"] for r in f["repos"]}
    check("every repo is from a listed trusted account, each with its reason",
          repos <= pubs and all(p.get("why") for p in H.families()["accounts"]), (repos, pubs))

    print("download")
    srv_dir = W / "srv"
    (srv_dir / "UD-Q2").mkdir(parents=True)
    blobs = {"UD-Q2/Tiny-UD-Q2_K-00001-of-00002.gguf": b"GGUF" + b"a" * 4000,
             "UD-Q2/Tiny-UD-Q2_K-00002-of-00002.gguf": b"GGUF" + b"b" * 3000}
    for p, b in blobs.items():
        (srv_dir / p).write_bytes(b)

    class Q(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(srv_dir), **k)

        def log_message(self, *a):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Q)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    H.DL = f"http://127.0.0.1:{httpd.server_address[1]}/{{path}}?repo={{repo}}"
    tiny = W / "tiny_models.json"
    fam = {"id": "tiny", "name": "Tiny", "licence": "Apache-2.0", "repos": ["unsloth/Tiny-GGUF"], "kv_mb_per_1k": 1,
           "expert_share": 0, "lazy_bytes": 0, "context": 32768}
    tiny.write_text(json.dumps({"accounts": [{"account": "unsloth", "why": "test"}], "families": [fam]}))
    os.environ["SEEDLING_HUB_MODELS"] = str(tiny)
    H.MIN_FILE = 0
    H._cache_file(M, "unsloth/Tiny-GGUF").write_text(json.dumps({"repo": "unsloth/Tiny-GGUF", "fetched_at": 4e9,
        "files": [{"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in blobs.items()]}))
    mid = "tiny--unsloth--ud-q2_k"
    said = []
    H.get(M, mid, say=lambda *a, **k: said.append(a[0]))
    e = M.index()["models"].get(mid) or {}
    d = Path(e.get("dir", "/nonexistent"))
    check("both parts downloaded into the model's own folder, each matching its sha256",
          all((d / p.rsplit("/", 1)[-1]).read_bytes() == b for p, b in blobs.items()), list(d.iterdir()) if d.is_dir()
          else d)
    check("added as a model from Hugging Face (source hub, its repo, quant, licence)",
          e.get("source") == "hub" and e.get("repo") == "unsloth/Tiny-GGUF" and e.get("quant") == "UD-Q2_K"
          and e.get("path", "").endswith("-00001-of-00002.gguf"), e)
    check("the download says what it gets, from where, its licence", any("unsloth/Tiny-GGUF" in s and "Apache-2.0" in s
                                                                          for s in said), said)
    pl = FD.delete_plan(M, None, mid)
    check("delete plan: the whole folder (both parts), never a forget", pl["ok"] and pl["action"] == "delete"
          and pl["path"] == str(d) and pl["bytes"] >= 7000, pl)
    FD.do_delete(M, None, mid)
    check("delete: folder gone, index entry gone", not d.exists() and mid not in M.index()["models"])

    H._cache_file(M, "unsloth/Tiny-GGUF").write_text(json.dumps({"repo": "unsloth/Tiny-GGUF", "fetched_at": 4e9,
        "files": [{"path": p, "size": len(b), "sha256": "0" * 64} for p, b in blobs.items()]}))
    refused = None
    try:
        H.get(M, mid, say=lambda *a, **k: None)
    except SystemExit as x:
        refused = str(x)
    check("a file that does not match the published sha256 is refused (nothing added)",
          refused and "REFUSED" in refused and mid not in M.index()["models"], refused)
    httpd.shutdown()

    print(f"\n{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
