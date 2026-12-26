#!/usr/bin/env python3
"""Which engine can load a model, decided before loading (regression: the owner's Mac, 2026-12-14, Unsloth's
Qwen4-35B-A3B GGUF stopped Turtle's engine; llama.cpp b12815 printed "unknown pre-tokenizer type: 'qwen4'").

  - the pinned llama.cpp list holds architectures AND BPE pre-tokenizers; a model with an unknown one is flagged
  - Unsloth's Qwen4 file (general.architecture qwen4exp, tokenizer.ggml.pre qwen4) runs on the pinned engine
  - a split model in the Hugging Face cache (parts are links to blobs) is listed and imported by its snapshot path, so
    llama.cpp finds the other parts by name; not listed while a part is missing
  - Unsloth's own llama.cpp (~/.unsloth/llama.cpp) is found with its version and used, as it is, only for a model the
    pinned engine does not know and it does; otherwise the reason says Unsloth's does not know it either
  - the engine's load error for an unknown tokenizer is reported in plain words

Hermetic: real GGUF v3 headers in sparse files, temp HOME and data; no network.
  python3 tests/runtime/test_model_engine_fit.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
ORG = organism_cmd.organism(KIT)
W = Path(tempfile.mkdtemp(prefix="test-engine-fit-")).resolve()
H = W / "home"
HUB = H / ".cache" / "huggingface" / "hub"
GB = 1 << 30
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}" + (f"\n       {str(detail)[:900]}" if detail else ""))


def _s(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def _kv(k: str, v) -> bytes:
    if isinstance(v, str):
        return _s(k) + struct.pack("<I", 8) + _s(v)
    if isinstance(v, list):
        return _s(k) + struct.pack("<I", 9) + struct.pack("<IQ", 8, len(v)) + b"".join(_s(x) for x in v)
    return _s(k) + struct.pack("<I", 4) + struct.pack("<I", v)


def gguf(p: Path, size: int, kv: dict, n_tensors: int = 1) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    head = b"GGUF" + struct.pack("<IQQ", 3, n_tensors, len(kv)) + b"".join(_kv(k, v) for k, v in kv.items())
    for i in range(n_tensors):
        head += _s(f"blk.{i}.w") + struct.pack("<I", 2) + struct.pack("<QQ", 64, 64) + struct.pack("<IQ", 12, 0)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def text(p: Path, arch: str, pre: str | None = None, size: int = 2 * GB, extra: dict | None = None) -> Path:
    # key order as llama.cpp's converter writes it: general.*, <arch>.*, tokenizer.ggml.model, .pre, then the arrays
    kv = {"general.architecture": arch, "general.name": p.stem, f"{arch}.block_count": 2,
          f"{arch}.context_length": 32768, f"{arch}.embedding_length": 2048, "tokenizer.ggml.model": "gpt2"}
    if pre is not None:
        kv["tokenizer.ggml.pre"] = pre
    kv["tokenizer.ggml.tokens"] = ["a", "b", "c"]
    kv.update(extra or {})
    return gguf(p, size, kv)


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN",
                      "HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME", "OLLAMA_MODELS", "LLAMA_CACHE", "UNSLOTH_HOME")}
    e.update({"HOME": str(H), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "SEEDLING_ENGINE_PLATFORM": "darwin-arm64",
              "PYTHONDONTWRITEBYTECODE": "1"})
    e.update(kw)
    return e


def run(*a, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([*ORG, *a], cwd=str(cwd or W), env=env(), capture_output=True, text=True, timeout=120)


def found_json() -> list[dict]:
    r = run("model", "found", "--json")
    try:
        return json.loads(r.stdout)
    except ValueError:
        return [{"error": r.stdout + r.stderr}]


def unsloth(words: list[str], marker: dict | None) -> Path:
    """A stand-in for Unsloth's llama.cpp install: build/bin/llama-server + libllama.dylib carrying these names."""
    d = H / ".unsloth" / "llama.cpp"
    b = d / "build" / "bin"
    b.mkdir(parents=True, exist_ok=True)
    srv = b / "llama-server"
    srv.write_bytes(b"#!/bin/sh\necho 'version: 9999 (abc1234)' >&2\n" + b"\0" * 8192)
    srv.chmod(srv.stat().st_mode | stat.S_IXUSR)
    (b / "libllama.dylib").write_bytes(b"\0junk\0" + b"".join(w.encode() + b"\0" for w in words) + b"\0" * 64)
    if marker is None:
        (d / "UNSLOTH_PREBUILT_INFO.json").unlink(missing_ok=True)
    else:
        (d / "UNSLOTH_PREBUILT_INFO.json").write_text(json.dumps(marker))
    return srv


def main() -> int:
    H.mkdir()
    lock = (KIT / "lib" / "install" / "engines.lock").read_text()
    os.environ.update({k: v for k, v in env().items() if k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME",
                                                                 "ORGANISM_MACHINE_DIR", "SEEDLING_ENGINE_PLATFORM")})
    for k in ("HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME", "UNSLOTH_HOME"):
        os.environ.pop(k, None)
    sys.path.insert(0, str(KIT / "core" / "model"))
    import found as F
    import model as M

    # ---- the pinned list
    names = M.engine_names()
    check("list: for the pinned llama.cpp tag (regenerate with lib/install/llama_archs_gen.py on a bump)",
          re.search(rf"^version llama\.cpp {re.escape(names['tag'])}$", lock, re.M) is not None, names["tag"])
    check("list: architectures, BPE tokenizer models and pre-tokenizers are all there",
          len(names["arch"]) > 100 and "gpt2" in names["bpe"] and len(names["pre"]) > 50,
          {k: len(v) if isinstance(v, set) else v for k, v in names.items()})
    check("list: the owner's Qwen4 (architecture qwen4exp, tokenizer qwen4) is known to the pinned engine",
          "qwen4exp" in names["arch"] and "qwen4" in names["pre"], sorted(names["pre"])[:5])

    # ---- Unsloth's Qwen4 file, split in two in the Hugging Face cache (parts are links to blobs)
    repo = HUB / "models--unsloth--Qwen4-35B-A3B-GGUF"
    snap = repo / "snapshots" / "3260a77" / "UD-Q4_K_XL"
    snap.mkdir(parents=True)
    (repo / "blobs").mkdir()
    q1 = text(repo / "blobs" / "b1", "qwen4exp", "qwen4", 2 * GB,      # (real: 24 + 11 GB; small to fit any test box)
              extra={"split.no": 0, "split.count": 2})
    q2 = gguf(repo / "blobs" / "b2", 1 * GB, {"split.no": 1})
    n1 = snap / "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf"
    n2 = snap / "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf"
    n1.symlink_to(os.path.relpath(q1, snap))
    i = F.gguf_info(n1)
    check("header: the tokenizer model and pre-tokenizer are read (the tokenizer arrays are not)",
          (i or {}).get("kv", {}).get("tokenizer.ggml.pre") == "qwen4"
          and (i or {}).get("kv", {}).get("tokenizer.ggml.model") == "gpt2", i and i.get("kv"))
    rows = [e for e in found_json() if "Qwen4-35B" in str(e.get("path"))]
    check("split: not listed while its second part is not here (still downloading)", rows == [], rows)
    n2.symlink_to(os.path.relpath(q2, snap))
    rows = [e for e in found_json() if "Qwen4-35B" in str(e.get("path"))]
    check("split: listed once, by its snapshot path (llama.cpp finds part 2 by that name), size of both parts",
          len(rows) == 1 and rows[0]["path"] == str(n1) and rows[0]["size_bytes"] == 3 * GB, rows)
    check("split: the pinned engine runs it (no Unsloth engine needed)",
          len(rows) == 1 and rows[0]["runs_here"] is True and not rows[0].get("engine"), rows)
    d = M.detect(n1)
    check("import: keeps the snapshot link path, not the blob", d.get("path") == str(n1), d)
    d2 = M.detect(n2)
    check("import: part 2 points to part 1", d2.get("format") is None and "00001-of-00002" in d2.get("why", ""), d2)
    db = M.detect(q1)
    check("split by header (M1): part 1 reached by its blob path is refused with where to use it from",
          db.get("format") is None and "split in 2 files" in db.get("why", "") and "snapshots" in db.get("why", ""), db)
    check("split (m4): memory needed counts every part", (M.mem_need_mb(str(n1), 4096) or 0) > 3 * 1024,
          M.mem_need_mb(str(n1), 4096))
    up = H / "models" / "Up-00001-of-00002.GGUF"
    text(up, "qwen3", "qwen2", 2 * GB)
    gguf(up.with_name("Up-00002-of-00002.GGUF"), GB, {"split.no": 1})
    # a stale import from before this change: the same model saved by its blob path, under the name import will use
    mid = M.slug(n1.name)
    ixf = W / "data" / "models" / "index.json"
    ixf.parent.mkdir(parents=True, exist_ok=True)
    ixf.write_text(json.dumps({"models": {mid: {"path": str(q1), "format": "gguf", "source": "imported",
                                                "name": n1.name}}}))
    rl = json.loads(run("model", "list", "--json").stdout or "[]")
    st = [x for x in rl if x.get("id") == mid]
    check("stale blob-path import (M1): listed as not runnable, with 'import it again'",
          len(st) == 1 and st[0]["runs_here"] is False and "again" in st[0]["why"], st)
    r = run("model", "import", str(n1))
    check("stale blob-path import (M1): importing the snapshot path replaces it (same file)",
          r.returncode == 0 and "now used from this path" in r.stdout, r.stdout + r.stderr)
    ix = json.loads((W / "data" / "models" / "index.json").read_text()) if (W / "data" / "models" / "index.json").is_file() else {}
    paths = [e.get("path") for e in (ix.get("models") or {}).values()]
    check("import: recorded by its snapshot path", r.returncode == 0 and str(n1) in paths, r.stdout + r.stderr + str(paths))
    fj = found_json()
    rows = [e for e in fj if "Qwen4-35B" in str(e.get("path"))]
    check("found: shows it as imported", len(rows) == 1 and rows[0].get("imported_as"), rows)
    check("split (m7): an upper-case .GGUF split is not listed (llama.cpp matches the part names exactly)",
          not any("Up-0000" in str(e.get("path")) for e in fj), [e.get("path") for e in fj])

    # ---- a model the pinned engine does not know (newer tokenizer / architecture)
    newtok = text(H / "models" / "Next-9B-Q4_K_M.gguf", "qwen4exp", "qwen9zz")
    newarch = text(H / "models" / "Other-9B-Q4_K_M.gguf", "arch9zz", "qwen4")
    spm = gguf(H / "models" / "Spm-3B-Q4_K_M.gguf", 2 * GB,
               {"general.architecture": "llama", "llama.block_count": 2, "tokenizer.ggml.model": "llama",
                "tokenizer.ggml.pre": "whatever9zz", "tokenizer.ggml.tokens": ["a"]})
    w = M.engine_cannot_run(newtok) or ""
    check("tokenizer: an unknown pre-tokenizer is flagged before loading, in plain words",
          "'qwen9zz' tokenizer" in w and "newer engine" in w, w)
    check("tokenizer: a pre-tokenizer on a non-BPE (llama/SPM) tokenizer is not checked (llama.cpp ignores it)",
          M.engine_cannot_run(spm) is None, M.engine_cannot_run(spm))
    check("arch: an unknown architecture is still flagged", "'arch9zz'" in (M.engine_cannot_run(newarch) or ""),
          M.engine_cannot_run(newarch))
    check("no Unsloth engine here: the reason does not mention one",
          "Unsloth" not in w and M.unsloth_engine() is None and M.other_engine(newtok) is None, w)

    # ---- Unsloth's engine on this Mac, knowing the new tokenizer but not arch9zz
    srv = unsloth(["qwen4exp", "qwen9zz", "llama"], {"tag": "b13999", "release_tag": "b13999-mix-abc1234",
                                                       "published_repo": "unslothai/llama.cpp"})
    u = M.unsloth_engine() or {}
    check("unsloth: found with its version from its install record",
          u.get("bin") == str(srv) and u.get("version") == "b13999-mix-abc1234" and u.get("source") == "unslothai/llama.cpp", u)
    o = M.other_engine(newtok) or {}
    check("unsloth: knows the model's architecture and tokenizer", o.get("knows") is True, o)
    check("unsloth: used for that model (it runs, labelled with Unsloth's engine and its version)",
          M.engine_cannot_run(newtok, other_ok=True) is None
          and M.engine_label(newtok) == "Unsloth's engine b13999-mix-abc1234", M.engine_label(newtok))
    check("unsloth: never for a model the pinned engine runs", M.other_engine(n1) is None and M.engine_label(n1) == "")
    wa = M.engine_cannot_run(newarch, other_ok=True) or ""
    check("unsloth: a model it does not know either says so", "arch9zz" in wa and "Unsloth's engine" in wa
          and "does not know it either" in wa, wa)
    rows = {Path(e["path"]).name: e for e in found_json()}
    nt, na = rows.get("Next-9B-Q4_K_M.gguf", {}), rows.get("Other-9B-Q4_K_M.gguf", {})
    check("found: the new-tokenizer model runs here on Unsloth's engine (version shown)",
          nt.get("runs_here") is True and nt.get("engine") == "Unsloth's engine b13999-mix-abc1234", nt)
    check("found: the unknown-architecture model does not", na.get("runs_here") is False and "arch9zz" in na.get("why", ""), na)
    srv_bytes = srv.read_bytes()
    ch = {"model": "next", "engine": "llama.cpp", "engine_bin": str(srv), "path": str(newtok),
          "engine_sha256": M.file_sha256(srv)}
    check("choice: runs Unsloth's binary itself", str(M.choice_bin(ch)) == str(srv))
    check("choice: Turtle's own engine when it knows the model (m3; after a Turtle update)",
          M.choice_bin(dict(ch, path=str(n1))) == M.engine_bin("llama.cpp"))
    srv.write_bytes(srv_bytes + b"changed")
    try:
        M.choice_bin(ch)
        ok, msg = False, "ran it"
    except SystemExit as e:
        ok, msg = "changed since you chose it" in str(e), str(e)
    check("choice (M4): Unsloth's binary changed since it was chosen -> named, not run", ok, msg)
    srv.write_bytes(srv_bytes)
    lib = srv.parent / "libllama.dylib"
    keep = lib.read_bytes()
    lib.write_bytes(b"\x00\x00abcqwen7zz\x00llm_build_qwen7zz\x00" + b"\x00" * 32)
    M._KNOWS_CACHE.clear()
    check("knows: a name only inside a longer string does not count",
          not M._binary_knows(srv.parent, ["qwen7zz"]))
    lib.write_bytes(b"\x00\x00gpt2\x00qwen7zz\x00llama\x00")
    M._KNOWS_CACHE.clear()
    check("knows: the name as its own string counts", M._binary_knows(srv.parent, ["qwen7zz"]))
    lib.write_bytes(keep)
    M._KNOWS_CACHE.clear()
    check("unsloth: its files are not changed by Turtle", srv.read_bytes() == srv_bytes)
    unsloth(["qwen4exp", "qwen9zz"], None)
    check("unsloth: without its install record, the version comes from the binary",
          (M.unsloth_engine() or {}).get("version") == "b9999 (abc1234)", M.unsloth_engine())
    srv.unlink()
    try:
        M.choice_bin(ch)
        ok, msg = False, "no error"
    except SystemExit as e:
        ok, msg = "no longer at" in str(e) and "organism model use next" in str(e), str(e)
    check("choice: Unsloth's engine gone -> a plain message, never another binary", ok, msg)
    check("choice: Turtle's own engine otherwise", M.choice_bin({"engine": "llama.cpp"}) == M.engine_bin("llama.cpp"))

    # ---- the engine's own words
    lg = W / "model.log"
    lg.write_text("main: loading model\nllama_model_load: error loading model: error loading model vocabulary: "
                  "unknown pre-tokenizer type: 'qwen9zz'\nllama_model_load_from_file_impl: failed to load model\n"
                  "main: exiting due to model loading error\n")
    lf = M.load_failure(lg) or ""
    check("load failure: an unknown tokenizer is named, with what to do", "'qwen9zz' tokenizer" in lf
          and "newer engine" in lf and "Turtle's model engine" in lf, lf)
    rr = subprocess.run([*ORG, "init", str(W / "org")], cwd=str(W), env=env(), capture_output=True, text=True)
    org = W / "org"
    cp = M.choice_path(org)
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps({"model": "next", "engine": "llama.cpp", "engine_bin": str(srv),
                              "engine_version": "b13999-mix-abc1234", "path": str(newtok)}))
    (org / "logs").mkdir(exist_ok=True)
    (org / "logs" / "model-engine.log").write_text(lg.read_text())
    lf = M.load_failure(org / "logs" / "model-engine.log") or ""
    check("load failure (M3): names the engine that ran (Unsloth's), not Turtle's pinned one",
          rr.returncode == 0 and "Unsloth's engine on this Mac (b13999-mix-abc1234)" in lf, rr.stderr[-200:] + lf)

    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
