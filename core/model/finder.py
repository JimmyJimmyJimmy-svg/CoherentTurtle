#!/usr/bin/env python3
"""finder.py — the model finder, family badges and safe delete behind Settings > Model (0.1.7 M2).

  organism model finder [--search TEXT] [--fits] [--tag coding|small] [--json]
                          every model Turtle can get (its pinned catalog) and every model already on this Mac, each with
                          a family badge, size, quant, context and a fit badge for THIS Mac (fits / tight / won't fit,
                          with the reason; the same memory rule as recommend and use: found.fit_context); the model in
                          use; a suggestion ONLY when it would make the result better: no model, the model in use does
                          not fit, or a measured advisor gain (A3; never a fixed 'Download 9B' button)
  organism model unload [--json]
                          stop this turtle's model now (its memory goes back to your apps); the next job loads it again
  organism model delete <id> [--yes] [--json]
                          without --yes: what would happen (size freed, or why not); with --yes: do it. Deletes only
                          files Turtle downloaded into its own model folder; a model you imported is only forgotten
                          (your file stays); refuses the model this turtle uses and a model a running engine has loaded

Badges are our own (a coloured tile with the family's initial and its text name; lib/install/family_badges.json): no
brand logos without the brand's permission (plan 0.1.7 section 9b). Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
BADGES_FILE = KIT / "lib" / "install" / "family_badges.json"
CODING_RE = re.compile(r"coder|codestral|devstral|(^|[^a-z])code([^a-z]|$)", re.I)
SMALL_GB = 3.5                   # 'small' filter: a download this size or less (the 4B class; fits 8 GB Macs)
QUANT_RE = re.compile(r"(?<![A-Za-z0-9])((?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32|MXFP4))(?![A-Za-z0-9])", re.I)


# ------------------------------------------------------------------ badges
def _badges() -> dict:
    try:
        return json.loads(BADGES_FILE.read_text())
    except (OSError, ValueError):
        return {"families": [], "other": {"key": "other", "label": "Model", "initial": "·", "tone": -1}}


def badge(*names: str | None) -> dict:
    """{key, label, initial, tone, logo}: the first family whose pattern matches any of the names; else the neutral
    badge. Never fetches anything."""
    b = _badges()
    text = " ".join(n for n in names if n)
    for f in b.get("families", []):
        try:
            if re.search(f["match"], text, re.I):
                return {k: f.get(k) for k in ("key", "label", "initial", "tone", "logo")}
        except (re.error, KeyError):
            continue
    o = b.get("other") or {}
    return {"key": o.get("key", "other"), "label": o.get("label", "Model"), "initial": o.get("initial", "·"),
            "tone": o.get("tone", -1), "logo": o.get("logo")}


def quant(*names: str | None) -> str | None:
    for n in names:
        m = QUANT_RE.search(n or "")
        if m:
            return m.group(1).upper()
    return None


# ------------------------------------------------------------------ fit badge
def fit_badge(fit, size_bytes: int, kv1k: float | None, want: int | None, ram_mb: int,
              path: Path | None = None, expert_mb: float = 0) -> dict:
    """{state: fits|tight|wont_fit|unknown, context, why} for a GGUF text model on this machine. fits = it runs at the
    context small jobs need (16K, or its own smaller default); tight = only at a smaller context (Turtle then works in
    smaller steps); wont_fit = not even at 8K, or (0.1.8-test.4) below WORK_CTX on a Mac above SMALL_MAC_MB (context
    then says what it would get). fit = the found module (one rule for every caller)."""
    if not ram_mb:
        return {"state": "unknown", "context": None, "why": "this Mac's memory could not be read"}
    if path is not None and path.is_file():
        g = fit.gguf_fit(path, size_bytes, ram_mb, want)
        cx, note = (g.get("context") if g.get("ok") else None), (g.get("why") or "")
        if not cx:
            return {"state": "wont_fit", "context": None, "why": g.get("why") or "too big for this Mac"}
    else:
        cx, note = fit.fit_context(size_bytes / (1 << 20), kv1k, ram_mb, want, expert_mb), ""
        if not cx:
            need = fit.need_mb(size_bytes / (1 << 20), kv1k, fit.MIN_CTX)
            return {"state": "wont_fit", "context": None,
                    "why": f"needs about {need / 1024:.1f} GB of memory and this Mac has about "
                           f"{fit.model_budget_mb(ram_mb) / 1024:.1f} GB for models"}
    if fit.below_floor(cx, ram_mb):        # 0.1.8-test.4: not offered as the working model (owner: 32K minimum)
        return {"state": "wont_fit", "context": cx, "why": fit.floor_why(cx)}
    enough = min(fit.SMALL_CTX, int(want or fit.SMALL_CTX))
    if cx >= enough:
        return {"state": "fits", "context": cx, "why": note or f"fits this Mac at {cx // 1024}K of context"}
    return {"state": "tight", "context": cx,
            "why": note or f"fits only at {cx // 1024}K of context here: Turtle works in smaller steps (slower)"}


def lamq_badge(lamq, c: dict, ram_mb: int, apple: bool, fit=None) -> dict:
    f = lamq.fit(c.get("resident_mb") or 0, ram_mb, apple, c.get("streams", False))
    if not f["ok"]:
        return {"state": "wont_fit", "context": None, "why": f["why"]}
    if fit is not None and fit.below_floor(c.get("context"), ram_mb):
        return {"state": "wont_fit", "context": c.get("context"),
                "why": f"this build runs at {int(c.get('context')) // 1024}K of context; Turtle needs at least "
                       f"{fit.WORK_CTX // 1024}K to plan and work on this Mac. Choose another model"}
    if c.get("streams"):
        return {"state": "tight", "context": c.get("context"), "why": f["note"] or "part of it is read from the disk"}
    return {"state": "fits", "context": c.get("context"), "why": f"fits this Mac at {int(c.get('context') or 0) // 1024}K"
                                                                   " of context"}


def tags(name: str, size_bytes: int, extra: list | None = None) -> list[str]:
    t = list(extra or [])
    if "coding" not in t and CODING_RE.search(name or ""):
        t.append("coding")
    if "small" not in t and size_bytes and size_bytes <= SMALL_GB * (1 << 30):
        t.append("small")
    return t


# ------------------------------------------------------------------ rows
def rows(mm, ram_mb: int, apple: bool, ch: dict | None) -> list[dict]:
    """Catalog models + models already here (mm = the model module)."""
    fit, have = mm.fitmod, mm.present()
    cur = (ch or {}).get("model")
    out = []
    for c in mm.catalog():
        lam = c.get("format") == "lamq"
        e = have.get(c["id"])
        p = Path(e["path"]) if e and not lam else None
        fb = (lamq_badge(mm.lamq, c, ram_mb, apple, fit) if lam
              else fit_badge(fit, c["size"], c.get("kv_mb_per_1k"), c.get("context"), ram_mb, p,
                             c["size"] * float(c.get("expert_share") or 0) / (1 << 20)))
        out.append({"id": c["id"], "name": c["name"], "badge": badge(c["name"], c.get("file"), c.get("repo")),
                    "format": c["format"], "quant": quant(c.get("file"), c["name"]) if not lam else "LookAtMyQuant",
                    "size_gb": round(c["size"] / (1 << 30), 1), "context_max": c.get("context"),
                    "fit": fb, "here": e is not None, "in_use": c["id"] == cur, "source": "catalog",
                    "experimental": bool(c.get("experimental")), "tested": True, "licence": c.get("licence"),
                    "for": c.get("for"), "tags": tags(c["name"], c["size"], c.get("tags"))})
    for mid, e in have.items():
        if any(r["id"] == mid for r in out) or e.get("kind"):
            continue                     # catalog rows done; drafts/embeddings are never chat models (C4)
        p = Path(e.get("path", ""))
        size = 0
        if e.get("format") == "gguf" and p.is_file():
            size = sum(x.stat().st_size for x in fit.split_parts(p) if x.is_file())
            fb = fit_badge(fit, size, None, e.get("context") or fit.native_context(p), ram_mb, p)
        elif e.get("format") == "lamq":
            li = mm.lamq.info(p) or {}
            fb = lamq_badge(mm.lamq, {"resident_mb": li.get("resident_mb") or 0, "context": e.get("context")},
                            ram_mb, apple, fit) if li else {"state": "unknown", "context": None,
                                                       "why": "not a LookAtMyQuant folder this version can read"}
        else:
            why = mm.mlx_cannot_run(p) if p.is_dir() else "not found"
            fb = ({"state": "wont_fit", "context": None, "why": why} if why
                  else {"state": "unknown", "context": e.get("context"), "why": "runs here; memory not estimated"})
        name = e.get("name") or mid
        out.append({"id": mid, "name": name, "badge": badge(name, p.name), "format": e.get("format"),
                    "quant": quant(p.name, name), "size_gb": round(size / (1 << 30), 1) if size else None,
                    "context_max": e.get("context"), "fit": fb, "here": True, "in_use": mid == cur,
                    "source": "hub" if e.get("source") == "hub" else "imported", "experimental": False,
                    "tested": False, "licence": e.get("licence"), "account": (e.get("repo") or "").split("/")[0]
                    or None, "for": None, "tags": tags(name, size)})
    return out


def select(rs: list[dict], search: str | None = None, fits_only: bool = False, tag: str | None = None) -> list[dict]:
    q = (search or "").strip().lower()
    out = []
    for r in rs:
        if q and q not in " ".join(str(x) for x in (r["name"], r["id"], r["badge"]["label"], r.get("quant") or "",
                                                    r.get("for") or "")).lower():
            continue
        if fits_only and r["fit"]["state"] not in ("fits", "tight"):
            continue
        if tag and tag not in r["tags"]:
            continue
        out.append(r)
    order = {"fits": 0, "tight": 1, "unknown": 2, "wont_fit": 3}
    return sorted(out, key=lambda r: (not r["in_use"], not r["here"], r["badge"]["label"].lower(),
                                      order.get(r["fit"]["state"], 9), r.get("experimental"), r.get("size_gb") or 0))


def suggestion(mm, rs: list[dict], ch: dict | None, advice: dict | None) -> dict | None:
    """What to offer, only when it makes the result better (plan M2: no fixed download button):
    no model in use, the model in use does not fit this Mac, or the advisor measured a gain (A3)."""
    if advice and advice.get("advice") == "switch":
        w = (advice.get("command") or "").split()
        sid = w[3] if len(w) > 3 else None
        c = next((x for x in mm.catalog() if x["id"] == sid), None)
        row = next((x for x in rs if x["id"] == sid), None)
        here = bool(row and row["here"])
        return {"why": "advisor", "text": advice.get("text"), "command": advice.get("command"), "id": sid,
                "name": (row or {}).get("name"), "here": here,
                "download_gb": round(c["size"] / (1 << 30), 1) if c and not here else None}
    cur = next((r for r in rs if r["in_use"]), None)
    if cur and cur["fit"]["state"] != "wont_fit":
        return None
    if not cur and (ch or {}).get("engine") == "unsloth":
        return None                      # Unsloth Studio serves it: its model is the owner's choice elsewhere
    r = mm.recommend()
    if not r.get("fits"):
        return None
    m = r["model"]
    if cur and cur["id"] == m["id"]:
        return None
    reason = "no_model" if not cur else "does_not_fit"
    text = (f"{m['name']} fits this Mac at {int(r['context']) // 1024}K of context."
            + (" Turtle has no model yet." if reason == "no_model" else
               f" The model in use does not fit this Mac: {cur['fit']['why']}."))
    return {"why": reason, "id": m["id"], "name": m["name"], "context": r["context"], "text": text,
            "command": f"organism model use {m['id']} --context {r['context']}",
            "download_gb": round(m["size"] / (1 << 30), 1), "here": m["id"] in mm.present()}


def finder(mm, root: Path | None, search: str | None = None, fits_only: bool = False, tag: str | None = None,
           with_advice: bool = True) -> dict:
    r = mm.recommend()
    ram, apple = int(r.get("total_mb") or 0), bool(r.get("apple_silicon"))
    ch = mm.choice(root) if root else None
    rs = rows(mm, ram, apple, ch)
    adv = None
    if root and with_advice:
        try:
            import advice as advmod
            adv = advmod.for_root(root, ram_mb=ram)
        except Exception as e:       # noqa: BLE001  (the finder works without the advisor; said, not hidden)
            adv = {"advice": "none", "text": None, "facts": [], "error": str(e)[:200]}
    hub_notes: list = []
    try:          # 0.1.8-test.4: one picker. Models from trusted Hugging Face accounts (kept list; the app refreshes
        import hub as hubmod      # it with `organism model hub --refresh` when the picker opens): one quant per model
        hrows, hub_notes = hubmod.rows(mm, ram)
        here_ids = {r["id"] for r in rs}
        for h in hrows:
            if h["id"] in here_ids:
                continue                  # downloaded already: listed as a model on this Mac
            cid = h.get("catalog_id")
            crow = next((r for r in rs if r["id"] == cid), None) if cid else None
            if crow is not None and (crow["here"] or crow["in_use"]):
                continue                  # the tested catalog copy is here: it stays the one shown
            if crow is not None:
                rs.remove(crow)           # the per-Mac quant replaces the fixed catalog file in the list
            rs.append(h)
    except Exception as e:    # noqa: BLE001  (the picker works without the Hugging Face list; said, not hidden)
        hub_notes = [f"the Hugging Face list could not be read: {str(e)[:160]}"]
    cur = next((x for x in rs if x["in_use"]), None)
    if cur is None and ch and ch.get("engine") == "unsloth":
        cur = {"id": ch.get("model"), "name": ch.get("api_model") or "Unsloth Studio", "badge": badge(
            ch.get("api_model"), ch.get("path")), "format": "server", "fit": {"state": "unknown", "context": None,
            "why": "served by Unsloth Studio"}, "in_use": True, "here": True, "source": "server"}
    if cur is not None:
        cur = dict(cur, context=(ch or {}).get("context"),
                   loaded=bool(root and ch and ch.get("port") and mm.holders(root, ch)[0]),
                   context_guard=mm.guard_state(root, ch) if root and ch and ch.get("engine") != "unsloth" else None)
    return {"machine": {"total_mb": ram, "budget_mb": mm.fitmod.model_budget_mb(ram) if ram else None,
                        "apple_silicon": apple},
            "current": cur, "rows": select(rs, search, fits_only, tag), "count_all": len(rs),
            "advice": adv, "suggestion": suggestion(mm, rs, ch, adv), "hub_notes": hub_notes,
            "work_context": mm.fitmod.WORK_CTX}


# ------------------------------------------------------------------ delete
def _tree_bytes(d: Path) -> int:
    n = 0
    for dp, dns, fns in os.walk(d, followlinks=False):
        for f in fns:
            try:
                st = os.lstat(os.path.join(dp, f))
                n += st.st_size if not os.path.islink(os.path.join(dp, f)) else 0
            except OSError:
                pass
    return n


def _inside(p: Path, base: Path) -> bool:
    """p is a real (not linked) entry strictly inside base, with no linked folder on the way."""
    try:
        rel = p.relative_to(base)
    except ValueError:
        return False
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return False
    try:
        return p.resolve().is_relative_to(base.resolve()) and p.resolve() != base.resolve()
    except OSError:
        return False


def chosen_elsewhere(mm, root: Path | None, mid: str) -> int:
    """How many OTHER organisms of this user have chosen model mid (their engine.json in the turtle state folder):
    the model folder is shared by every Turtle setup on this Mac."""
    import slot as slotmod
    mine = None
    if root:
        try:
            mine = mm.choice_path(root).resolve()
        except OSError:
            mine = None
    n = 0
    for f in slotmod.state_base().glob("*/turtle/engine.json"):
        try:
            if mine and f.resolve() == mine:
                continue
            if json.loads(f.read_text()).get("model") == mid:
                n += 1
        except (OSError, ValueError, AttributeError):
            continue
    return n


def delete_plan(mm, root: Path | None, mid: str) -> dict:
    """{ok, action: delete|forget, id, name, path, bytes, why}. Nothing is changed."""
    have = mm.present()
    e = have.get(mid)
    if not e:
        return {"ok": False, "id": mid, "action": None, "bytes": 0, "why": f"no model '{mid}' on this Mac"}
    out = {"ok": True, "id": mid, "name": e.get("name") or mid, "path": e.get("path"), "bytes": 0}
    ch = mm.choice(root) if root else None
    if ch and ch.get("model") == mid:
        return dict(out, ok=False, action=None, why="this is the model your turtle uses: choose another model first")
    # other setups' choices outlive them (Start Fresh, moved folders), so they warn, never block
    others = chosen_elsewhere(mm, root, mid)
    if others:
        out["warning"] = (f"{others} other Turtle setup{'s' if others > 1 else ''} on this Mac chose this model; "
                          "if one still uses it, it downloads it again")
    p = Path(e.get("path") or "")
    for eng in mm.turtle_engines():
        mp = eng.get("model_path")
        if mp and (mm._same_file(mp, str(p)) or (p.is_dir() and _inside(Path(mp), p))):
            return dict(out, ok=False, action=None, why="a running Turtle engine has this model loaded: unload it first")
    ie = mm.index().get("models", {}).get(mid) or {}
    if ie.get("source") == "hub" and ie.get("dir"):
        # 0.1.8-test.4: a quant Turtle downloaded from Hugging Face: its own folder (all parts) inside the model folder
        d = Path(ie["dir"])
        if not _inside(d, mm.models_dir()) or d.is_symlink() or not d.is_dir():
            return dict(out, ok=False, action=None, why="its folder is not inside Turtle's model folder: Turtle never "
                                                        "deletes it")
        size = _tree_bytes(d)
        return dict(out, action="delete", path=str(d), bytes=size, why=f"frees {size / (1 << 30):.1f} GB")
    if mid in mm.index().get("models", {}) and not any(c["id"] == mid for c in mm.catalog()):
        # anything added from the owner's own files (whatever its entry says) is forgotten, never deleted
        return dict(out, action="forget", why="a model you added from your own files: Turtle forgets it; your file "
                                              "stays where it is")
    base = mm.models_dir()
    if not _inside(p, base) or p.is_symlink():
        return dict(out, ok=False, action=None,
                    why="not a file Turtle downloaded into its own model folder: Turtle never deletes it")
    size = _tree_bytes(p) if p.is_dir() else p.lstat().st_size
    part = p.with_name(p.name + ".part")
    if part.is_file() and not part.is_symlink():
        size += part.lstat().st_size
    return dict(out, action="delete", bytes=size, why=f"frees {size / (1 << 30):.1f} GB")


def do_delete(mm, root: Path | None, mid: str) -> dict:
    pl = delete_plan(mm, root, mid)
    if not pl["ok"]:
        return pl
    if pl["action"] == "forget":
        ix = mm.index()
        ix["models"].pop(mid, None)
        mm.save_index(ix)
    elif (mm.index().get("models", {}).get(mid) or {}).get("source") == "hub":
        free0 = shutil.disk_usage(mm.models_dir()).free
        shutil.rmtree(pl["path"])
        ix = mm.index()
        ix["models"].pop(mid, None)
        mm.save_index(ix)
        measured = shutil.disk_usage(mm.models_dir()).free - free0
        pl["freed_bytes"] = measured if measured > 0 else pl["bytes"]
    else:
        p = Path(pl["path"])
        free0 = shutil.disk_usage(mm.models_dir()).free
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
        part = p.with_name(p.name + ".part")
        if part.is_file() and not part.is_symlink():
            part.unlink()
        measured = shutil.disk_usage(mm.models_dir()).free - free0
        pl["freed_bytes"] = measured if measured > 0 else pl["bytes"]   # snapshots/other writers can hide the change
    if root:                             # a helper model in the roster goes with its file
        r = mm.roster(root)
        if any(x.get("id") == mid for x in r.get("models", [])):
            r["models"] = [x for x in r["models"] if x.get("id") != mid]
            mm.save_roster(root, r)
            pl["roster_removed"] = True
    pl["done"] = True
    return pl


# ------------------------------------------------------------------ unload
def unload(mm, root: Path) -> dict:
    ch = mm.choice(root) or {}
    if ch.get("engine") == "unsloth":
        return {"ok": False, "stopped": [], "freed_mb": 0,
                "why": "Unsloth Studio runs this model; unload it there (Turtle never stops another app's server)"}
    if not ch.get("port"):
        return {"ok": True, "stopped": [], "freed_mb": 0, "why": "no model loaded"}
    ours, _ = mm.holders(root, ch)
    if not ours:
        return {"ok": True, "stopped": [], "freed_mb": 0, "why": "no model loaded"}
    if mm._turn_running(mm.slotmod.state_dir(root) / "engine.key"):    # its heartbeat sits next to the key
        return {"ok": False, "stopped": [], "freed_mb": 0, "busy": True,
                "why": "Turtle is working on a task with it; unload when the task ends"}
    kb = sum(int(mm.proc.rss_kb(p) or 0) for p in ours)
    mm._stop_pids(ours, root, ch, by="organism model unload")
    left = [p for p in ours if mm.proc.alive(p)]
    return {"ok": not left, "stopped": [p for p in ours if p not in left], "freed_mb": kb // 1024,
            "why": "" if not left else "the engine did not stop"}


# ------------------------------------------------------------------ CLI
def cli(mm, cmd: str, root: Path | None, a: list[str], as_json: bool) -> int:
    if cmd == "finder":
        search = tag = None
        try:
            if "--search" in a:
                search = a[a.index("--search") + 1]
            if "--tag" in a:
                tag = a[a.index("--tag") + 1]
        except IndexError:
            raise SystemExit("usage: organism model finder [--search TEXT] [--fits] [--tag coding|small] [--json]")
        r = finder(mm, root, search, "--fits" in a, tag)
        if as_json:
            print(json.dumps(r, indent=1))
            return 0
        if r["current"]:
            c = r["current"]
            print(f"in use: {c['name']} ({c['fit']['why']})")
        for x in r["rows"]:
            mark = {"fits": "fits", "tight": "tight", "wont_fit": "won't fit", "unknown": "?"}[x["fit"]["state"]]
            print(f"  [{x['badge']['initial']} {x['badge']['label']}] {x['name']}  {x.get('size_gb') or '?'} GB  "
                  f"{mark}{'  (here)' if x['here'] else ''}{'  (not tested by Turtle)' if not x['tested'] else ''}")
        if r["suggestion"]:
            print(f"suggested: {r['suggestion']['text']}\n  {r['suggestion']['command']}")
        return 0
    mm.owner_only(cmd)
    if root is None:
        raise SystemExit("not inside an organism (cd into it, or --org DIR)")
    if cmd == "unload":
        r = unload(mm, root)
        print(json.dumps(r, indent=1) if as_json else
              (f"model: unloaded ({r['freed_mb']} MB back to your apps); the next job loads it again" if r["stopped"]
               else f"model: {r['why']}"))
        return 0 if r["ok"] else 1
    if cmd == "delete":
        ids = [x for x in a if not x.startswith("--")]
        if len(ids) != 1:
            raise SystemExit("usage: organism model delete <id> [--yes] [--json]")
        r = do_delete(mm, root, ids[0]) if "--yes" in a else delete_plan(mm, root, ids[0])
        if as_json:
            print(json.dumps(r, indent=1))
        elif not r["ok"]:
            print(f"model: not deleted: {r['why']}")
        elif r.get("done"):
            print(f"model: {'forgot' if r['action'] == 'forget' else 'deleted'} {r['id']}"
                  + (f" ({r.get('freed_bytes', r['bytes']) / (1 << 30):.1f} GB freed)" if r["action"] == "delete" else
                     " (your file was not touched)"))
        else:
            print(f"model: {r['action']} {r['id']}: {r['why']} (run again with --yes)")
        return 0 if r["ok"] else 1
    raise SystemExit(f"unknown: organism model {cmd}")
