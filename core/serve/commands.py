#!/usr/bin/env python3
"""commands.py — the one command registry (SW-7). Every verb is defined once here: name, risk tier, parameters,
what it runs. The CLI (`organism call <verb>`), the HTTP API (`organism serve`) and the MCP tools (`organism mcp`,
POST /mcp) are generated from this table, so a new verb appears on all three at once.

  organism call --list [--json]               every verb with its tier
  organism call <verb> [--param value ...]    run one verb (list params repeat: --cite a --cite b; booleans: --flag)

Tiers (enforced here, not in any prompt; SW-11):
  READ        no change to the organism; any token scope.
  ACT         a routine change (water, wall, urgent, surprise, ack). Owner: runs. Agent (MCP): becomes a proposed
              action the owner confirms, unless the owner turned on autopilot for ACT (off by default).
  HEAVY       stop, speciate, patch apply. Owner: runs. Agent: always a proposed action, never autopilot.
  OWNER_ONLY  decide, confirm/reject proposed actions, autopilot setting. Owner token or the owner's own shell only.
              Never an MCP tool.
Changes run the same `organism` command a person would type (subprocess), with ORGANISM_VIA / ORGANISM_ACTOR set so
the walls, history and events record who did it and through what.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry"), str(KIT / "core" / "pillars"), str(HERE),
                str(KIT / "core" / "turtle")]
import organism_common as oc  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
import organism_events as events  # noqa: E402
import organism_secrets as secrets_  # noqa: E402

READ, ACT, HEAVY, OWNER_ONLY = "READ", "ACT", "HEAVY", "OWNER_ONLY"
TIERS = (READ, ACT, HEAVY, OWNER_ONLY)
MEMBER_RX = r"^[a-z][a-z0-9-]{0,23}$"
TS_RX = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$"
TEXT_MAX = 20_000
ACTION_TTL_H = 24


class CommandError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def P(name, typ="string", required=False, help="", enum=None, default=None, pattern=None, maxlen=None, items="string"):
    return {"name": name, "type": typ, "required": required, "help": help, "enum": enum, "default": default,
            "pattern": pattern, "maxLength": maxlen, "items": items}


MEMBER = P("member", required=True, help="member id", pattern=MEMBER_RX)
WALL_PATH = P("path", required=True, help="wall file relative to the organism, e.g. walls/a-to-b/<file>.json",
              pattern=r"^walls/[a-z0-9-]+-to-[a-z0-9-]+/[^/]+\.json$")


# ------------------------------------------------------------------ READ handlers (in-process; no side effects)
def _index(ctx):
    return ctx.get("index")


def _snapshot(root, a, ctx):
    ix = _index(ctx)
    if ix is not None:
        return ix.snapshot()
    import snapshot
    last = events.tail(root, 1)
    return snapshot.organism_snapshot(root, last_event_id=last[-1]["id"] if last else None)


def _walls(root, ctx):
    ix = _index(ctx)
    if ix is not None:
        return ix.walls()
    import snapshot
    return snapshot.scan_walls(root)


def _surprises(root, ctx):
    ix = _index(ctx)
    if ix is not None:
        return ix.surprises()
    import snapshot
    return snapshot.scan_surprises(root)


def _member_status(root, a, ctx):
    import reg
    import sessions
    import snapshot
    r = reg.load(root)
    m = reg.get(r, a["member"])
    if m is None:
        raise CommandError(f"no member '{a['member']}'", 404)
    return snapshot.member_view(root, m, r, sessions.alive_readonly(root), _walls(root, ctx), _surprises(root, ctx),
                                snapshot.last_usage(root), detail=True)


def _timeline(root, a, ctx):
    since = a.get("since")
    limit = _limit(a)
    if since is None:
        evs = events.tail(root, limit if not a.get("kind") else 5000)
    else:
        evs, _ = events.read(root, since=int(since), limit=limit if not a.get("kind") else 100000)
    if a.get("kind"):
        evs = [e for e in evs if e.get("kind") == a["kind"]][-limit:] if since is None else \
              [e for e in evs if e.get("kind") == a["kind"]][:limit]
    if a.get("member"):
        evs = [e for e in evs if a["member"] in (e.get("member"), e.get("source"), e.get("target"), e.get("by"))]
    out = {"events": evs, "last_id": evs[-1]["id"] if evs else since}
    if since is not None and since >= 0:
        try:
            if since >= events.journal_path(root).stat().st_size:
                out["reset"] = True      # an id from a replaced journal: start over with since=-1
        except OSError:
            pass
    return out


def _limit(a) -> int:
    n = a.get("limit")
    if n is None:
        return 200
    if not 1 <= n <= 2000:
        raise CommandError("limit must be between 1 and 2000")
    return n


def _list_walls(root, a, ctx):
    rows = _walls(root, ctx)
    for k, f in (("to", "target"), ("from", "source"), ("status", "status"), ("type", "type")):
        if a.get(k):
            rows = [r for r in rows if r.get(f) == a[k]]
    rows = sorted(rows, key=lambda r: r.get("created_at") or "", reverse=True)
    lim = _limit(a)
    return {"walls": [{k: v for k, v in r.items() if k != "mtime"} for r in rows[:lim]], "total": len(rows)}


def _safe_rel(root: Path, rel: str, prefix: str) -> Path:
    if not rel or rel.startswith("/") or ".." in rel.split("/") or "\x00" in rel or not rel.startswith(prefix):
        raise CommandError(f"path must start with {prefix} and stay inside the organism")
    p = (root / rel)
    try:
        p.resolve().relative_to((root / prefix.split("/")[0]).resolve())
    except ValueError:
        raise CommandError("path leaves its channel")
    if not p.is_file():
        raise CommandError(f"{rel} not found", 404)
    return p


def _read_wall(root, a, ctx):
    p = _safe_rel(root, a["path"], "walls/")
    try:
        return {"path": a["path"], "wall": json.loads(p.read_text())}
    except ValueError:
        return {"path": a["path"], "wall": None, "malformed": True, "text": p.read_text(errors="replace")[:20000]}


def _pending(root, a, ctx):
    import snapshot
    rows = snapshot._pending_from_rows(_walls(root, ctx))
    return {"decisions": [r for r in rows if r["lane"] == "decision"], "fyi": [r for r in rows if r["lane"] == "fyi"]}


def _member_file(root, member, name, limit=100_000):
    import reg
    r = reg.load(root)
    m = reg.get(r, member)
    if m is None:
        raise CommandError(f"no member '{member}'", 404)
    p = reg.member_dir(root, m) / name
    try:
        t = p.read_text(errors="replace")
    except OSError:
        return {"member": member, "file": name, "text": None}
    return {"member": member, "file": name, "text": t[:limit], "truncated": len(t) > limit}


def _log_summary(root, a, ctx):
    import snapshot
    return snapshot.log_summary(root, a["member"])


def _member_sessions(root, a, ctx):
    import snapshot
    import reg
    if reg.get(reg.load(root), a["member"]) is None:
        raise CommandError(f"no member '{a['member']}'", 404)
    return snapshot.member_sessions(root, a["member"])


def _list_artifacts(root, a, ctx):
    import artifacts
    try:
        return {"member": a["member"], "artifacts": artifacts.list_artifacts(root, a["member"])}
    except artifacts.ArtifactError as e:
        raise CommandError(str(e), 404)


def _read_artifact(root, a, ctx):
    import artifacts
    try:
        return artifacts.read_artifact(root, a["member"], a["path"])
    except artifacts.ArtifactError as e:
        raise CommandError(str(e), 403 if "not one of" in str(e) or "can't be shown" in str(e) else 404)


def _list_surprises(root, a, ctx):
    rows = _surprises(root, ctx)
    if a.get("status"):
        rows = [r for r in rows if r.get("status") == a["status"]]
    elif not a.get("all"):
        rows = [r for r in rows if r.get("status") in ("REPORTED", "ACKNOWLEDGED", "DEFERRED")]
    order = {"critical": 0, "elevated": 1, "routine": 2}
    return {"surprises": sorted(rows, key=lambda r: (order.get(r.get("urgency"), 3), r.get("created_at") or ""))}


def _list_patches(root, a, ctx):
    ix = _index(ctx)
    import snapshot
    return {"patches": ix.patches() if ix is not None else snapshot.scan_patches(root)}


def _usage(root, a, ctx):
    import usage
    return usage.summary(root, a.get("member"), a.get("since"))


def _list_actions(root, a, ctx):
    return {"actions": list_actions(root, a.get("status")), "autopilot_act": settings(root).get("autopilot_act", False)}


def _doctor(root, a, ctx):
    r = subprocess.run([*launch.organism(KIT), "doctor"], capture_output=True, text=True, timeout=120,
                       env=_child_env(root, ctx), cwd=str(root))
    return {"rc": r.returncode, "output": (r.stdout + r.stderr)[-20000:]}


def _commands(root, a, ctx):
    return {"commands": [describe(v) for v in VERBS.values()]}


# ------------------------------------------------------------------ console views (org-wide artifacts, seen marks)
SCAFFOLD_FILES = {"CLAUDE.md", "AGENTS.md", "GEMINI.md", "CANON.md", ".keep", ".gitkeep"}
ART_KIND = {"code": {"py", "ts", "tsx", "js", "jsx", "mjs", "sh", "sql", "go", "rs", "java", "rb", "php", "c", "h",
                     "cpp", "css", "html", "swift", "kt"},
            "data": {"json", "jsonl", "csv", "tsv", "yaml", "yml", "xml", "parquet", "ndjson"}}


def _seen_file(root: Path) -> Path:
    return root / ".organism" / "console_seen.json"


def _seen(root: Path) -> dict:
    try:
        s = json.loads(_seen_file(root).read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


_SUMMARY_CACHE: dict = {}


def _art_summary(root: Path, member: str, rel: str, size: int, mtime: str = "") -> str:
    key = (str(root), member, rel, size, mtime)
    if key not in _SUMMARY_CACHE:
        if len(_SUMMARY_CACHE) > 5000:
            _SUMMARY_CACHE.clear()
        _SUMMARY_CACHE[key] = _art_summary_read(root, member, rel, size)
    return _SUMMARY_CACHE[key]


def _art_summary_read(root: Path, member: str, rel: str, size: int) -> str:
    import artifacts
    if size > 200_000:
        return ""
    try:
        r = artifacts.read_artifact(root, member, rel)
    except artifacts.ArtifactError:
        return ""
    if r.get("binary"):
        return ""
    for line in (r.get("text") or "").splitlines():
        t = line.strip().lstrip("#>*- ").strip()
        if t and not t.startswith(("---", "```", "{", "[")):
            return t[:200]
    return ""


def _recent_artifacts(root, a, ctx):
    """Files members made, newest first, across the organism: outputs/ and owned paths, minus the kit's own
    scaffolding (CLAUDE.md, CANON.md, .swarms/ ...). Same bounds as list_artifacts; summary = first text line."""
    import artifacts
    import reg
    r = reg.load(root)
    rows = []
    for m in r.get("members", []):
        try:
            lst = artifacts.list_artifacts(root, m["id"])
        except artifacts.ArtifactError:
            continue
        for f in lst:
            parts = f["path"].split("/")
            if parts[-1] in SCAFFOLD_FILES or ".swarms" in parts or parts[-1].startswith("."):
                continue
            rows.append(dict(f, member=m["id"]))
    rows.sort(key=lambda f: f["modified_at"], reverse=True)
    rows = rows[: _limit(a)]
    seen = _seen(root)
    marks = seen.get("seen") or {}
    last = seen.get("last_seen_at")
    out = []
    for f in rows:
        name = f["path"].rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        kind = "code" if ext in ART_KIND["code"] else "data" if ext in ART_KIND["data"] else "doc"
        title = re.sub(r"[-_]+", " ", name.rsplit(".", 1)[0] if "." in name else name).strip() or name
        new = (last is None or f["modified_at"] > last) and marks.get(f["path"]) != f["modified_at"]
        out.append({"id": f["path"], "by": f["member"], "title": title, "path": f["path"], "kind": kind,
                    "created_at": f["modified_at"], "size": f["size"], "is_new": bool(new),
                    "summary": _art_summary(root, f["member"], f["path"], f["size"], f["modified_at"])})
    return {"artifacts": out, "last_seen_at": last}


def _mark_artifacts_seen(root, a, ctx):
    s = _seen(root)
    marks = s.get("seen") if isinstance(s.get("seen"), dict) else {}
    if a.get("all"):
        s["last_seen_at"] = oc.utc_now()
        marks = {}
    else:
        cur = {x["id"]: x["created_at"] for x in _recent_artifacts(root, {"limit": 1000}, ctx)["artifacts"]}
        for p in a.get("paths") or []:
            if isinstance(p, str) and p in cur:
                marks[p] = cur[p]
    s["seen"] = dict(list(marks.items())[-2000:])
    oc.atomic_write(_seen_file(root), json.dumps(s, indent=1) + "\n")
    return {"ok": True, "last_seen_at": s.get("last_seen_at"), "marked": len(a.get("paths") or [])}


def _console_settings(root, a, ctx):
    s = settings(root)
    return {"autopilot_act": bool(s.get("autopilot_act", False)), "updated_at": s.get("updated_at")}


def _agent_connection(root, a, ctx):
    import connection
    return connection.status(root, bool(a.get("refresh")))


NAME_RX = r"^[^\x00-\x1f\x7f]{1,60}$"


def _rename_organism(root, a, ctx):
    """The organism's display name (.organism/organism.json `name`). Member ids, folders and walls do not change."""
    name = " ".join(str(a["name"]).split())
    if not name or not re.fullmatch(NAME_RX, name):
        raise CommandError("a name is 1 to 60 printable characters")
    f = root / ".organism" / "organism.json"
    try:
        obj = json.loads(f.read_text())
    except (OSError, ValueError):
        raise CommandError("cannot read .organism/organism.json", 500)
    if not isinstance(obj, dict):
        raise CommandError(".organism/organism.json is not an object", 500)
    old = obj.get("name")
    obj["name"] = name
    oc.atomic_write(f, json.dumps(obj, indent=2) + "\n")
    events.emit(root, "member_changed", setting="organism_name", value=name, previous=old, by=ctx.get("actor"),
                via=ctx.get("via"))
    return {"ok": True, "name": name, "previous": old}


# ------------------------------------------------------------------ AI providers, access keys (console settings)
PIPE_RX = r"^(default|claude|codex|gemini|antigravity|open(:[A-Za-z0-9_.-]{1,40})?)$"
PROVIDER_IDS = ["claude", "codex", "gemini", "antigravity", "open"]
CLI_REFUSED = {"set_credential": "put the value in the organism's .env yourself (it is never passed on a command line)",
               "claude_signin_start": "run `claude auth login` in your own shell",
               "claude_signin_finish": "run `claude auth login` in your own shell",
               "claude_signin_cancel": "run `claude auth login` in your own shell"}


def _prov(fn):
    """Run a providers.py change; its errors become CommandErrors. ctx gives actor and via."""
    def run_(root, a, ctx):
        import providers
        try:
            return fn(providers, root, a, ctx.get("actor_label") or "owner", ctx.get("via") or "console")
        except providers.ProviderError as e:
            raise CommandError(str(e), e.status)
    return run_


def _ai_providers(root, a, ctx):
    import providers
    return providers.status(root, bool(a.get("refresh")))


def _set_default_pipe(root, a, ctx):
    import pipe as pipe_mod
    import providers
    try:
        r = pipe_mod.set_default(root, a["pipe"], ctx.get("actor_label") or "owner", ctx.get("via") or "console")
    except pipe_mod.PipeError as e:
        raise CommandError(str(e))
    providers.invalidate(root)
    return r


def _set_member_pipe(root, a, ctx):
    import pipe as pipe_mod
    import providers
    if a["member"] == "all" and a["pipe"] == "default":
        target = "--all"
    else:
        target = a["member"]
    try:
        r = pipe_mod.set_member(root, target, a["pipe"], ctx.get("actor_label") or "owner", ctx.get("via") or "console")
    except pipe_mod.PipeError as e:
        raise CommandError(str(e), 404 if "no member" in str(e) else 400)
    providers.invalidate(root)
    return r


def _access_tokens(root, a, ctx):
    import tokens
    return {"tokens": tokens.listing(root, ctx.get("token_sha256")),
            "scopes": {"owner": "full access: signs in to this console and can do everything",
                       "read": "view only: signs in to this console, cannot change anything",
                       "agent": "for an AI tool you connect over MCP: reads, and proposes changes you confirm"}}


def _create_access_token(root, a, ctx):
    import tokens
    try:
        tok = tokens.create(root, a["name"], a["scope"], by=ctx.get("actor_label") or "owner")
    except tokens.TokenError as e:
        raise CommandError(str(e), e.status)
    events.emit(root, "member_changed", setting="access_key", name=a["name"], scope=a["scope"], action="created",
                by=ctx.get("actor_label"), via=ctx.get("via"))
    return {"ok": True, "name": a["name"], "scope": a["scope"], "token": tok,
            "note": "shown once: copy it now; only its fingerprint is kept"}


def _revoke_access_token(root, a, ctx):
    import tokens
    try:
        tokens.revoke(root, a["name"])
    except tokens.TokenError as e:
        raise CommandError(str(e), e.status)
    events.emit(root, "member_changed", setting="access_key", name=a["name"], action="revoked",
                by=ctx.get("actor_label"), via=ctx.get("via"))
    mine = any(t["name"] == a["name"] and t.get("sha256") == ctx.get("token_sha256") for t in tokens.load_tokens(root))
    return {"ok": True, "name": a["name"], "signed_out_this_browser": mine}


def _concierge(root, a, ctx):
    import concierge
    return concierge.ask(root, a["message"], a.get("context") or {}, ctx)


# ------------------------------------------------------------------ change verbs: argv for `organism ...`
def _cites(a):
    c = a.get("cite") or []
    return c if c else ["F-CT-6: sent by the owner"]


def _argv_water(a):
    v = ["water", a["member"], "--task", a["task"]]
    for k in ("pipe", "model"):
        if a.get(k):
            v += [f"--{k}", a[k]]
    return v


def _argv_write_wall(a):
    payload = a.get("payload") or {}
    if not isinstance(payload, dict):
        raise CommandError("payload must be an object")
    v = ["wall", "write", "--from", a.get("from") or "owner", "--to", a["to"], "--type", a["type"],
         "--payload-json", json.dumps(payload), "--anti-binder", a["anti_binder"], "--why-rejected", a["why_rejected"],
         "--resurrection", a["resurrection"]]
    for c in _cites(a):
        v += ["--cite", c]
    if a.get("message"):
        v += ["--message", a["message"]]
    return v


def _argv_urgent(a, wind=False):
    v = ["urgent", "send", a["member"], "--message", a.get("message") or "Wind down: finish the current step, write "
         "HANDOFF.md, close.", "--from", "owner"]
    return v + (["--wind-down"] if wind or a.get("wind_down") else [])


def _argv_surprise(a):
    v = ["surprise", "file", "--originator", a.get("originator") or "owner", "--direction", a["direction"],
         "--urgency", a.get("urgency") or "routine", "--affects", a.get("affects") or "", "--anti-binder",
         a["anti_binder"]]
    return v


def _argv_ack(a):
    v = ["wall", "ack", a["path"], "--status", a["status"], "--by", a.get("by") or "owner"]
    return v + (["--result", a["result"]] if a.get("result") else [])


def _argv_stop(a):
    v = ["stop", a["member"], "--from", "owner"]
    return v + (["--grace", str(a["grace"])] if a.get("grace") is not None else [])


def _argv_speciate(a):
    if a["kind"] == "steward":
        v = ["speciate", "steward", a["name"], "--binder", a["binder"]]
    else:
        if not a.get("parent"):
            raise CommandError("a subroot needs parent")
        v = ["speciate", "subroot", a["name"], "--parent", a["parent"], "--binder", a["binder"]]
    if a.get("anti_binder"):
        v += ["--anti-binder", a["anti_binder"]]
    if a.get("task"):
        v += ["--task", a["task"]]
    return v


def _argv_decide(a):
    v = ["decide", a["path"]]
    for o in a.get("option") or []:
        v += ["--option", o]
    if a.get("rank"):
        v += ["--rank", ",".join(a["rank"])]
    ans = a.get("answer")
    if ans:
        v += [f"--{ans}"]
    if a.get("text"):
        v += ["--text", a["text"]]
    if a.get("notes"):
        v += ["--notes", a["notes"]]
    if a.get("defer"):
        v += ["--defer"]
    if a.get("withdraw"):
        v += ["--withdraw"]
    return v


# ------------------------------------------------------------------ OWNER_ONLY in-process verbs
def _confirm_action(root, a, ctx):
    return resolve_action(root, a["id"], True, ctx, a.get("command_sha"))


def _reject_action(root, a, ctx):
    return resolve_action(root, a["id"], False, ctx)


def _set_autopilot(root, a, ctx):
    s = settings(root)
    s["autopilot_act"] = bool(a["act"])
    s["updated_at"] = oc.utc_now()
    oc.atomic_write(root / ".organism" / "console.json", json.dumps(s, indent=2) + "\n")
    events.emit(root, "member_changed", setting="autopilot_act", value=s["autopilot_act"], by=ctx.get("actor"),
                via=ctx.get("via"))
    return s


# ------------------------------------------------------------------ Coherent Turtle (docs/TURTLE.md)
_TURTLE = {}


def _turtle():
    """core/turtle/turtle.py, loaded by path (the standard library has an unrelated module named turtle)."""
    if "m" not in _TURTLE:
        import importlib.util
        spec = importlib.util.spec_from_file_location("organism_turtle", KIT / "core" / "turtle" / "turtle.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _TURTLE["m"] = mod
    return _TURTLE["m"]


def _turtle_status(root, a, ctx):
    T = _turtle()
    return T.status(root) if T.is_turtle(root) else {"mode": "parallel"}


def _turtle_queue(root, a, ctx):
    q = _turtle().queue(root)
    keep = ("member", "why", "score", "kinds", "pipe", "billing", "blocked")
    return {"phase": q["phase"], "phase_why": q["phase_why"], "stuck": q["stuck"],
            "ready": [{k: c.get(k) for k in keep} for c in q["ready"]],
            "blocked": [{k: c.get(k) for k in keep} for c in q["blocked"]]}


def _turtle_turns(root, a, ctx):
    return {"turns": _turtle().turns(root, _limit(a))}


TURTLE_ACTIONS = ("pause", "resume", "stop_turn", "pin", "hold", "release", "retry_pipe", "urgent")


def _turtle_control(root, a, ctx):
    """The owner's turtle controls, run as the same CLI command (one code path; the CLI refuses member sessions)."""
    act = a["action"]
    argv = [*launch.organism(KIT), "turtle", act.replace("_", "-")]
    if act in ("pin", "hold", "release"):
        if not a.get("member"):
            raise CommandError(f"{act} needs a member", 400)
        argv.append(a["member"])
    elif act == "retry_pipe" and a.get("credential"):
        argv.append(a["credential"])
    elif act == "urgent":
        if not (a.get("message") or "").strip():
            raise CommandError("urgent needs a message", 400)
        argv.append(a["message"])
        if a.get("now"):
            argv.append("--now")
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_MEMBER", "ORGANISM_TURN")}
    env["ORGANISM_ROOT"] = str(root)
    r = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env, cwd=str(root))
    if r.returncode != 0:
        raise CommandError((r.stderr or r.stdout).strip()[-300:] or f"exit {r.returncode}", 400)
    return {"ok": True, "message": r.stdout.strip()}


def _turtle_settings(root, a, ctx):
    T = _turtle()
    if a["key"] not in T.SETTABLE:
        raise CommandError("unknown setting; keys: " + ", ".join(sorted(T.SETTABLE)), 400)
    env = {k: v for k, v in os.environ.items() if k not in ("ORGANISM_MEMBER", "ORGANISM_TURN")}
    env["ORGANISM_ROOT"] = str(root)
    r = subprocess.run([*launch.organism(KIT), "turtle", "set", a["key"], str(a["value"])],
                       capture_output=True, text=True, timeout=60, env=env, cwd=str(root))
    if r.returncode != 0:
        raise CommandError((r.stderr or r.stdout).strip()[-300:] or f"exit {r.returncode}", 400)
    return {"ok": True, "settings": T.cfg_of(root)}


def V(name, tier, summary, params=(), read=None, argv=None, http=None, timeout=60):
    return {"name": name, "tier": tier, "summary": summary, "params": list(params), "read": read, "argv": argv,
            "http": http, "timeout": timeout}


VERBS = {v["name"]: v for v in [
    # READ
    V("organism_status", READ, "Snapshot of the whole organism: members, live sessions, owner inbox counts, wall "
      "traffic, surprises.", read=_snapshot, http=("GET", "/api/v1/snapshot")),
    V("member_status", READ, "One member in detail: session and heartbeat, walls in and out, pressure, HANDOFF "
      "focus, CANON summary.", [MEMBER], read=_member_status, http=("GET", "/api/v1/members/{member}")),
    V("timeline", READ, "Events from the journal, oldest first (since = last event id seen; omit for the latest).",
      [P("since", "integer"), P("limit", "integer", default=200), P("kind"), P("member", pattern=MEMBER_RX)],
      read=_timeline, http=("GET", "/api/v1/events")),
    V("list_walls", READ, "Walls (newest first), filtered by to/from/status/type.",
      [P("to"), P("from"), P("status"), P("type"), P("limit", "integer", default=200)], read=_list_walls,
      http=("GET", "/api/v1/walls")),
    V("read_wall", READ, "One wall in full (JSON).", [WALL_PATH], read=_read_wall, http=("GET", "/api/v1/wall")),
    V("pending_decisions", READ, "The owner inbox: OWNER_ADJUDICATION requests (most urgent, then oldest) and the "
      "for-your-information lane.", read=_pending, http=("GET", "/api/v1/decisions")),
    V("read_handoff", READ, "A member's .swarms/HANDOFF.md.", [MEMBER],
      read=lambda r, a, c: _member_file(r, a["member"], ".swarms/HANDOFF.md"),
      http=("GET", "/api/v1/members/{member}/handoff")),
    V("read_canon", READ, "A member's CANON.md.", [MEMBER], read=lambda r, a, c: _member_file(r, a["member"], "CANON.md"),
      http=("GET", "/api/v1/members/{member}/canon")),
    V("log_summary", READ, "Summary of a member's latest session log (text snippets, tool-call counts, result); "
      "never the raw stream.", [MEMBER], read=_log_summary, http=("GET", "/api/v1/members/{member}/log")),
    V("member_sessions", READ, "A member's recent sessions, newest first (when, how long, the task, how it ended, its "
      "own summary); never the raw stream.", [MEMBER], read=_member_sessions,
      http=("GET", "/api/v1/members/{member}/sessions")),
    V("list_artifacts", READ, "A member's output files (outputs/ plus its owned paths; never .env, keys or other "
      "members' files).", [MEMBER], read=_list_artifacts, http=("GET", "/api/v1/members/{member}/artifacts")),
    V("read_artifact", READ, "One artifact file (text, or base64 for binary; 200 KB cap; refused if it holds a "
      "secret).", [MEMBER, P("path", required=True)], read=_read_artifact,
      http=("GET", "/api/v1/members/{member}/artifact")),
    V("list_surprises", READ, "Open surprises (critical first); status= or all=true for others.",
      [P("status"), P("all", "boolean")], read=_list_surprises, http=("GET", "/api/v1/surprises")),
    V("list_patches", READ, "Patch bundles: pending, applied, rejected.", read=_list_patches,
      http=("GET", "/api/v1/patches")),
    V("usage", READ, "Session time, tokens and reported cost per member (where the pipe reports them).",
      [P("member", pattern=MEMBER_RX), P("since", pattern=TS_RX, help="UTC time, e.g. 2026-12-01T00:00:00Z")],
      read=_usage, http=("GET", "/api/v1/usage")),
    V("list_actions", READ, "Actions proposed by agents that wait for the owner's confirmation.",
      [P("status", enum=["PROPOSED", "CONFIRMED", "REJECTED", "EXPIRED", "FAILED"])], read=_list_actions,
      http=("GET", "/api/v1/actions")),
    V("doctor", READ, "Run `organism doctor` (tools, pipes, registry, hooks, rules, which keys are set: names only).",
      read=_doctor, http=("GET", "/api/v1/doctor")),
    V("list_commands", READ, "Every verb with its tier and parameters.", read=_commands,
      http=("GET", "/api/v1/commands")),
    V("recent_artifacts", READ, "Files the members made, newest first, across the organism (outputs/ and owned paths, "
      "minus the kit's own files), with a one-line summary and whether the owner has seen them.",
      [P("limit", "integer", default=200)], read=_recent_artifacts, http=("GET", "/api/v1/artifacts")),
    V("agent_connection", READ, "Whether the agent CLI the members run on (and the concierge's) is signed in: "
      "per pipe installed / connected / method, names only, never values. refresh=true skips the 20 s cache.",
      [P("refresh", "boolean")], read=_agent_connection, http=("GET", "/api/v1/connection")),
    V("ai_providers", READ, "The AI providers (pipes) members can run on: installed, which credentials are set "
      "(names only, never values), Claude account signed in, last test, which members use each, the default. "
      "refresh=true skips the 20 s cache.", [P("refresh", "boolean")], read=_ai_providers,
      http=("GET", "/api/v1/providers")),
    V("console_settings", READ, "Console settings (autopilot for ACT-tier agent actions).", read=_console_settings,
      http=("GET", "/api/v1/settings")),
    # ACT
    V("water", ACT, "Start a session for a member with a task.",
      [MEMBER, P("task", required=True, maxlen=TEXT_MAX), P("pipe"), P("model")], argv=_argv_water),
    V("write_wall", ACT, "Write a wall (routine handoff) between two endpoints; default from=owner.",
      [P("to", required=True), P("type", required=True, pattern=r"^[A-Z][A-Z0-9_]{1,47}$"), P("from"),
       P("message", maxlen=TEXT_MAX), P("payload", "object"), P("cite", "array"),
       P("anti_binder", required=True), P("why_rejected", required=True), P("resurrection", required=True)],
      argv=_argv_write_wall),
    V("urgent_send", ACT, "Signed URGENT signal to a member (delivered at its next tool call).",
      [MEMBER, P("message", required=True, maxlen=TEXT_MAX), P("wind_down", "boolean")], argv=_argv_urgent),
    V("wind_down", ACT, "Ask a member to finish its current step, write HANDOFF.md and close (polite stop).",
      [MEMBER, P("message", maxlen=TEXT_MAX)], argv=lambda a: _argv_urgent(a, True)),
    V("file_surprise", ACT, "File a surprise (a disturbance nobody planned for).",
      [P("direction", required=True, maxlen=TEXT_MAX), P("urgency", enum=["routine", "elevated", "critical"]),
       P("affects"), P("originator"), P("anti_binder", required=True)], argv=_argv_surprise),
    V("ack_wall", ACT, "Move a wall along its lifecycle (ACCEPTED, IN_PROGRESS, COMPLETED, FAILED, RETRY, ESCALATED).",
      [WALL_PATH, P("status", required=True, enum=["ACCEPTED", "IN_PROGRESS", "COMPLETED", "FAILED", "RETRY",
                                                   "ESCALATED"]), P("result", maxlen=TEXT_MAX), P("by")],
      argv=_argv_ack),
    # HEAVY
    V("stop", HEAVY, "Stop a member's live session: wind-down signal, then terminate after the grace period.",
      [MEMBER, P("grace", "number")], argv=_argv_stop, timeout=900),
    V("speciate", HEAVY, "Grow a new member (steward or subroot) within the bounds.",
      [P("kind", required=True, enum=["steward", "subroot"]), P("name", required=True, pattern=MEMBER_RX),
       P("binder", required=True), P("parent", pattern=MEMBER_RX), P("anti_binder"), P("task", maxlen=TEXT_MAX)],
      argv=_argv_speciate),
    # OWNER_ONLY
    V("decide", OWNER_ONLY, "Answer an OWNER_ADJUDICATION wall. Owner only; never an agent tool.",
      [P("path", required=True, pattern=r"^walls/[a-z0-9-]+-to-owner/[^/]+\.json$"), P("option", "array"),
       P("rank", "array"), P("answer", enum=["yes", "no", "approve", "reject"]), P("text", maxlen=TEXT_MAX),
       P("notes", maxlen=TEXT_MAX), P("defer", "boolean"), P("withdraw", "boolean")], argv=_argv_decide,
      http=("POST", "/api/v1/decisions/decide")),
    V("confirm_action", OWNER_ONLY, "Run an action an agent proposed. command_sha = the value shown with the command "
      "(list_actions), so what runs is exactly what you saw.", [P("id", required=True),
                                                                P("command_sha", required=True, pattern=r"^[0-9a-f]{16}$")],
      read=_confirm_action, http=("POST", "/api/v1/actions/{id}/confirm"), timeout=900),
    V("reject_action", OWNER_ONLY, "Reject an action an agent proposed.", [P("id", required=True)],
      read=_reject_action, http=("POST", "/api/v1/actions/{id}/reject")),
    V("mark_artifacts_seen", OWNER_ONLY, "Mark artifacts as seen by the owner (paths), or everything up to now (all).",
      [P("paths", "array"), P("all", "boolean")], read=_mark_artifacts_seen, http=("POST", "/api/v1/artifacts/seen")),
    V("concierge", OWNER_ONLY, "Ask the concierge (an agent with READ tools whose changes are proposals you confirm).",
      [P("message", required=True, maxlen=4000), P("context", "object")], read=_concierge,
      http=("POST", "/api/v1/concierge"), timeout=240),
    V("rename_organism", OWNER_ONLY, "Change the organism's display name (member ids, folders and walls stay).",
      [P("name", required=True, maxlen=60)], read=_rename_organism, http=("POST", "/api/v1/organism/rename")),
    V("set_credential", OWNER_ONLY, "Store a provider credential in the organism's .env (write-only: never returned). "
      "Console only; never an agent tool.", [P("provider", required=True, enum=PROVIDER_IDS),
                                            P("name", required=True, pattern=r"^[A-Z][A-Z0-9_]{1,47}$"),
                                            P("value", required=True, maxlen=400)],
      read=_prov(lambda pv, r, a, who, via: pv.set_credential(r, a["provider"], a["name"], a["value"], who, via)),
      http=("POST", "/api/v1/providers/credential")),
    V("remove_credential", OWNER_ONLY, "Remove a provider credential from the organism's .env.",
      [P("provider", required=True, enum=PROVIDER_IDS), P("name", required=True, pattern=r"^[A-Z][A-Z0-9_]{1,47}$")],
      read=_prov(lambda pv, r, a, who, via: pv.remove_credential(r, a["provider"], a["name"], who, via)),
      http=("POST", "/api/v1/providers/credential/remove")),
    V("test_provider", OWNER_ONLY, "Run one real, minimal call with a provider's stored credential; the result (passed, "
      "plain reason) is kept for the readiness display.", [P("provider", required=True, enum=PROVIDER_IDS)],
      read=_prov(lambda pv, r, a, who, via: pv.test(r, a["provider"], who, via)),
      http=("POST", "/api/v1/providers/test"), timeout=120),
    V("claude_signin_start", OWNER_ONLY, "Start signing the server's Claude Code in with a Claude account: returns the "
      "sign-in link (valid 10 minutes).", read=_prov(lambda pv, r, a, who, via: pv.SIGNIN.start(r)),
      http=("POST", "/api/v1/providers/claude/signin")),
    V("claude_signin_finish", OWNER_ONLY, "Finish the Claude account sign-in with the code from the sign-in page.",
      [P("code", required=True, maxlen=600)],
      read=_prov(lambda pv, r, a, who, via: pv.SIGNIN.finish(r, a["code"], who, via)),
      http=("POST", "/api/v1/providers/claude/signin/finish"), timeout=90),
    V("claude_signin_cancel", OWNER_ONLY, "Abandon a Claude account sign-in that was started.",
      read=_prov(lambda pv, r, a, who, via: pv.SIGNIN.cancel()), http=("POST", "/api/v1/providers/claude/signin/cancel")),
    V("claude_signout", OWNER_ONLY, "Sign the server's Claude Code out of its Claude account.",
      read=_prov(lambda pv, r, a, who, via: pv.claude_signout(r, who, via)),
      http=("POST", "/api/v1/providers/claude/signout")),
    V("set_default_pipe", OWNER_ONLY, "Set the AI provider (pipe) new work uses by default (same as `organism pipe "
      "default`).", [P("pipe", required=True, pattern=PIPE_RX)], read=_set_default_pipe,
      http=("POST", "/api/v1/providers/default")),
    V("set_member_pipe", OWNER_ONLY, "Give one member its own AI provider (pipe), or 'default' to follow the default "
      "(same as `organism pipe set`); member 'all' with pipe 'default' makes every unlocked member follow it.",
      [P("member", required=True, pattern=r"^([a-z][a-z0-9-]{0,23})$"), P("pipe", required=True, pattern=PIPE_RX)],
      read=_set_member_pipe, http=("POST", "/api/v1/members/{member}/pipe")),
    V("access_tokens", OWNER_ONLY, "Access keys for this console and its API: name, kind, when made, revoked, browsers "
      "signed in. Never a key or its hash.", read=_access_tokens, http=("GET", "/api/v1/tokens")),
    V("create_access_token", OWNER_ONLY, "Make a new access key (owner = full access, read = view only, agent = for an "
      "AI tool over MCP). The key is in the answer once and never again.",
      [P("name", required=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$"),
       P("scope", required=True, enum=["owner", "read", "agent"])], read=_create_access_token,
      http=("POST", "/api/v1/tokens")),
    V("revoke_access_token", OWNER_ONLY, "Revoke an access key; browsers signed in with it are signed out.",
      [P("name", required=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")], read=_revoke_access_token,
      http=("POST", "/api/v1/tokens/revoke")),
    V("turtle_status", READ, "Coherent Turtle: who is working now and why, what comes next, phase, holds, spend.",
      read=_turtle_status, http=("GET", "/api/v1/turtle")),
    V("turtle_queue", READ, "Coherent Turtle: every candidate turn, best first, with its one-line reason; and what waits.",
      read=_turtle_queue, http=("GET", "/api/v1/turtle/queue")),
    V("turtle_turns", READ, "Coherent Turtle: finished turns, newest last (who, why, outcome, what changed, cost, memory).",
      [P("limit", "integer", default=50)], read=_turtle_turns, http=("GET", "/api/v1/turtle/turns")),
    V("turtle_control", OWNER_ONLY, "Coherent Turtle controls: pause, resume, stop the running turn, run a member next, "
      "hold or release a member, retry a held provider, urgent input to root (now = wind the running turn down).",
      [P("action", required=True, enum=list(TURTLE_ACTIONS)), P("member", pattern=MEMBER_RX), P("credential"),
       P("message", maxlen=TEXT_MAX), P("now", "boolean")], read=_turtle_control, http=("POST", "/api/v1/turtle/control")),
    V("turtle_settings", OWNER_ONLY, "Coherent Turtle settings (spending limit and period, turn length, root cadence, ...).",
      [P("key", required=True), P("value", required=True)], read=_turtle_settings,
      http=("POST", "/api/v1/turtle/settings")),
    V("set_autopilot", OWNER_ONLY, "Let agents run ACT-tier actions without confirmation (HEAVY always asks).",
      [P("act", "boolean", required=True)], read=_set_autopilot, http=("POST", "/api/v1/settings/autopilot")),
]}


def describe(v: dict) -> dict:
    return {"name": v["name"], "tier": v["tier"], "summary": v["summary"], "mcp_tool": v["tier"] != OWNER_ONLY,
            "http": {"method": (v["http"] or ("POST",))[0],
                     "path": v["http"][1] if v["http"] else f"/api/v1/commands/{v['name']}"},
            "cli": f"organism call {v['name']}",
            "params": [{k: p[k] for k in ("name", "type", "required", "help", "enum", "default") if p[k] is not None}
                       for p in v["params"]]}


def json_schema(v: dict) -> dict:
    props, req = {}, []
    for p in v["params"]:
        s: dict = {"type": p["type"]}
        if p["type"] == "array":
            s["items"] = {"type": p["items"]}
        for k in ("enum", "pattern", "maxLength", "default"):
            if p.get(k) is not None:
                s[k] = p[k]
        if p["help"]:
            s["description"] = p["help"]
        props[p["name"]] = s
        if p["required"]:
            req.append(p["name"])
    out = {"type": "object", "properties": props, "additionalProperties": False}
    if req:
        out["required"] = req
    return out


def validate(v: dict, args: dict) -> dict:
    if not isinstance(args, dict):
        raise CommandError("arguments must be an object")
    known = {p["name"]: p for p in v["params"]}
    extra = set(args) - set(known)
    if extra:
        raise CommandError(f"unknown parameter(s): {', '.join(sorted(extra))}")
    out = {}
    for name, p in known.items():
        val = args.get(name)
        if val is None or val == "":
            if p["required"]:
                raise CommandError(f"'{name}' is required")
            continue
        t = p["type"]
        try:
            if t == "integer":
                val = int(val)
            elif t == "number":
                val = float(val)
            elif t == "boolean":
                if isinstance(val, str):
                    if val.lower() not in ("true", "false", "1", "0", "yes", "no"):
                        raise ValueError
                    val = val.lower() in ("true", "1", "yes")
                val = bool(val)
            elif t == "array":
                if isinstance(val, str):
                    val = [val]
                if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                    raise ValueError
            elif t == "object":
                if isinstance(val, str):
                    val = json.loads(val)
                if not isinstance(val, dict):
                    raise ValueError
            elif not isinstance(val, str):
                raise ValueError
        except (ValueError, TypeError):
            raise CommandError(f"'{name}' must be {t}")
        if t == "string":
            if p["enum"] and val not in p["enum"]:
                raise CommandError(f"'{name}' must be one of {', '.join(p['enum'])}")
            if p["pattern"] and not re.match(p["pattern"], val):
                raise CommandError(f"'{name}' has the wrong form")
            if len(val) > (p["maxLength"] or 4000):
                raise CommandError(f"'{name}' is too long")
        out[name] = val
    return out


# ------------------------------------------------------------------ settings and proposed actions
def settings(root: Path) -> dict:
    try:
        s = json.loads((root / ".organism" / "console.json").read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {"autopilot_act": False}


def _actions_dir(root: Path) -> Path:
    return root / ".organism" / "run" / "actions"


def list_actions(root: Path, status: str | None = None) -> list[dict]:
    out = []
    for f in sorted(_actions_dir(root).glob("*.json")):
        try:
            a = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if a.get("status") == "PROPOSED" and time.time() - a.get("proposed_ts", 0) > ACTION_TTL_H * 3600:
            a["status"] = "EXPIRED"
            oc.atomic_write(f, json.dumps(a, indent=2) + "\n")
        if status is None and a.get("status") != "PROPOSED":
            continue
        if status and a.get("status") != status:
            continue
        row = {k: v for k, v in a.items() if k != "proposed_ts"}
        try:        # never show stored text: rebuild the command from the verb and its re-validated arguments
            v, args = _checked_action(a)
            row["command"] = _command_text(v, args)
            row["tier"] = v["tier"]
            row["command_sha"] = _sha(row["command"])
        except CommandError as e:
            row["command"] = None
            row["invalid"] = str(e)
        out.append(row)
    return out


def _sha(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def _command_text(v: dict, args: dict) -> str:
    return "organism " + " ".join(_q(x) for x in v["argv"](args))


def _checked_action(a: dict):
    """(verb, validated args) for a stored action, or CommandError. Only ACT/HEAVY verbs with a command can be
    proposed; the stored tier must match the registry (a hand-edited action file cannot smuggle another verb)."""
    v = VERBS.get(a.get("verb") or "")
    if v is None or v["tier"] not in (ACT, HEAVY) or not v["argv"]:
        raise CommandError(f"action verb {a.get('verb')!r} cannot be proposed", 409)
    if a.get("tier") != v["tier"]:
        raise CommandError("action tier does not match the registry", 409)
    return v, validate(v, a.get("args") or {})


def propose(root: Path, v: dict, args: dict, ctx: dict) -> dict:
    aid = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)
    a = {"id": aid, "verb": v["name"], "tier": v["tier"], "args": args,
         "command": _command_text(v, args), "status": "PROPOSED",
         "proposed_by": ctx.get("actor"), "via": ctx.get("via"), "proposed_at": oc.utc_now(), "proposed_ts": time.time(),
         "reason": ctx.get("reason")}
    _actions_dir(root).mkdir(parents=True, exist_ok=True)
    oc.atomic_write(_actions_dir(root) / f"{aid}.json", json.dumps(a, indent=2) + "\n")
    events.emit(root, "action_proposed", action_id=aid, verb=v["name"], tier=v["tier"], by=ctx.get("actor"),
                via=ctx.get("via"))
    return {"status": "confirmation_required", "action_id": aid, "command": a["command"],
            "command_sha": _sha(a["command"]),
            "message": "The owner must confirm this in the console (or: organism call confirm_action --id "
                       f"{aid}). Tell the owner what you proposed and why."}


def resolve_action(root: Path, aid: str, confirm: bool, ctx: dict, command_sha: str | None = None) -> dict:
    if not re.match(r"^[0-9TZ]+-[0-9a-f]{8}$", aid):
        raise CommandError("bad action id")
    f = _actions_dir(root) / f"{aid}.json"
    try:
        a = json.loads(f.read_text())
    except (OSError, ValueError):
        raise CommandError(f"no action {aid}", 404)
    list_actions(root)          # expire if old
    a = json.loads(f.read_text())
    if a.get("status") != "PROPOSED":
        raise CommandError(f"action {aid} is {a.get('status')}", 409)
    a["resolved_at"], a["resolved_by"] = oc.utc_now(), ctx.get("actor")
    a["command"] = None
    try:
        v0, args0 = _checked_action(a)
        a["command"] = _command_text(v0, args0)
    except CommandError:
        if confirm:
            raise
    if not confirm:
        a["status"] = "REJECTED"
        oc.atomic_write(f, json.dumps(a, indent=2) + "\n")
        events.emit(root, "action_rejected", action_id=aid, verb=a["verb"], by=ctx.get("actor"), via=ctx.get("via"))
        return {k: v for k, v in a.items() if k != "proposed_ts"}
    v, args = _checked_action(a)
    if command_sha != _sha(_command_text(v, args)):
        raise CommandError("the action changed since it was shown (or command_sha is missing): list the actions "
                           "again and confirm what you see", 409)
    sub_ctx = dict(ctx, via=f"{a.get('via') or 'mcp'}+confirmed")
    res = _execute(root, v, args, sub_ctx)
    a["status"] = "CONFIRMED" if res.get("ok") else "FAILED"
    a["result"] = res
    oc.atomic_write(f, json.dumps(a, indent=2) + "\n")
    events.emit(root, "action_confirmed", action_id=aid, verb=a["verb"], ok=res.get("ok"), by=ctx.get("actor"),
                via=ctx.get("via"))
    return {k: v for k, v in a.items() if k != "proposed_ts"}


def _q(s: str) -> str:
    import shlex
    return shlex.quote(s)


# ------------------------------------------------------------------ execution
def _child_env(root: Path, ctx: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in oc.SESSION_MARKERS}
    env.update(ORGANISM_ROOT=str(root), ORGANISM_VIA=ctx.get("via") or "cli",
               ORGANISM_ACTOR=ctx.get("actor_label") or "owner")
    env["PATH"] = f"{KIT / 'bin'}:{env.get('PATH', '/usr/bin:/bin')}"
    return env


def _execute(root: Path, v: dict, args: dict, ctx: dict) -> dict:
    argv = v["argv"](args)
    try:
        r = subprocess.run([*launch.organism(KIT), *argv], capture_output=True, text=True,
                           timeout=v["timeout"], env=_child_env(root, ctx), cwd=str(root), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"ok": False, "rc": None, "output": f"timed out after {v['timeout']} s"}
    out = (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()
    return {"ok": r.returncode == 0, "rc": r.returncode, "output": secrets_.redact(root, out[-8000:])}


def run(root: Path, name: str, args: dict, ctx: dict) -> dict:
    """Run a verb for a caller. ctx: surface (cli|http|mcp), scope (owner|agent|read), actor, actor_label, via, index."""
    v = VERBS.get(name)
    if v is None:
        raise CommandError(f"unknown verb '{name}'", 404)
    scope, surface = ctx.get("scope", "read"), ctx.get("surface", "http")
    tier = v["tier"]
    if surface == "mcp" and tier == OWNER_ONLY:
        raise CommandError(f"'{name}' is owner-only and is not an agent tool", 403)
    if scope == "read" and tier != READ:
        raise CommandError(f"this token is read-only; '{name}' is {tier}", 403)
    if tier == OWNER_ONLY and scope != "owner":
        raise CommandError(f"'{name}' is owner-only", 403)
    if surface == "cli" and name in CLI_REFUSED:
        raise CommandError(f"'{name}' is for the console only: {CLI_REFUSED[name]}", 403)
    a = validate(v, args or {})
    if (name == "write_wall" and scope == "agent" and not ctx.get("is_concierge")
            and not ctx.get("owner_token")):   # the owner's own token over /mcp (flag set by mcp.handle)
        # an agent's message goes out under its own name (member, or agent token name); only the gateway's own
        # in-memory concierge writes for the owner (identity set by the server, not by a token's name)
        actor = re.sub(r"^agent:", "", str(ctx.get("actor") or ""))
        import pil  # noqa: E402  (core/pillars on sys.path)
        if actor == "owner" or not re.fullmatch(MEMBER_RX, actor) or actor not in pil.endpoints(root) - pil.ENDPOINTS_EXTRA:
            raise CommandError(f"agent '{actor}' cannot write walls: walls go out under the sender's own name and "
                               f"'{actor}' is not a member (name an agent token after the member it serves)", 403)
        if a.get("from") not in (None, "", actor):
            raise CommandError(f"an agent writes walls as itself ('{actor}'), not as '{a['from']}'", 403)
        a["from"] = actor
    if tier == READ or (v["read"] and tier == OWNER_ONLY):
        try:
            return v["read"](root, a, ctx)
        except SystemExit:
            raise CommandError(f"'{name}' failed (see the gateway log)", 500)
    if scope == "agent" and (tier == HEAVY or not settings(root).get("autopilot_act", False)):
        return propose(root, v, a, ctx)
    return _execute(root, v, a, ctx)


# ------------------------------------------------------------------ generated CLI: organism call
def _cli_args(v: dict, rest: list[str]) -> dict:
    known = {p["name"].replace("_", "-"): p for p in v["params"]}
    out: dict = {}
    i = 0
    while i < len(rest):
        tok = rest[i]
        if not tok.startswith("--"):
            raise CommandError(f"unexpected argument {tok!r} (use --param value)")
        key = tok[2:]
        p = known.get(key)
        if p is None:
            raise CommandError(f"unknown parameter --{key} (params: {', '.join('--' + k for k in known) or 'none'})")
        if p["type"] == "boolean" and (i + 1 >= len(rest) or rest[i + 1].startswith("--")):
            out[p["name"]] = True
            i += 1
            continue
        if i + 1 >= len(rest):
            raise CommandError(f"--{key} needs a value")
        val = rest[i + 1]
        if p["type"] == "array":
            out.setdefault(p["name"], []).append(val)
        else:
            out[p["name"]] = val
        i += 2
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    if argv[0] == "--list":
        if "--json" in argv:
            print(json.dumps([describe(v) for v in VERBS.values()], indent=2))
        else:
            for v in VERBS.values():
                ps = " ".join(("--" if p["required"] else "[--") + p["name"].replace("_", "-") +
                              ("" if p["type"] == "boolean" else " X") + ("" if p["required"] else "]")
                              for p in v["params"])
                print(f"{v['tier']:<10} {v['name']:<18} {ps}")
        return 0
    root = oc.org_root()
    name = argv[0]
    v = VERBS.get(name)
    if v is None:
        oc.die(f"unknown verb '{name}' (organism call --list)", 2)
    member = oc.member_session()
    if v["tier"] == OWNER_ONLY and member:
        oc.refuse_in_member_session(f"organism call {name}")
    try:
        args = _cli_args(v, argv[1:])
        # inside a member session the member acts as itself, with agent scope (changes become proposals)
        ctx = {"surface": "cli", "scope": "agent" if member else "owner", "actor": member or "owner",
               "actor_label": member or "owner", "via": os.environ.get("ORGANISM_VIA") or "cli"}
        res = run(root, name, args, ctx)
    except CommandError as e:
        oc.die(str(e))
        return 1
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if not isinstance(res, dict) or res.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
