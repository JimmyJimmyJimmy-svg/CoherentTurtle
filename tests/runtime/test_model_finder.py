#!/usr/bin/env python3
"""0.1.7 M2: the model finder (family badges, fit badges, suggestion only when it helps), unload, and delete that
never touches a file Turtle did not download. Hermetic: a temporary data home, sparse files for models, the machine's
memory and the running engines stubbed (no network, no engine)."""
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-model-finder-")).resolve()
os.environ["SEEDLING_DATA_HOME"] = str(W / "data")
os.environ["HOME"] = str(W / "home")
(W / "home").mkdir()
os.environ.pop("ORGANISM_TURN", None)
os.environ["XDG_STATE_HOME"] = str(W / "state")       # never the real state folders
sys.path[:0] = [str(KIT / "core" / "model"), str(KIT / "lib")]
import model as mm  # noqa: E402
import finder  # noqa: E402
import found as fit  # noqa: E402

fails = passed = 0


def check(name, ok, detail=""):
    global fails, passed
    if ok:
        passed += 1
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name} {detail}")


def sparse(p: Path, size: int) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"GGUF")
        sparse_files.sparse(f)
        f.truncate(size)
    return p


def machine(ram_mb: int):
    real = REAL_RECOMMEND
    mm.recommend = lambda m=None: real({"ram_mb": ram_mb, "gpus": [{"unified": True}]})


REAL_RECOMMEND = mm.recommend
ROOT = W / "org"
(ROOT / ".organism").mkdir(parents=True)
CHOICE = {}
mm.choice = lambda root: dict(CHOICE) if CHOICE else None
ENGINES = []
mm.turtle_engines = lambda: list(ENGINES)
mm.holders = lambda root, ch: ([], [])
ROSTER = {"models": [], "max_loaded": 1}
mm.roster = lambda root: json.loads(json.dumps(ROSTER))
mm.save_roster = lambda root, r: ROSTER.update(r)
mm.owner_only = lambda what: None
cat = {c["id"]: c for c in mm.catalog()}

# ---------------------------------------------------------------- badges
for c in mm.catalog():
    b = finder.badge(c["name"], c.get("file"), c.get("repo"))
    check(f"badge: catalog family '{c['id']}' has its own badge", b["key"] != "other", b)
check("badge: unknown family gets the neutral badge", finder.badge("Zebra-7B-Q4_K_M.gguf")["key"] == "other")
check("badge: Llama / Gemma / Mistral / DeepSeek told apart",
      [finder.badge(n)["key"] for n in ("Llama-3.2-3B", "gemma-3-4b-it", "Devstral-Small", "DeepSeek-R1-Distill")]
      == ["llama", "gemma", "mistral", "deepseek"])
check("badge: 'phi' needs a version (not 'graphics')", finder.badge("graphics-helper")["key"] == "other"
      and finder.badge("Phi-4-mini")["key"] == "phi")
bj = json.loads((KIT / "lib" / "install" / "family_badges.json").read_text())
check("badge: no logo is fetched (no URL in the badge map; logos null until a brand approves)",
      not re.search(r"https?://", json.dumps(bj)) and all(f.get("logo") is None for f in bj["families"]))
check("badge: every badge has a label and one initial", all(f["label"] and len(f["initial"]) == 1
                                                          for f in bj["families"]))
sw = "\n".join(p.read_text() for p in (KIT / "mac" / "Sources").rglob("*.swift"))
check("badge: the app fetches no badge or logo from the network", not re.search(r"https?://[^\"]*(logo|badge|icon)",
                                                                                  sw, re.I))
check("quant: read from the file name", finder.quant("Qwen3.5-4B-Q4_K_M.gguf") == "Q4_K_M"
      and finder.quant("x-UD-IQ2_M.gguf") == "UD-IQ2_M" and finder.quant("model.gguf") is None)

# ---------------------------------------------------------------- fit badges (catalog numbers; the found rule)
c4, c9, c35 = cat["qwen3.5-4b"], cat["qwen3.5-9b"], cat["qwen3.5-35b-a3b"]


def fb(c, ram):
    return finder.fit_badge(fit, c["size"], c.get("kv_mb_per_1k"), c.get("context"), ram)


check("fit: 4B on an 8 GB Mac fits (at most 16K there) or is tight, never 'won't fit'",
      fb(c4, 8192)["state"] in ("fits", "tight"), fb(c4, 8192))
check("fit: 9B on an 8 GB Mac won't fit, with the reason in GB", fb(c9, 8192)["state"] == "wont_fit"
      and "GB" in fb(c9, 8192)["why"], fb(c9, 8192))
check("fit: 9B on 16 GB fits", fb(c9, 16384)["state"] == "fits", fb(c9, 16384))
check("fit: 35B-A3B on 16 GB won't fit, fits on 32 GB", fb(c35, 16384)["state"] == "wont_fit"
      and fb(c35, 32768)["state"] == "fits", (fb(c35, 16384), fb(c35, 32768)))
check("fit: the badge's context is the one use/recommend would start (found.fit_context)",
      fb(c9, 16384)["context"] == fit.fit_context(c9["size"] / (1 << 20), c9["kv_mb_per_1k"], 16384, c9["context"]))
tight = finder.fit_badge(fit, 2300 << 20, 40, 32768, 8192)    # fits the 8 GB budget at 8K, not at 16K
check("fit: a model that fits only below 16K is 'tight' and says smaller steps", tight["state"] == "tight"
      and tight["context"] < 16384 and "smaller steps" in tight["why"], tight)
check("fit: unknown memory says so", finder.fit_badge(fit, 1, None, None, 0)["state"] == "unknown")

# ---------------------------------------------------------------- finder rows + suggestion
machine(8192)
r = finder.finder(mm, ROOT, with_advice=False)
ids = [x["id"] for x in r["rows"]]
check("finder: every catalog model is listed", set(cat) <= set(ids), ids)
labels = [x["badge"]["label"].lower() for x in r["rows"] if not x["in_use"] and not x["here"]]
check("finder: rows grouped by family (in use and downloaded first, then by family)", labels == sorted(labels), labels)
check("finder: no model in use -> the fit-rule pick is suggested", r["suggestion"] and r["suggestion"]["why"] ==
      "no_model" and r["suggestion"]["id"] == "qwen3.5-4b", r["suggestion"])
check("finder: --fits leaves out what won't fit", all(x["fit"]["state"] in ("fits", "tight")
                                                       for x in finder.finder(mm, ROOT, fits_only=True,
                                                                              with_advice=False)["rows"]))
check("finder: search by family name", {x["badge"]["key"] for x in finder.finder(mm, ROOT, search="inkling",
                                                                                   with_advice=False)["rows"]}
      == {"inkling"})
check("finder: small filter", all("small" in x["tags"] for x in finder.finder(mm, ROOT, tag="small",
                                                                               with_advice=False)["rows"]))

f4 = sparse(mm.models_dir() / c4["file"], c4["size"])
CHOICE.update(model="qwen3.5-4b", context=16384, port=18555, engine="llama.cpp")
r = finder.finder(mm, ROOT, with_advice=False)
check("finder: a Mac whose fitting 4B is in use sees NO download suggestion (no fixed 'Download 9B')",
      r["suggestion"] is None, r["suggestion"])
check("finder: current model reported with its context", r["current"] and r["current"]["id"] == "qwen3.5-4b"
      and r["current"]["context"] == 16384, r["current"])
machine(32768)
r = finder.finder(mm, ROOT, with_advice=False)
check("finder: a 32 GB Mac with a fitting 4B still gets no suggestion without a measured gain",
      r["suggestion"] is None, r["suggestion"])
adv = {"advice": "switch", "text": "This coding job will work better with Qwen3.5 9B at 64K ...",
       "command": "organism model use qwen3.5-9b --context 65536"}
s = finder.suggestion(mm, finder.rows(mm, 32768, True, CHOICE), CHOICE, adv)
check("finder: a measured advisor gain is the suggestion (A3 card), with download size when needed",
      s and s["why"] == "advisor" and s["id"] == "qwen3.5-9b" and s["here"] is False and s["download_gb"] == 5.3, s)
f35 = sparse(mm.models_dir() / c35["file"], c35["size"])
CHOICE.update(model="qwen3.5-35b-a3b")
machine(16384)
r = finder.finder(mm, ROOT, with_advice=False)
check("finder: model in use does not fit this Mac -> the fit-rule pick, with why",
      r["suggestion"] and r["suggestion"]["why"] == "does_not_fit" and r["suggestion"]["id"] == "qwen3.5-9b",
      r["suggestion"])
CHOICE.update(model="qwen3.5-4b")

# ---------------------------------------------------------------- delete
f9 = sparse(mm.models_dir() / c9["file"], 300 << 20)
part = mm.models_dir() / (c9["file"] + ".part")
part.write_bytes(b"x" * 1000)
pl = finder.delete_plan(mm, ROOT, "qwen3.5-9b")
check("delete: plan counts the file and its partial download", pl["ok"] and pl["action"] == "delete"
      and pl["bytes"] == f9.stat().st_size + 1000, pl)
check("delete: plan changes nothing", f9.exists() and part.exists())
ROSTER["models"] = [{"id": "qwen3.5-4b", "role": "general"}, {"id": "qwen3.5-9b", "role": "coding"}]
d = finder.do_delete(mm, ROOT, "qwen3.5-9b")
check("delete: file and partial gone, size reported", d.get("done") and not f9.exists() and not part.exists()
      and d["bytes"] == (300 << 20) + 1000, d)
check("delete: the roster entry goes with it", [x["id"] for x in ROSTER["models"]] == ["qwen3.5-4b"], ROSTER)
pl = finder.delete_plan(mm, ROOT, "qwen3.5-4b")
check("delete: refuses the model this turtle uses", not pl["ok"] and "choose another" in pl["why"] and f4.exists(),
      pl)
CHOICE.update(model="qwen3.5-35b-a3b")
ENGINES.append({"pid": 1, "kind": "llama.cpp", "model_path": str(f4), "port": 1})
pl = finder.delete_plan(mm, ROOT, "qwen3.5-4b")
check("delete: refuses a model a running engine has loaded (another setup's too)", not pl["ok"]
      and "unload" in pl["why"], pl)
ENGINES.clear()
# a link in Turtle's model folder pointing at the owner's own file: never followed, never deleted
own = sparse(W / "home" / "mine" / "keep.gguf", 5 << 20)
f4.unlink()
f4.symlink_to(own)
pl = finder.delete_plan(mm, ROOT, "qwen3.5-4b")
check("delete: a link in the model folder is refused", not pl["ok"] and "never deletes" in pl["why"], pl)
d = finder.do_delete(mm, ROOT, "qwen3.5-4b")
check("delete: --yes on the link still refuses; the owner's file is untouched", not d["ok"] and own.exists()
      and f4.is_symlink(), d)
f4.unlink()
# a linked lamq folder (the model folder's lamq/ is a link to the owner's folder)
mine = W / "home" / "lamqstore"
(mine / "lamq-qwen3.5-4b-turbo4").mkdir(parents=True)
(mine / "lamq-qwen3.5-4b-turbo4" / ".complete").write_text("")
(mine / "lamq-qwen3.5-4b-turbo4" / "w.bin").write_bytes(b"x" * 100)
(mm.models_dir() / "lamq").symlink_to(mine)
pl = finder.delete_plan(mm, ROOT, "lamq-qwen3.5-4b-turbo4")
check("delete: a model reached through a linked folder is refused", not pl["ok"], pl)
(mm.models_dir() / "lamq").unlink()
lq = mm.models_dir() / "lamq" / "lamq-qwen3.5-4b-turbo4"
lq.mkdir(parents=True)
(lq / ".complete").write_text("")
(lq / "w.bin").write_bytes(b"y" * 4096)
(lq / "outside").symlink_to(own)
d = finder.do_delete(mm, ROOT, "lamq-qwen3.5-4b-turbo4")
check("delete: a LookAtMyQuant folder is removed; a link inside it is removed, its target kept",
      d.get("done") and d["bytes"] == 4096 and not lq.exists() and own.exists(), d)
# an imported model: forgotten, never deleted
ix = mm.index()
ix["models"]["mine"] = {"path": str(own), "format": "gguf", "source": "imported", "name": "Mine"}
mm.save_index(ix)
pl = finder.delete_plan(mm, ROOT, "mine")
check("delete: an imported model is only forgotten", pl["ok"] and pl["action"] == "forget" and pl["bytes"] == 0, pl)
d = finder.do_delete(mm, ROOT, "mine")
check("delete: forgetting keeps the owner's file", d.get("done") and own.exists() and "mine" not in
      mm.index()["models"], d)
check("delete: an unknown id is refused", not finder.delete_plan(mm, ROOT, "nope")["ok"])
ix = mm.index()
ix["models"]["old"] = {"path": str(own), "format": "gguf", "name": "Old layout"}     # no 'source' field
mm.save_index(ix)
pl = finder.delete_plan(mm, ROOT, "old")
check("delete: any entry added from the owner's files is forgotten, whatever its fields say", pl["action"] == "forget",
      pl)
other = mm.slotmod.state_base() / "otherorg" / "turtle"
other.mkdir(parents=True)
(other / "engine.json").write_text(json.dumps({"model": "qwen3.5-9b"}))
sparse(mm.models_dir() / c9["file"], 1 << 20)
pl = finder.delete_plan(mm, ROOT, "qwen3.5-9b")
check("delete: a model another (possibly stale) Turtle setup chose is a warning, not a refusal",
      pl["ok"] and "other Turtle setup" in pl.get("warning", ""), pl)
(other / "engine.json").unlink()
real_du = finder.shutil.disk_usage
finder.shutil.disk_usage = lambda p: real_du(p)._replace(free=1)       # free space hidden (snapshots, other writers)
d = finder.do_delete(mm, ROOT, "qwen3.5-9b")
finder.shutil.disk_usage = real_du
check("delete: freed size falls back to the file size when free space does not show it",
      d.get("done") and d["freed_bytes"] == 1 << 20, d)

# ---------------------------------------------------------------- unload
CHOICE.clear()
CHOICE.update(model="qwen3.5-4b", context=16384, port=18555, engine="llama.cpp")
u = finder.unload(mm, ROOT)
check("unload: nothing loaded is said, not an error", u["ok"] and u["stopped"] == [] and u["why"] == "no model loaded",
      u)
stopped = []
mm.holders = lambda root, ch: ([4242], [])
mm._stop_pids = lambda pids, root, ch, by="": stopped.extend(pids)
mm.proc.rss_kb = lambda p: 2048 * 1024
mm.proc.alive = lambda p: p not in stopped
u = finder.unload(mm, ROOT)
check("unload: stops only this turtle's engine and reports the memory freed", u["ok"] and u["stopped"] == [4242]
      and u["freed_mb"] == 2048 and stopped == [4242], u)
hb = mm.slotmod.state_dir(ROOT) / "heartbeat.json"
import time as _t  # noqa: E402
hb.write_text(json.dumps({"status": "working", "at": _t.strftime("%Y-%m-%dT%H:%M:%S", _t.gmtime()), "pid": os.getpid()}))
stopped.clear()
mm.proc.alive = lambda p: p == os.getpid() or p not in stopped
u = finder.unload(mm, ROOT)
check("unload: refused while a task is using the model (nothing stopped)", not u["ok"] and u.get("busy")
      and stopped == [], u)
hb.unlink()
CHOICE.update(engine="unsloth")
u = finder.unload(mm, ROOT)
check("unload: never stops another app's server (Unsloth Studio)", not u["ok"] and "Unsloth" in u["why"], u)

# ---------------------------------------------------------------- the app's contract (mac/Sources/TurtleCore/ModelFinder.swift)
machine(16384)
CHOICE.clear()
CHOICE.update(model="qwen3.5-4b", context=16384, port=18555, engine="llama.cpp")
f4b = sparse(mm.models_dir() / c4["file"], c4["size"])
r = finder.finder(mm, ROOT, with_advice=False)
need_row, need_badge = {"id", "name", "badge", "fit", "here", "in_use"}, {"key", "label", "initial", "tone"}
check("contract: every row has the keys the app must decode",
      all(need_row <= set(x) and need_badge <= set(x["badge"]) and "state" in x["fit"] and isinstance(x["here"], bool)
          for x in r["rows"] + [r["current"]]), [sorted(set(x)) for x in r["rows"][:1]])
check("contract: badge initial is one character, tone an int", all(len(x["badge"]["initial"]) == 1 and
                                                                   isinstance(x["badge"]["tone"], int) for x in r["rows"]))
check("contract: fit state is one of the four the app knows", all(x["fit"]["state"] in ("fits", "tight", "wont_fit",
                                                                                        "unknown") for x in r["rows"]))
check("contract: delete plan and unload reply carry ok and id", {"ok", "id"} <= set(finder.delete_plan(mm, ROOT, "x"))
      and "ok" in finder.unload(mm, ROOT))
f4b.unlink()

# ---------------------------------------------------------------- F11: a resumed LookAtMyQuant download is hashed
import hashlib  # noqa: E402
good = b"right content".ljust(64, b".")
bad = b"wrong content".ljust(64, b".")
pin = {"repo": "r/x", "revision": "abc", "files": [["w.safetensors", len(good),
                                                     "sha256:" + hashlib.sha256(good).hexdigest()]]}
mm.lamq.pinned = lambda mid: pin
dl = []
dest = W / "lamqf11"
dest.mkdir()
(dest / "w.safetensors").write_bytes(bad)          # right size, wrong content (left by an earlier run)
try:
    mm.lamq.get({"id": "x", "name": "X", "revision": "abc", "size": 64, "licence": "MIT"}, dest,
                lambda *a, **k: dl.append(a), say=lambda *a: None)
    refused = False
except SystemExit as e:
    refused = "sha256" in str(e)
check("F11: a right-size wrong-content file is refused before .complete and deleted",
      refused and not (dest / ".complete").exists() and not (dest / "w.safetensors").exists() and not dl)
(dest / "w.safetensors").write_bytes(good)
mm.lamq.get({"id": "x", "name": "X", "revision": "abc", "size": 64, "licence": "MIT"}, dest,
            lambda *a, **k: dl.append(a), say=lambda *a: None)
check("F11: the right file is accepted without a download", (dest / ".complete").exists() and not dl)

# ---------------------------------------------------------------- CLI
env = dict(os.environ, SEEDLING_DATA_HOME=str(W / "data2"), HOME=str(W / "home"))
p = subprocess.run([sys.executable, "-B", str(KIT / "core" / "model" / "model.py"), "finder", "--json"],
                   capture_output=True, text=True, env=env, cwd=str(W))
ok = p.returncode == 0
try:
    j = json.loads(p.stdout)
except ValueError:
    j, ok = {}, False
check("cli: organism model finder --json gives machine, rows, suggestion",
      ok and {"machine", "rows", "current", "suggestion", "advice"} <= set(j), p.stderr[-400:])
p = subprocess.run([sys.executable, "-B", str(KIT / "core" / "model" / "model.py"), "delete", "x"],
                   capture_output=True, text=True, env=dict(env, ORGANISM_TURN="1"), cwd=str(W))
check("cli: delete is the owner's (a member session is refused)", p.returncode != 0 and "owner" in p.stderr,
      p.stderr[-300:])

print(f"\n{passed} passed, {fails} failed")
sys.exit(1 if fails else 0)
