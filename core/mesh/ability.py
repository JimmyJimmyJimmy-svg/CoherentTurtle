#!/usr/bin/env python3
"""organism mesh ability: the opt-in ability card and the turtle recommendation for project parts (Turtle 0.1.7 M4).

The card says what this turtle can do, in four coarse fields: model size class (small / medium / large), how much it
can read at once (a context bucket: 8K, 16K, 32K ...), which tools it can use (browser, pictures) and, only on a second
separate yes, whether it is free or busy. Never files, the machine's name or anything about the work (privacy review
2026-12-21, conditions C1-C3). mesh.py holds the consent, signs, sends, receives and withdraws the
card; this module only works out the local facts (it may start `organism` to read them, which mesh.py never does) and
the recommendation rule.

Recommendation rule (plan 0.1.7 section 6), per part:
  1. candidates: you, plus linked turtles whose card is current; a part that needs a tool (browser, pictures) only goes
     to a turtle that has it;
  2. a turtle whose earlier parts were rejected by you or refused by your turtle (2 more failures than successes,
     counted on THIS Mac only) is not suggested: a card is a claim, it never raises trust (C1);
  3. your turtle keeps a part it has the tools and the room for (the part's measured size within one session's working
     room on its context); otherwise, among the rest: one with room for the part before one without; a free turtle
     before a busy one; then the most room (best result: fewer splits); ties go to you, then to the turtle with fewer
     parts so far;
  4. nobody qualifies: you, with the reason in plain words (e.g. turn the browser on), never a silent failure.
Only you decide: the result is a suggestion shown before Confirm.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(KIT / "lib")]
import mesh as M  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)

START = 2700                  # a session's own start when nothing was measured (plan_gate.room's default)
PART_SHARE = 0.60             # one session's working room up to its wrap mark (plan_gate.PART_SHARE)
MARK_DOWN = 2                 # failures minus successes at which a turtle is no longer suggested (C1)
TOOL_NAMES = {"browser": "a browser", "image": "pictures", "video": "video"}
MISSING = {"browser": "browser", "image": "pictures", "video": "video"}
MODEL_RANK = {"unknown": 0, "small": 1, "medium": 2, "large": 3}
SIZE_NAMES = {"small": "small model", "medium": "medium model", "large": "large model", "unknown": "model size unknown"}


# ---------------------------------------------------------------- local facts

def size_class(name: str, size_bytes: int | None = None) -> str:
    """Model size class from the parameter count in its name (e.g. 'Qwen3.5 9B', '35B-A3B' = 35B total), else from
    the file size (4-bit files: about 0.6 GB per billion parameters)."""
    m = re.search(r"(?<![0-9.])(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", name or "")
    if m:
        b = float(m.group(1))
    elif size_bytes:
        b = size_bytes / 0.6e9
    else:
        return "unknown"
    return "small" if b <= 5 else "medium" if b <= 15 else "large"


def ctx_bucket(n) -> int:
    """The largest card bucket at or below the context (0 = not known)."""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return 0
    return max([b for b in M.CARD_WINDOWS if b <= n] or [0])


def _organism(*args: str, timeout: float = 30) -> dict | None:
    try:
        r = subprocess.run([*launch.organism(KIT), *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def local_facts(root: Path | None = None) -> dict:
    """{model, ctx, tools, busy} for this turtle, read from its model choice, its capabilities and its live state."""
    import organism_common as oc
    root = root or oc.org_root()
    model, ctx = "unknown", 0
    try:
        sys.path.insert(0, str(KIT / "core" / "model"))
        import model as mm                       # the engine choice: which model, started with which context
        ch = mm.choice(root) or {}
        size = None
        try:
            size = Path(ch["path"]).stat().st_size if ch.get("path") else None
        except OSError:
            pass
        model = size_class(str(ch.get("model") or "") + " " + Path(str(ch.get("path") or "")).name, size) \
            if ch else "unknown"
        ctx = ctx_bucket(ch.get("context"))
    except Exception:  # noqa: BLE001  (no local model: the card says unknown)
        pass
    tools = []
    caps = _organism("turtle", "capabilities", "--json") or {}
    for r in caps.get("capabilities", []):
        if r.get("on") and r.get("status") == "works" and r.get("id") in ("browser", "pictures"):
            tools.append("image" if r["id"] == "pictures" else "browser")
    live = _organism("turtle", "live", timeout=20) or {}
    return {"model": model, "ctx": ctx, "tools": sorted(tools), "busy": bool(live.get("running")),
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def refresh(st, facts: dict | None = None) -> dict:
    """Write the local facts where mesh.py reads them (mesh home/ability.json). Facts only; nothing is sent here."""
    f = facts if facts is not None else local_facts()
    M._write(st.root / "ability.json", f, private=True)
    return f


# ---------------------------------------------------------------- outcomes (C1: a card never raises trust)

def outcomes_path(proj_home: Path) -> Path:
    return proj_home / "part_outcomes.jsonl"


def marks(proj_home: Path) -> dict:
    """{link id: {"ok": n, "fail": n}} for parts a draft gave to a linked turtle: project.py records each delivery of a
    part that was accepted, rejected, or refused on its mechanical checks (pid, part, ok); the draft that made the
    project says which linked turtle the part was sent to."""
    to: dict = {}
    first: dict = {}             # (pid, part) -> the member that first owned the part after our invitation
    for f in sorted((proj_home / "drafts").glob("*.json")) if (proj_home / "drafts").is_dir() else []:
        try:
            d = json.loads(f.read_text())
            for part, lid in (d.get("sent_to") or {}).items():
                to[(d["project"], part)] = lid
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    out: dict = {}
    try:
        lines = outcomes_path(proj_home).read_text(errors="replace").splitlines()
    except OSError:
        return out
    rows = []
    for ln in lines[-4000:]:
        try:
            r = json.loads(ln)
            key = (r["pid"], r["part"])
        except (ValueError, KeyError, TypeError):
            continue
        if "owner" in r:
            first.setdefault(key, r["owner"])
        elif "ok" in r:
            rows.append((key, r))
    for key, r in rows:
        lid = to.get(key)
        # counted only for the member who took the part from the invitation sent to that turtle: a later owner of
        # the same part (after a removal and a new invite) is somebody else
        if not first.get(key) or r.get("fid") != first[key]:
            continue
        ok = bool(r["ok"])
        if not isinstance(lid, str) or lid == "you":
            continue
        m = out.setdefault(lid, {"ok": 0, "fail": 0})
        m["ok" if ok else "fail"] += 1
    return out


def marked_down(m: dict | None) -> bool:
    return bool(m) and m["fail"] - m["ok"] >= MARK_DOWN


# ---------------------------------------------------------------- the recommendation rule

def part_room(ctx: int, start: int = START) -> int:
    """One session's working room on a turtle with this context (0 = unknown context: no room is assumed)."""
    return int(max(0, int(ctx or 0) - start) * PART_SHARE)


def recommend(parts: list[dict], me: dict, contacts: list[dict], mk: dict | None = None) -> list[dict]:
    """parts: [{name, needs: [...], size: {tokens, single_file}}]; me: {ctx, tools, room?}; contacts: [{id, name, ctx,
    tools, avail, model}]. Returns, per part, {to, name, why, choices: [{to, name, fits, has_tools, room, why}]}."""
    mk = mk or {}
    me_c = {"id": "you", "name": "You", "ctx": me.get("ctx", 0), "tools": list(me.get("tools") or []),
            "avail": "", "room": me.get("room") if me.get("room") is not None else part_room(me.get("ctx", 0))}
    me_c["model"] = me.get("model", "unknown")
    cands = [me_c] + [dict(c, room=part_room(c.get("ctx", 0))) for c in contacts]
    load: dict = {}
    out = []
    for p in parts:
        needs = [n for n in (p.get("needs") or []) if n in TOOL_NAMES]
        tokens = int((p.get("size") or {}).get("tokens") or 0)
        single = bool((p.get("size") or {}).get("single_file"))
        choices = []
        for c in cands:
            has = all(n in c["tools"] for n in needs)
            fits = (c["room"] > 0 and (tokens <= c["room"] or single)) or (c["id"] == "you" and not c["ctx"])
            down = c["id"] != "you" and marked_down(mk.get(c["id"]))
            why = []
            if not has:
                why.append("no " + " or ".join(MISSING[n] for n in needs if n not in c["tools"]))
            if down:
                why.append("parts it took earlier were rejected or refused here")
            if not fits:
                why.append("how much it can read at once is not known" if not c["room"] else
                           "the part is bigger than it can read at once (it would work in smaller steps)")
            choices.append({"to": c["id"], "name": c["name"], "fits": fits, "has_tools": has, "room": c["room"],
                            "model": MODEL_RANK.get(c.get("model", "unknown"), 0),
                            "busy": c.get("avail") == "busy", "marked_down": down, "why": "; ".join(why)})
        ok = [ch for ch in choices if ch["has_tools"] and not ch["marked_down"]]
        mine = next(ch for ch in choices if ch["to"] == "you")
        if mine in ok and mine["fits"]:
            best = mine                  # your turtle can do it well: it stays with you (ties go to you)
            why = "your turtle has room for it" + \
                (" and has " + " and ".join(TOOL_NAMES[n] for n in needs) if needs else "")
        elif ok:
            # with room: free before busy, then the most room, then the bigger model (better results); with no room
            # anywhere: the most room first (fewer, bigger steps), busy or not
            best = max(ok, key=lambda ch: (ch["fits"], (not ch["busy"]) if ch["fits"] else 0, ch["room"],
                                           ch["model"], ch["to"] == "you", -load.get(ch["to"], 0), ch["name"]))
            if best["to"] == "you":
                why = "your turtle has room for it" if best["fits"] else \
                    "it is bigger than any turtle reads at once; yours works on it in smaller steps"
                if needs:
                    why += " and has " + " and ".join(TOOL_NAMES[n] for n in needs)
            else:
                bits = []
                if needs:
                    bits.append("it has " + " and ".join(TOOL_NAMES[n] for n in needs))
                if best["room"] > next((c["room"] for c in choices if c["to"] == "you"), 0):
                    bits.append("it can read more at once than yours")
                why = (", ".join(bits) or "it has room for it") + \
                    ("" if best["fits"] else "; it works on it in smaller steps")
        else:
            best = next(ch for ch in choices if ch["to"] == "you")
            missing = " and ".join(TOOL_NAMES[n] for n in needs if n not in me_c["tools"])
            why = (f"needs {missing}: none of your linked turtles shares that; turn it on for your turtle in "
                   "Settings > What Turtle can do, or link with a turtle that has it") if missing else \
                "no other turtle qualifies"
        load[best["to"]] = load.get(best["to"], 0) + 1
        out.append({"part": p.get("name"), "to": best["to"], "name": best["name"], "why": why, "choices": choices})
    return out


def contacts_from_status(status: dict) -> list[dict]:
    """Linked turtles with a current card (mesh status JSON); contact cards and paused links are never suggested."""
    out = []
    for l in status.get("links", []):
        c = l.get("card")
        if not c or l.get("state") != "live" or l.get("contact_only"):
            continue
        out.append({"id": l["id"], "name": l.get("name") or l["id"], "ctx": c.get("ctx", 0),
                    "tools": c.get("tools", []), "avail": c.get("avail", ""), "model": c.get("model", "unknown")})
    return out


def card_words(c: dict | None) -> str:
    """The card in plain words (the 'see exactly what is shared' line)."""
    if not c:
        return "Nothing yet (Turtle has not read this Mac's model and tools)."
    bits = [SIZE_NAMES.get(c.get("model"), "model size unknown"),
            f"reads about {c['ctx'] // 1024}K at once" if c.get("ctx") else "how much it reads at once is not known"]
    tools = [TOOL_NAMES[t] for t in c.get("tools", []) if t in TOOL_NAMES]
    bits.append("can use " + " and ".join(tools) if tools else "no browser or pictures")
    if c.get("avail"):
        bits.append(c["avail"])
    return ", ".join(bits)


# ---------------------------------------------------------------- CLI

def main(argv) -> int:
    sub, args = (argv[0] if argv else "show"), argv[1:]
    as_json = "--json" in args
    try:
        with M.Store(M.home()) as st:
            if sub == "show":
                out = M.cmd_ability_show(st) if st.consent.get("on") else \
                    {"on": False, "version": M.ABILITY_VERSION, "lines": M.ABILITY_LINES,
                     "presence_line": M.PRESENCE_LINE, "presence": False, "card": None, "would_send": None,
                     "shared_with": [], "mesh_off": True}
            elif sub == "refresh":
                M.need_on(st)
                refresh(st)
                out = M.cmd_ability_show(st)
            elif sub == "on":
                M.need_on(st)
                if not (st.root / "ability.json").exists():
                    refresh(st)
                out = M.cmd_ability_set(st, True, M.arg(args, "--agree", ""),
                                        True if "--presence" in args else None)
            elif sub == "off":
                out = M.cmd_ability_set(st, False)
            elif sub == "presence":
                v = args[0] if args else ""
                if v not in ("on", "off"):
                    raise M.Refused("presence on | presence off")
                if v == "on":
                    refresh(st)
                out = M.cmd_ability_set(st, False, presence=v == "on") if not M.ability_on(st) else \
                    M.cmd_ability_set(st, True, M.ABILITY_VERSION, presence=v == "on")
            else:
                raise M.Refused("ability show | on --agree VERSION [--presence] | off | presence on|off | refresh")
            if isinstance(out, dict):
                out["words"] = card_words(out.get("would_send"))
    except Exception as e:  # noqa: BLE001  (one sentence, never a traceback)
        if os.environ.get("MESH_DEBUG") == "1":
            raise
        msg = e.args[0] if isinstance(e, M.Refused) and e.args else f"something went wrong ({type(e).__name__})"
        print(f"mesh: {msg}", file=sys.stderr)
        return 2
    print(json.dumps(out) if as_json else json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
