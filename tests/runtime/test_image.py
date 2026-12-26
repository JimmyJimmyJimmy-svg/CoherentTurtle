#!/usr/bin/env python3
"""Tests for core/model/image.py (organism image ...), the model roster (organism model roster) and the turtle's
picture step + model batching.

Hermetic: a stand-in sd-cli (a Python script that records its argv, prints sd-cli's progress bar and writes a PNG)
packed into a local zip pinned by its sha256 in a test engines.lock; a fake Hugging Face cache laid out the way
Unsloth leaves it (snapshots linking into blobs; sparse files, so no disk is used); temp data, state and organism; no
network, no model.

  python3 tests/runtime/test_image.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
ORG = organism_cmd.organism(KIT)
W = Path(tempfile.mkdtemp(prefix="test-image-"))
FAILS: list[str] = []
N = 0
GB = 1 << 30

FAKE_SD = r'''#!/usr/bin/env python3
import json, sys, time, zlib, struct
a = sys.argv[1:]
open(sys.argv[0] + ".argv", "w").write(json.dumps(a))
out = a[a.index("-o") + 1]
steps = int(a[a.index("--steps") + 1])
import os
slow = float(os.environ.get("FAKE_SD_SLEEP") or 0.01)
if "FAIL" in a[a.index("-p") + 1]:
    print("[ERROR] stable-diffusion.cpp: something broke", flush=True); sys.exit(3)
for i in range(1, steps + 1):
    print(f"  |{'=' * i}>{' ' * (steps - i)}| {i}/{steps} - 0.01s/it", flush=True)
    time.sleep(slow)
def chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + \
    chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")
open(out, "wb").write(png)
'''


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}" + (f"\n       {detail[:900]}" if detail else ""))


def env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_PIPE_USED", "ORGANISM_TURN",
                      "HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME", "OLLAMA_MODELS", "LLAMA_CACHE")}
    e.update({"SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
              "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "HOME": str(W / "home"),
              "SEEDLING_ENGINES_LOCK": str(W / "engines.lock"), "SEEDLING_MODELS_CATALOG": str(W / "models.json"),
              "SEEDLING_ENGINE_PLATFORM": "linux-x64", "PYTHONDONTWRITEBYTECODE": "1"})
    e.update(kw)
    return e


def run(*a, cwd=None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([*ORG, *a], cwd=str(cwd or W / "org"), env=env(**kw), capture_output=True,
                          text=True, timeout=120)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sparse(p: Path, size: int, head: bytes = b"GGUF") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(head)
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def hf(repo: str, rel: str, size: int, head: bytes = b"GGUF") -> Path:
    """A file in a Hugging Face cache the way huggingface_hub writes it: snapshots/<rev>/<rel> -> ../../blobs/<id>."""
    top = W / "home" / ".cache" / "huggingface" / "hub" / ("models--" + repo.replace("/", "--"))
    blob = sparse(top / "blobs" / hashlib.sha1(rel.encode()).hexdigest(), size, head)
    link = top / "snapshots" / "abc123" / rel
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(os.path.relpath(blob, link.parent))
    return link


def setup() -> dict:
    (W / "home").mkdir()
    real = json.loads((KIT / "lib" / "install" / "models.json").read_text())
    # stand-in engine zip (flat, like the real sd-master-...-bin-*.zip); execute bit set in the zip
    zp = W / "sd.zip"
    with zipfile.ZipFile(zp, "w") as z:
        zi = zipfile.ZipInfo("sd-cli")
        zi.external_attr = 0o100755 << 16
        z.writestr(zi, FAKE_SD)
        z.writestr("stable-diffusion.cpp.txt", "MIT\n")
    (W / "engines.lock").write_text(
        "version llama.cpp b12815\nversion mlx-lm 0.32.2\nversion stable-diffusion.cpp master-test\n"
        f"stable-diffusion.cpp linux-x64 {sha(zp)} file://{zp}\n")
    # the owner's Unsloth downloads: another quant than the pinned one, text encoder + its projector, the VAE
    parts = {"diffusion": hf("unsloth/Qwen-Image-2.1-Turbo-GGUF", "qwen-image-2.1-turbo-Q8_0.gguf", 7 * GB),
             "llm": hf("unsloth/Qwen3-VL-8B-Instruct-GGUF", "Qwen3-VL-8B-Instruct-Q4_K_M.gguf", 5 * GB),
             "mmproj": hf("unsloth/Qwen3-VL-8B-Instruct-GGUF", "mmproj-F16.gguf", 1 * GB),
             "vae": hf("Qwen/Qwen-Image-2.1-Turbo", "vae/diffusion_pytorch_model.safetensors", 600 << 20, b"\x08")}
    # a second catalog entry whose VAE is nowhere on this machine: downloaded from a local file
    vsrc = W / "src" / "tiny_vae.safetensors"
    vsrc.parent.mkdir()
    vsrc.write_bytes(b"\x08" + os.urandom(11 << 20))
    e2 = json.loads(json.dumps(real["image_models"][0]))
    e2["id"] = "needs-vae"
    e2["parts"]["vae"] = {"file": "tiny_vae.safetensors", "size": vsrc.stat().st_size, "sha256": sha(vsrc),
                          "url": f"file://{vsrc}", "match": r"tiny_vae\.safetensors$"}
    (W / "models.json").write_text(json.dumps({"models": real["models"][:1],
                                               "image_models": real["image_models"] + [e2]}))
    r = subprocess.run([*ORG, "init", str(W / "org")], cwd=str(W), env=env(), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return parts


def main() -> int:
    parts = setup()
    org = W / "org"
    os.environ.update({k: v for k, v in env().items() if k.startswith(("SEEDLING_", "XDG_", "ORGANISM_MACHINE"))
                       or k == "HOME"})
    for k in ("HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME"):
        os.environ.pop(k, None)
    sys.path.insert(0, str(KIT / "core" / "model"))
    import image as I

    # ---- the owner's parts are found in place
    r = run("image", "models", "--json")
    rows = {x["id"]: x for x in json.loads(r.stdout)["models"]} if r.returncode == 0 else {}
    q = rows.get("qwen-image-2.1-turbo") or {}
    p = q.get("parts") or {}
    check("models: lists the catalog's image model", bool(q), r.stdout + r.stderr)
    check("models: diffusion found in the Hugging Face cache (another quant than the pinned one)",
          (p.get("diffusion") or {}).get("path") == str(parts["diffusion"]) and
          p["diffusion"]["source"] == "Hugging Face", json.dumps(p))
    check("models: text encoder found, its projector (mmproj) not taken",
          (p.get("llm") or {}).get("path") == str(parts["llm"]), json.dumps(p.get("llm")))
    check("models: VAE found inside the model's own repo (vae/diffusion_pytorch_model)",
          (p.get("vae") or {}).get("path") == str(parts["vae"]), json.dumps(p.get("vae")))
    check("models: ready, nothing to download", q.get("ready") is True and q.get("missing") == [])
    check("models: a set with a missing part says so and its size", rows.get("needs-vae", {}).get("missing") == ["vae"]
          and rows["needs-vae"]["missing_mb"] == 11)
    exact = sparse(W / "home" / "models" / "qwen-image-2.1-turbo-Q4_K_M.gguf", 4 * GB)
    f = I.find_parts(I.entry("qwen-image-2.1-turbo"))
    check("find: the exact pinned file wins over another quant", f["diffusion"]["path"] == str(exact), str(f))
    exact.unlink()
    sparse(W / "home" / "models" / "qwen-image-2.1-turbo-Q4_K_M.gguf.part", 4 * GB)
    f = I.find_parts(I.entry("qwen-image-2.1-turbo"))
    check("find: a partial download is never used", f["diffusion"]["path"] == str(parts["diffusion"]))

    # ---- settings a request may change
    e = I.entry("qwen-image-2.1-turbo")
    s = I.settings(e, {"width": 3000, "height": 1000, "steps": 500, "cfg_scale": -2, "seed": 7, "negative": "x" * 2000})
    check("settings: clamped and sizes divisible by 32; a turbo preset keeps its own steps", s["width"] == 2048
          and s["height"] == 992 and s["steps"] == 8 and s["cfg_scale"] == 0.0 and s["seed"] == 7 and len(s["negative"]) == 1000, str(s))
    s = I.settings(e, {})
    check("settings: the makers' defaults (8 steps, cfg 1, euler, turbo sigmas, 1024)", s["steps"] == 8 and
          s["cfg_scale"] == 1.0 and s["sigmas"] == "qwen-image-2.1-turbo" and s["width"] == 1024 and
          isinstance(s["seed"], int))

    # ---- make (engine installed from the pinned zip on first use)
    out = W / "out" / "boat.png"
    r = run("image", "make", "--prompt", "a red boat at dawn", "--out", str(out), "--json", "--width", "512")
    try:
        res = json.loads(r.stdout)
    except ValueError:
        res = {}
    eng = W / "data" / "engines" / "stable-diffusion.cpp" / "master-test"
    av = json.loads((eng / "sd-cli.argv").read_text()) if (eng / "sd-cli.argv").exists() else []
    check("make: engine installed from the pinned zip, execute bit kept", (eng / ".complete").is_file()
          and os.access(eng / "sd-cli", os.X_OK), r.stderr)
    check("make: picture written with a sidecar (prompt, settings, seconds)", res.get("ok") and out.is_file()
          and json.loads(out.with_suffix(".json").read_text())["prompt"] == "a red boat at dawn", r.stdout + r.stderr)
    check("make: sd-cli given the three parts and the turbo settings",
          av[av.index("--diffusion-model") + 1] == str(parts["diffusion"]) and av[av.index("--llm") + 1] ==
          str(parts["llm"]) and av[av.index("--vae") + 1] == str(parts["vae"]) and "--sigmas" in av and
          av[av.index("-W") + 1] == "512" and av[av.index("--steps") + 1] == "8" if av else False, str(av))
    check("make: progress readable from the log", I.progress_of(out.with_suffix(".log")) == {"step": 8, "steps": 8})
    r = run("image", "make", "--prompt", "FAIL please", "--out", str(W / "out" / "f.png"), "--json")
    res = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    check("make: an engine failure is reported with its last lines", r.returncode == 1 and
          "exit 3" in res.get("error", "") and "something broke" in res.get("error", ""), r.stdout)
    r = run("image", "make", "--model", "needs-vae", "--prompt", "x", "--out", str(W / "out" / "m.png"), "--json")
    res = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    check("make: missing part named with the command that gets it", r.returncode == 1 and
          "vae" in res.get("error", "") and "organism image get needs-vae" in res.get("error", ""), r.stdout)
    r = run("image", "get", "needs-vae")
    check("get: only the missing part downloaded (sha256 checked); found parts used in place", r.returncode == 0 and
          (W / "data" / "models" / "images" / "needs-vae" / "tiny_vae.safetensors").is_file() and
          not (W / "data" / "models" / "images" / "needs-vae" / "qwen-image-2.1-turbo-Q4_K_M.gguf").exists(),
          r.stdout + r.stderr)

    # ---- unsafe zip refused
    import model as M
    bad = W / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../evil", "x")
    try:
        M._unzip(bad, W / "unz")
        ok = False
    except SystemExit as x:
        ok = "REFUSED" in str(x)
    check("unzip: '..' entry refused", ok and not (W / "evil").exists())

    # ---- ask (inside a turn) -> job; the owner's request it answers is remembered
    tdir = org / ".organism" / "turtle"
    (tdir / "requests").mkdir(parents=True, exist_ok=True)
    # the owner's request and the running turn as the turtle records them, in its private state (review M10)
    priv = W / "state" / "organism" / json.loads((org / ".organism" / "organism.json").read_text())["id"] / "turtle"
    (priv / "requests").mkdir(parents=True, exist_ok=True)
    req = priv / "requests" / "20261214T050000Z_request_root_abc.json"
    req.write_text(json.dumps({"member": "root", "kind": "request", "task": "make me a picture of a boat",
                               "by": "owner", "created_at": "2026-12-14T05:00:00Z"}))
    (priv / "current.json").write_text(json.dumps({"status": "RUNNING", "refs": ["owner-requests/" + req.name]}))
    r = run("image", "ask", "--prompt", "a boat", ORGANISM_MEMBER="root")
    check("ask: refused until the owner turns a picture model on", r.returncode != 0 and "turned on" in r.stderr,
          r.stderr)
    run("model", "roster", "add", "qwen-image-2.1-turbo", "image")
    r = run("image", "ask", "--prompt", "a boat", "--model", "needs-vae", ORGANISM_MEMBER="root")
    check("ask: a picture model not turned on is refused", r.returncode != 0 and "not a picture model" in r.stderr)
    r = run("image", "ask", "--prompt", "a red boat at dawn, film photo", "--steps", "6", ORGANISM_MEMBER="root")
    js = I.jobs(org, "PENDING")
    check("ask: job queued for the turtle", r.returncode == 0 and len(js) == 1 and js[0][1]["member"] == "root"
          and js[0][1]["given"].get("steps") == 6, r.stdout + r.stderr)
    check("ask: remembers the owner's request it answers", js and js[0][1]["for_requests"] == [req.stem])
    r = run("image", "ask", "--prompt", "", ORGANISM_MEMBER="root")
    check("ask: empty prompt refused", r.returncode != 0 and "prompt" in r.stderr)
    (priv / "current.json").write_text(json.dumps({"status": "DONE"}))

    # ---- the turtle's picture step
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    os.environ["ORGANISM_ROOT"] = str(org)
    import turtle as T
    L = T.Loop(org)
    cfg = T.cfg_of(org)
    job = L.image_due({"ready": []}, cfg)
    check("loop: a waiting picture runs when nothing else is ready", job is not None)
    far = {"member": "x", "local": True, "pipe": "open", "kinds": ["inbox"], "score": 50}
    check("loop: a fresh picture waits while steps on the loaded model run",
          L.image_due({"ready": [far]}, dict(cfg, image_max_wait_min=600)) is None)
    check("loop: ...but runs when the member that asked is next",
          L.image_due({"ready": [dict(far, member="root")]}, dict(cfg, image_max_wait_min=600)) is not None)
    check("loop: a picture never goes ahead of your own ready request, even after the wait (N-m3)",
          L.image_due({"ready": [dict(far, kinds=["owner"])]}, dict(cfg, image_max_wait_min=0)) is None
          and L.image_due({"ready": [dict(far, pin=True, local=False)]}, dict(cfg, image_max_wait_min=0)) is None)
    check("loop: ...unless that request is the asking member's",
          L.image_due({"ready": [dict(far, kinds=["owner"], member="root")]}, cfg) is not None)
    # N-m2: an error after the picture was marked RUNNING must not leave the panel on "making a picture"
    _orig_run = L._image_run

    def _boom(f, j, cfg_, im, mm):
        T.wj(L.s / "image_current.json", {"status": "RUNNING", "kind": "image", "turn_id": "img_x_1",
                                          "job": str(f.relative_to(org))})
        L.set_state(status="working", why="making a picture")
        raise RuntimeError("engine vanished")
    L._image_run = _boom
    L.image_step(job, cfg)
    L._image_run = _orig_run
    icur = json.loads((L.s / "image_current.json").read_text())
    check("loop: an error mid-picture clears 'making a picture' (N-m2)",
          icur.get("status") == "FAILED" and L.state.get("status") == "resting", json.dumps([icur, L.state]))
    jb = json.loads(job[0].read_text())
    jb.update(status="PENDING", result=None, attempts=0)
    job[0].write_text(json.dumps(jb))
    job = (job[0], jb)
    L.image_step(job, cfg)
    j = json.loads(job[0].read_text())
    tr = [t for t in T.turns(org) if t.get("kind") == "image"]
    img = (j.get("result") or {}).get("path") or ""
    check("loop: picture made into the member's folder (images/)", j["status"] == "DONE" and Path(img).is_file()
          and Path(img).parent == org / "images", json.dumps(j)[:600])
    check("loop: recorded as a finished step (kind image, no cost)", len(tr) == 1 and tr[0]["outcome"] == "ok"
          and tr[0]["cost_usd"] == 0.0 and tr[0]["image"] == img)
    again = [json.loads(x.read_text()) for x in (tdir / "requests").glob("*_again_root_*.json")]
    check("loop: the member gets a turn with the picture", any(img in a.get("why", "") for a in again))
    rs = T.results(org, 5)
    check("loop: results show the picture to open", rs and rs[0].get("image") == img and rs[0]["open"] == img
          and rs[0]["title"].startswith("Picture: "), json.dumps(rs[:1])[:500])
    check("loop: a picture for your request is titled with your words, its description kept apart (UX m12)",
          rs and rs[0]["title"] == "Picture: make me a picture of a boat"
          and rs[0].get("prompt") == "a red boat at dawn, film photo", json.dumps(rs[:1])[:500])
    st = L.stats()
    check("loop: time and memory of the run kept (measured, not assumed)", (st.get("image_runs") or [{}])[-1].get("ok")
          and "peak_mb" in st["image_runs"][-1])
    import shutil
    (priv / "requests" / "done").mkdir(exist_ok=True)
    shutil.move(str(req), str(priv / "requests" / "done" / req.name))
    fd = T.feed(org, {"now": None}, None)
    row = next((x for x in fd if x["id"] == req.stem), {})
    check("feed: your request shows the picture made for it", row.get("image") == img, json.dumps(fd)[:500])
    check("n_hour/root limits: pictures are not counted as turns",
          sum(1 for t in T.turns(org) if t.get("member") == "root" and t.get("kind") != "image") == 0)

    # ---- review B1/B2/M1/M5/M6/M7: job files members can write; stop; retries
    jd = tdir / "images"
    def job(fname, **kw):
        jf = jd / f"{fname}.json"
        jf.write_text(json.dumps(kw))
        return jf, json.loads(jf.read_text())
    jf, jj = job("bad1", status="PENDING", prompt="x")
    check("B2: a malformed job is marked FAILED, the loop goes on", L.image_step((jf, jj), cfg) is True and
          json.loads(jf.read_text())["status"] == "FAILED")
    jf, jj = job("2026-12-14T05-10-00Z_aaaaaa", id="2026-12-14T05-10-00Z_aaaaaa", status="PENDING", member="root",
                 model="renamed-model", prompt="x", created_at="2026-12-14T05:10:00Z")
    L.image_step((jf, jj), cfg)
    check("B1/M5b: a model not turned on is refused, not run (no exit)", json.loads(jf.read_text())["status"] ==
          "FAILED" and "not turned on" in json.loads(jf.read_text())["result"]["error"])
    jf, jj = job("2026-12-14T05-11-00Z_bbbbbb", id="2026-12-14T05-11-00Z_bbbbbb", status="PENDING", member="root",
                 model="qwen-image-2.1-turbo", prompt="a cat", name="x/../../../../../tmp/p25-escape",
                 created_at="2026-12-14T05:11:00Z")
    L.image_step((jf, jj), cfg)
    jr = json.loads(jf.read_text())
    check("M1: a path in the job's name cannot write outside the organism", jr["status"] == "DONE" and
          Path(jr["result"]["path"]).parent == org / "images" and not Path("/tmp/p25-escape.png").exists(),
          json.dumps(jr)[:400])
    check("M7: the record id carries the attempt", any(t["turn_id"] == "img_2026-12-14T05-11-00Z_bbbbbb_1"
                                                      for t in T.turns(org)))
    r = run("image", "make", "--prompt", "x", "--out", str(W / "out" / "o.png"), ORGANISM_TURN="1")
    check("M5a: a member session cannot run the image engine itself", r.returncode != 0 and "owner" in r.stderr)
    r = run("image", "get", "needs-vae", ORGANISM_TURN="1")
    check("M5a: ...nor start downloads", r.returncode != 0 and "owner" in r.stderr)
    jf, jj = job("2026-12-14T05-12-00Z_cccccc", id="2026-12-14T05-12-00Z_cccccc", status="PENDING", member="root",
                 model="qwen-image-2.1-turbo", prompt="a slow cat", created_at="2026-12-14T05:12:00Z")
    ctl = T.control(org)
    ctl["stop_turn"] = "current"
    T.save_control(org, ctl)
    os.environ["FAKE_SD_SLEEP"] = "1"
    t0 = __import__("time").time()
    L.image_step((jf, jj), cfg)
    os.environ.pop("FAKE_SD_SLEEP")
    jr = json.loads(jf.read_text())
    check("M6: Stop ends a picture being made (engine killed, not retried, member told)",
          jr["status"] == "FAILED" and jr["result"].get("stopped") and __import__("time").time() - t0 < 7
          and "stop_turn" not in T.control(org), json.dumps(jr)[:300])

    # ---- roster: several models, one per step, batching
    a1, a2 = W / "m" / "general-a.gguf", W / "m" / "coder-b.gguf"
    for x in (a1, a2):
        x.parent.mkdir(exist_ok=True)
        x.write_bytes(b"GGUF" + os.urandom(1000))
    run("model", "import", str(a1), "--name", "gen")
    run("model", "import", str(a2), "--name", "coder")
    # how to ask for a picture is in every session's prompt, the same in both run modes (audit parity, 2026-12-14)
    sys.path.insert(0, str(KIT / "core" / "water"))
    import prompt as promptmod
    pl = promptmod.picture_lines(org)
    check("prompt: members are told how to ask for a picture (both run modes)",
          any("organism image ask --prompt" in x for x in pl), pl)
    r1 = run("model", "roster", "add", "gen", "general")
    r2 = run("model", "roster", "add", "coder", "coding")
    r3 = run("model", "roster", "add", "qwen-image-2.1-turbo", "image")
    r = run("model", "roster", "--json")
    ro = json.loads(r.stdout) if r.returncode == 0 else {}
    check("roster: text and image models enabled with roles", {m["id"]: m["role"] for m in ro.get("models", [])} ==
          {"gen": "general", "coder": "coding", "qwen-image-2.1-turbo": "image"} and ro["max_loaded"] == 1, r1.stderr + r2.stderr + r3.stderr + r.stdout)
    check("roster: memory need shown for text models", all(m.get("mem_mb") for m in ro["models"]
                                                             if m["role"] != "image"))
    r = run("model", "roster", "add", "nope", "general")
    check("roster: unknown model refused", r.returncode != 0 and "no model 'nope'" in r.stderr)
    r = run("model", "roster", "add", "gen", "general", ORGANISM_TURN="1")
    check("roster: a member session cannot change it", r.returncode != 0 and "owner" in r.stderr)
    check("pick: builders get the coding model", M.pick_for(org, "dev-frontend") == "coder")
    check("pick: others get the general model", M.pick_for(org, "writer") == "gen")
    run("model", "roster", "for", "coder", "writer")
    check("pick: a model the owner named for a member wins", M.pick_for(org, "writer") == "coder")
    run("model", "roster", "for", "coder")
    r = run("model", "roster", "max-loaded", "2")
    check("roster: max-loaded set", r.returncode == 0 and M.roster(org)["max_loaded"] == 2)

    # batching: the best step needs 'coder', 'gen' is loaded; a close second on 'gen' goes first
    (M.choice_path(org)).write_text(json.dumps({"model": "gen", "port": 1}))
    T.wanted_model = lambda root, c, env=None: {"dev": "coder", "writer": "gen", "w2": "gen"}.get(c["member"])
    mk = lambda m, sc, **k: dict({"member": m, "score": sc, "kinds": ["inbox"], "why": m, "local": True}, **k)
    best, close = mk("dev", 100), mk("writer", 80)
    out = T.batch_by_model(org, [best, close], cfg, {})
    check("batch: a close step on the loaded model goes first", out[0]["member"] == "writer"
          and "fewer switches" in out[0]["why"])
    out = T.batch_by_model(org, [mk("dev", 100), mk("writer", 40)], cfg, {})
    check("batch: a much better step pays for the switch", out[0]["member"] == "dev")
    out = T.batch_by_model(org, [mk("dev", 100, kinds=["owner"]), mk("writer", 99)], cfg, {})
    check("batch: your requests are never moved back", out[0]["member"] == "dev")
    out = T.batch_by_model(org, [mk("dev", 100), mk("x", 90, kinds=["owner"]), mk("writer", 95)], cfg, {})
    check("M4: nothing jumps ahead of your request further down", out[0]["member"] == "dev")
    out = T.batch_by_model(org, [mk("dev", 100), mk("writer", 95)], cfg, {}, rotated="writer")
    check("M4: the max_in_row rotation stays in force", out[0]["member"] == "dev")
    M.roster_add(org, "coder", None, front=True)
    check("M2/N-M2: 'model use' puts the model first and keeps its role",
          M.roster(org)["models"][0]["id"] == "coder" and M.roster(org)["models"][0]["role"] == "coding")
    jf, jj = job("2026-12-14T05-20-00Z_dddddd", id="2026-12-14T05-20-00Z_dddddd", status="PENDING", member="root",
                 model="qwen-image-2.1-turbo", prompt="x", created_at=["bad"])
    ok = True
    try:
        L.image_due({"ready": [mk("dev", 1)]}, cfg)
    except Exception:
        ok = False
    check("N-B1: a malformed created_at does not stop the loop", ok)
    jf.unlink()
    jf, jj = job("2026-12-14T05-21-00Z_eeeeee", id="2026-12-14T05-21-00Z_eeeeee", status="PENDING", member="ghost",
                 model="qwen-image-2.1-turbo", prompt="x", created_at="2026-12-14T05:21:00Z")
    L.image_step((jf, jj), cfg)
    check("M5c: a picture for a member that does not exist is refused", json.loads(jf.read_text())["status"] == "FAILED")
    jf, jj = job("2026-12-14T05-22-00Z_ffffff", id="2026-12-14T05-22-00Z_ffffff", status="PENDING", member="root",
                 model="qwen-image-2.1-turbo", prompt="x", created_at="2026-12-14T05:22:00Z")
    os.environ["FAKE_SD_SLEEP"] = "1"
    L.stop_ev.set()
    L.image_step((jf, jj), cfg)
    L.stop_ev.clear()
    os.environ.pop("FAKE_SD_SLEEP")
    jr = json.loads(jf.read_text())
    check("N-M1: a shutdown during a picture asks for it again (not failed)", jr["status"] == "PENDING"
          and int(jr.get("attempts") or 0) == 0, json.dumps(jr)[:300])

    print(f"\n{N - len(FAILS)}/{N} passed" + (f"; FAILED: {', '.join(FAILS)}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        if not os.environ.get("KEEP_TEST_DIR"):
            import shutil
            shutil.rmtree(W, ignore_errors=True)
