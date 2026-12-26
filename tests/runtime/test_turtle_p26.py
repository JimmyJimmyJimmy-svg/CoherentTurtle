#!/usr/bin/env python3
"""Folders Turtle can use, what it can do, loops and its files (owner 2026-12-14: "turtle needs to be able to work on
the user's files / folders ... web search ... headless browser ... Turtle loops ... a tab for artifacts").

  - folders: owner grants/removes; system folders, the home folder and Library are refused; a member session cannot
    grant itself a folder; OpenCode's config allows only the turtle's folders + granted ones (others refused)
  - macOS sandbox profile: writes only to allowed folders, private folders unreadable unless granted
  - capabilities: rows with plain status; web search / web pages on|off reach the open pipe (tools + Exa switch)
  - loops: schedules in plain words, due runs queue one owner request, never two of the same loop, one catch-up
    after sleep, run now, on/off, edit, remove, the result of the last run
  - files: what a turn wrote or edited, from its own log, inside its folders only, grouped by task
  - a refused folder becomes "needs_folder" so the app can offer Allow <folder>

Hermetic: a temp organism, temp HOME and state; no loop, no AI session, no model, no network.
  python3 tests/runtime/test_turtle_p26.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
W = Path(tempfile.mkdtemp(prefix="test-turtle-p26-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


def main() -> int:
    home = W / "home"
    (home / "Documents" / "Taxes").mkdir(parents=True)
    (home / "Desktop").mkdir()
    (home / "Library" / "Mail").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_TURN", "ORGANISM_WEB_SEARCH",
                        "ORGANISM_WEB_FETCH", "ORGANISM_ALLOWED_DIRS")}
    env.update({"HOME": str(home), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m"), "PYTHONDONTWRITEBYTECODE": "1"})
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)

    def org(*args, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *args], env={**env, **(extra or {})}, cwd=str(root),
                              capture_output=True, text=True, timeout=120)

    def js(r):
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {"_raw": r.stdout[-300:] + r.stderr[-300:]}

    # ---------------------------------------------------------------- folders
    taxes = home / "Documents" / "Taxes"
    r = org("turtle", "folders", "add", str(taxes))
    j = js(r)
    check("folders: the owner grants a folder", r.returncode == 0 and [f["path"] for f in j.get("folders", [])]
          == [str(taxes)] and j["folders"][0]["access"] == "ok" and j.get("own") == str(root), r.stdout + r.stderr)
    check("folders: with no background turtle running, the check is done here and says so",
          j.get("folders", [{}])[0].get("checked_by") == "here" and j["folders"][0].get("checking") is False, j)
    sd0 = root / ".organism"
    hbs = list((W / "state").rglob("heartbeat.json"))
    statedir = next((d for d in (W / "state").rglob("folders.json")), None)
    sdp = statedir.parent if statedir else None
    if sdp:     # a live background turtle (this test's own pid, fresh beat) that does not answer: the app sees 'checking'
        (sdp / "heartbeat.json").write_text(json.dumps({"pid": os.getpid(), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                        time.gmtime())}))
        r = org("turtle", "folders", "check", "--json", extra={"ORGANISM_FOLDER_CHECK_WAIT": "1"})
        jc = js(r)
        check("folders: check asks the background turtle; while it has not answered the folder shows checking",
              r.returncode == 0 and jc.get("folders", [{}])[0].get("checking") is True
              and (sdp / "check_folders").is_file(), jc)
        (sdp / "heartbeat.json").unlink()
        (sdp / "check_folders").unlink()
    else:
        check("folders: turtle state dir found", False, [str(x) for x in hbs])
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".local" / "state").mkdir(parents=True)
    for bad, why in ((str(home), "whole home"), ("/", "system"), ("/usr/bin", "system"), (str(home / "Library" / "Mail"),
                     "Library"), (str(home / "nope"), "no folder"), ("relative/x", "full path"),
                     (str(W), "holds the home folder"), (str(home / ".config"), "app settings"),
                     (str(home / ".local" / "state"), "app settings")):
        r = org("turtle", "folders", "add", bad)
        check(f"folders: refused ({why}): {bad}", r.returncode == 2 and r.stderr.strip(), r.stdout + r.stderr)
    r = org("turtle", "folders", "add", str(home / "Desktop"), extra={"ORGANISM_TURN": "t-x"})
    check("folders: a member session cannot grant itself a folder", r.returncode != 0 and "owner" in r.stderr,
          r.stdout + r.stderr)
    check("folders: still only the one granted",
          [f["path"] for f in js(org("turtle", "folders", "--json"))["folders"]] == [str(taxes)])

    # OpenCode config for a turn: only allowed folders (+ the toolkit, to read its docs)
    def open_cfg(extra):
        r = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "pipes" / "open_config.py"), "local-cpu", "", str(root)],
                           env={**env, **extra}, capture_output=True, text=True)
        try:
            return json.loads(r.stdout.splitlines()[1])
        except (IndexError, ValueError):
            return {"_err": r.stdout + r.stderr}
    c0 = open_cfg({})
    check("open pipe: by default web tools on (the same in both run modes: audit 2026-12-14) and no folder rule",
          c0.get("tools", {}).get("websearch") is True and c0.get("tools", {}).get("webfetch") is True
          and "permission" not in c0, c0)
    c00 = open_cfg({"ORGANISM_WEB_SEARCH": "0", "ORGANISM_WEB_FETCH": "0"})
    check("open pipe: switched off by the owner -> web tools off", c00.get("tools", {}).get("websearch") is False
          and c00.get("tools", {}).get("webfetch") is False, c00.get("tools"))
    allowed = json.dumps([str(root), str(taxes), "/tmp"])
    c1 = open_cfg({"ORGANISM_WEB_SEARCH": "1", "ORGANISM_WEB_FETCH": "1", "ORGANISM_ALLOWED_DIRS": allowed})
    ext = (c1.get("permission") or {}).get("external_directory") or {}
    check("open pipe: web search + web pages on when allowed", c1["tools"]["websearch"] is True
          and c1["tools"]["webfetch"] is True, c1.get("tools"))
    check("open pipe: other folders refused, granted ones and the turtle's own allowed (with subfolders)",
          list(ext)[0] == "*" and ext["*"] == "deny" and ext.get(str(taxes) + "/*") == "allow"
          and ext.get(str(root) + "/*") == "allow" and ext.get(str(home / "Desktop") + "/*") is None, ext)
    sh = subprocess.run(["bash", "-c", f'source "{KIT}/lib/pipes/open.sh"; build_cmd_open x "hi" "{root}" local-cpu '
                         '&& printf "%s\\n" "${DISPATCH_CMD[@]}"'], env={**env, "ORGANISM_WEB_SEARCH": "1"},
                        capture_output=True, text=True)
    check("open pipe: web search on -> OpenCode's search tool switched on (OPENCODE_ENABLE_EXA=1)",
          "OPENCODE_ENABLE_EXA=1" in sh.stdout.splitlines(), sh.stdout[-300:] + sh.stderr[-300:])
    sh = subprocess.run(["bash", "-c", f'source "{KIT}/lib/pipes/open.sh"; build_cmd_open x "hi" "{root}" local-cpu '
                         '&& printf "%s\\n" "${DISPATCH_CMD[@]}"'], env={**env, "ORGANISM_WEB_SEARCH": "0"},
                        capture_output=True, text=True)
    check("open pipe: web search off -> not switched on", "OPENCODE_ENABLE_EXA=1" not in sh.stdout and sh.returncode == 0,
          sh.stdout[-300:] + sh.stderr[-300:])

    sys.path.insert(0, str(KIT / "core" / "turtle"))
    sys.path.insert(0, str(KIT / "lib"))
    for k in ("WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_TURN"):
        os.environ.pop(k, None)
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR",
                                           "ORGANISM_ROOT")})
    os.environ["TMPDIR"] = str(W / "tmp")
    (W / "tmp").mkdir()
    import importlib
    import access
    importlib.reload(access)
    access.TEMP_DIRS = []           # this test's folders live under /tmp, which a turn may always use
    import turtle as T
    sd = T.sdir(root)
    prof = access.sandbox_profile(sd, root, KIT)
    check("sandbox: writes refused outside allowed folders (organism, granted, temp, tool caches)",
          "(deny file-write* (require-not (require-any" in prof and f'(subpath "{root}")' in prof
          and f'(subpath "{taxes}")' in prof, prof)
    data = Path(env["SEEDLING_DATA_HOME"])
    check("sandbox: the toolkit's data folder (model engines run outside the sandbox) is not writable, its browser is",
          f'(subpath "{home / ".local" / "share"}")' not in prof and f'(subpath "{data / "browser"}")' in prof
          and f'(subpath "{home / ".local" / "share" / "opencode"}")' in prof, prof)
    check("sandbox: credentials and app data unreadable (.netrc, .config except OpenCode's, Application Support)",
          f'(subpath "{home / ".netrc"}")' in prof and
          f'(require-all (subpath "{home / ".config"}") (require-not (subpath "{home / ".config" / "opencode"}")))' in prof
          and f'(subpath "{home / "Library" / "Application Support"}")' in prof, prof)
    check("sandbox: a turn cannot write the turtle's own state (folders, loops, capabilities)",
          f'(deny file-write* (subpath "{sd.resolve().parent.parent}"))' in prof, prof)
    check("sandbox: Documents unreadable except the granted Taxes folder; Desktop unreadable",
          f'(require-all (subpath "{home / "Documents"}") (require-not (subpath "{taxes}")))' in prof
          and f'(subpath "{home / "Desktop"}")' in prof.split("deny file-read* file-write* (require-any")[-1], prof)
    xs = Path(env["XDG_STATE_HOME"])
    check("sandbox: OpenCode's folders follow XDG_STATE_HOME (bench v2: EPERM on $XDG_STATE_HOME/opencode)",
          f'(subpath "{xs / "opencode"}")' in prof and f'(subpath "{xs}")' not in prof, prof)
    access.make_tool_dirs()
    check("sandbox: the tool folders exist before a turn (the sandbox allows writing inside them, not making parents)",
          all(d.is_dir() for d in (home / ".config" / "opencode", home / ".local" / "share" / "opencode",
                                   xs / "opencode", home / ".npm"))
          and not (home / ".bun").exists(), sorted(os.listdir(home)))
    check("sandbox: not used off macOS", access.sandbox_prefix(sd, root, KIT, True) == [] if sys.platform != "darwin"
          else True)
    check("refused path -> the folder to offer", access.which_folder(str(home / "Desktop" / "a.txt"), sd, root)
          == str(home / "Desktop") and access.which_folder(str(taxes / "x.pdf"), sd, root) is None
          and access.which_folder("/etc/hosts", sd, root) is None,
          [access.which_folder(str(home / "Desktop" / "a.txt"), sd, root), access.which_folder("/etc/hosts", sd, root)])

    # ---------------------------------------------------------------- capabilities
    j = js(org("turtle", "capabilities", "--json"))
    caps = {c["id"]: c for c in j.get("capabilities", [])}
    check("capabilities: listed with plain status", {"files", "commands", "web_search", "web_fetch", "browser",
          "pictures", "own_browser", "notifications"} <= set(caps) and caps["web_search"]["status"] == "works"
          and caps["notifications"]["status"] == "not_on_this_mac" and caps["notifications"]["can_switch"] is False, j)
    r = org("turtle", "capabilities", "off", "web_search")
    caps = {c["id"]: c for c in js(r).get("capabilities", [])}
    check("capabilities: web search switched off", r.returncode == 0 and caps["web_search"]["on"] is False
          and caps["web_search"]["status"] == "off", r.stdout + r.stderr)
    check("capabilities: the turtle reads it", access.caps_on(sd)["web_search"] is False)
    r = org("turtle", "capabilities", "on", "notifications")
    check("capabilities: one that cannot be switched is refused", r.returncode == 2, r.stdout + r.stderr)
    org("turtle", "capabilities", "on", "web_search")

    # ---------------------------------------------------------------- loops
    import loops as L
    check("loops: schedules in plain words", [L.describe(L.parse_every(x)) for x in
                                              ("30m", "hourly", "2h", "daily@08:00", "weekdays@8:30")]
          == ["Every 30 minutes", "Every hour", "Every 2 hours", "Every day at 08:00", "Weekdays at 08:30"])
    for bad in ("1m", "sometimes", "daily@25:00", "0h"):
        try:
            L.parse_every(bad)
            ok = False
        except ValueError:
            ok = True
        check(f"loops: refused schedule '{bad}'", ok)
    r = org("turtle", "loops", "add", "--every", "30m", "--name", "BTC check", "--", "check", "BTC", "price", "movements")
    lp = js(r).get("loop") or {}
    check("loops: added (name, words, on, next run in about 30 min)", r.returncode == 0 and lp.get("name") == "BTC check"
          and lp.get("task") == "check BTC price movements" and lp.get("schedule") == "Every 30 minutes"
          and lp.get("on") is True and lp.get("next_in_min") in (29, 30), r.stdout + r.stderr)
    lid = lp.get("id", "?")
    r = org("turtle", "loops", "add", "--every", "1h", "--", "x", extra={"ORGANISM_TURN": "t-x"})
    check("loops: a member session cannot add one", r.returncode != 0, r.stdout + r.stderr)
    r = org("turtle", "loops", "add", "--every", "hourly", "--name=-quiet one", "--notify", "off", "--", "y")
    q1 = js(r).get("loop") or {}
    check("loops: add takes --name=<N> (leading '-') and --notify off", r.returncode == 0
          and q1.get("name") == "-quiet one" and q1.get("notify") is False, r.stdout + r.stderr)
    r = org("turtle", "loops", "remove", q1.get("id", "?"))
    check("loops: removed", r.returncode == 0 and js(r).get("removed") == q1.get("id"), r.stdout + r.stderr)
    oid = json.loads((root / ".organism" / "organism.json").read_text())["id"]
    owner_q = W / "state" / "organism" / oid / "turtle" / "requests"      # the owner's private queue (review M10)
    reqs = lambda: sorted(owner_q.glob("*.json"))      # noqa: E731
    n0 = len(reqs())
    r = org("turtle", "loops", "run-now", lid)
    after = reqs()
    q = json.loads(after[-1].read_text()) if after else {}
    check("loops: run now queues one owner request with the loop's task (its own kind: below your own tasks)",
          r.returncode == 0 and len(after) == n0 + 1 and q.get("why") == "check BTC price movements"
          and q.get("kind") == "owner_loop" and q.get("urgency") is None and q.get("loop_id") == lid,
          [r.stdout, r.stderr, q])
    r = org("turtle", "loops", "run-now", lid)
    lp = js(r).get("loop") or {}
    check("loops: never two of the same loop: run now while it waits says skipped (nothing new queued)",
          len(reqs()) == n0 + 1 and lp.get("last_result") == "skipped_busy" and lp.get("skipped") is True
          and lp.get("last_skipped_at"), [lp, len(reqs())])
    lp2 = next((x for x in js(org("turtle", "loops", "--json")).get("loops", []) if x.get("id") == lid), {})
    check("loops: the list still shows the waiting run (queued)", lp2.get("last_result") == "queued", lp2)
    # the waiting run finishes (moved to done, as the turtle does)
    f = after[-1]
    (f.parent / "done").mkdir(exist_ok=True)
    qq = json.loads(f.read_text())
    qq.update(outcome="ok", turn_id="t1", ended_at="2026-12-14T10:00:00Z")
    (f.parent / "done" / f.name).write_text(json.dumps(qq))
    f.unlink()
    rows = {x["id"]: x for x in js(org("turtle", "loops", "--json")).get("loops", [])}
    check("loops: the last result shows (done, when it ended)", rows.get(lid, {}).get("last_result") == "done"
          and rows[lid].get("last_result_at") == "2026-12-14T10:00:00Z", rows.get(lid))
    st0 = js(org("turtle", "app-state"))
    lrows = [x for x in st0.get("requests", []) if x.get("loop_id") == lid]
    check("feed: a loop with notifications on shows its latest run once, marked as the loop's",
          len(lrows) == 1 and lrows[0].get("loop_name") == "BTC check", st0.get("requests"))
    org("turtle", "loops", "edit", lid, "--notify", "off")
    st0 = js(org("turtle", "app-state"))
    check("feed: notifications off -> the loop's runs stay out of your requests (Loops tab only)",
          not [x for x in st0.get("requests", []) if x.get("loop_id") == lid], st0.get("requests"))
    qq2 = dict(qq, outcome="stopped", turn_id="t2")
    (f.parent / "done" / f.name).write_text(json.dumps(qq2))
    with open(owner_q.parent / "turns.jsonl", "a") as fh:
        fh.write(json.dumps({"turn_id": "t2", "outcome": "stopped", "stopped_by_you": True, "reason": "You stopped it."}) + "\n")
    rows = {x["id"]: x for x in js(org("turtle", "loops", "--json")).get("loops", [])}
    check("loops: a run you stopped shows 'stopped', not 'failed'", rows.get(lid, {}).get("last_result") == "stopped",
          rows.get(lid))
    qq3 = dict(qq, outcome="failed", turn_id="t3")
    (f.parent / "done" / f.name).write_text(json.dumps(qq3))
    with open(owner_q.parent / "turns.jsonl", "a") as fh:
        fh.write(json.dumps({"turn_id": "t3", "outcome": "failed", "reason": "The model stopped answering.",
                             "log_tail": ["line a"], "needs_folder": str(home / "Desktop")}) + "\n")
    rows = {x["id"]: x for x in js(org("turtle", "loops", "--json")).get("loops", [])}
    x3 = rows.get(lid, {})
    check("loops: a failed run says why in the Loops tab (reason, details, the folder it wanted)",
          x3.get("last_result") == "failed" and x3.get("last_reason") == "The model stopped answering."
          and x3.get("last_details") == ["line a"] and x3.get("last_needs_folder") == str(home / "Desktop")
          and x3.get("last_reason_kind") == "folder_not_granted" and x3.get("last_turn_id") == "t3", x3)
    (f.parent / "done" / f.name).write_text(json.dumps(qq))
    # due after a long sleep: one catch-up run, next from now
    lps = L.load(sd)
    for x in lps:
        x["next_run_at"] = "2026-12-01T00:00:00Z"
        x["last_result"] = None
    L.save(sd, lps)
    q1 = T.run_due_loops(root)
    q2 = T.run_due_loops(root)
    nxt = L._ts(L.load(sd)[0]["next_run_at"])
    check("loops: after missed runs (Mac asleep), one catch-up, then on schedule from now",
          len(q1) == 1 and q2 == [] and nxt and 0 < nxt - time.time() <= 30 * 60 + 5
          and (nxt - L._ts("2026-12-01T00:00:00Z")) % 1800 == 0, [len(q1), q2, nxt])     # (on its own 30-min times)
    lps = L.load(sd)
    raw = json.loads((sd / "loops.json").read_text())
    raw["loops"].append({"id": "l-bad", "name": "bad", "task": "x", "every_min": "30", "on": True,
                         "next_run_at": "2026-12-01T00:00:00Z"})
    (sd / "loops.json").write_text(json.dumps(raw))
    r = org("turtle", "loops", "--json")
    check("loops: a damaged record is set aside; the others still list", r.returncode == 0
          and [x["id"] for x in js(r).get("loops", [])] == [lid], r.stdout[-300:] + r.stderr[-300:])
    L.save(sd, lps)
    r = org("turtle", "loops", "off", lid)
    check("loops: switched off", (js(r).get("loop") or {}).get("on") is False, r.stdout + r.stderr)
    lps = L.load(sd)
    lps[0]["next_run_at"] = "2026-12-01T00:00:00Z"
    L.save(sd, lps)
    check("loops: an off loop does not run when due", T.run_due_loops(root) == [])
    r = org("turtle", "loops", "edit", lid, "--every", "daily@07:15", "--on", "--name", "Morning BTC", "--", "summarise BTC")
    lp = js(r).get("loop") or {}
    check("loops: edit schedule, name, task; back on", lp.get("schedule") == "Every day at 07:15"
          and lp.get("name") == "Morning BTC" and lp.get("task") == "summarise BTC" and lp.get("on") is True, r.stdout + r.stderr)
    r = org("turtle", "loops", "remove", lid)
    check("loops: removed", r.returncode == 0 and js(org("turtle", "loops", "--json")).get("loops") == [], r.stdout + r.stderr)
    r = org("turtle", "loops", "edit", "l-nope", "--name", "x")
    check("loops: unknown id is a plain refusal", r.returncode == 2 and "no loop" in r.stderr, r.stderr)

    # ---------------------------------------------------------------- files (artifacts)
    import turtle_files as A
    (root / "notes").mkdir(exist_ok=True)
    (root / "notes" / "summary.md").write_text("x")
    (taxes / "2026.csv").write_text("a,b")
    (home / "Desktop" / "secret.txt").write_text("no")
    log = W / "turn.jsonl"
    ev = lambda tool, inp, status="completed": json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": tool,  # noqa: E731
                                                                                     "state": {"status": status, "input": inp}}})
    log.write_text("\n".join([
        ev("write", {"filePath": "notes/summary.md", "content": "x"}),
        ev("edit", {"filePath": str(taxes / "2026.csv")}),
        ev("write", {"filePath": str(home / "Desktop" / "secret.txt")}),
        ev("write", {"filePath": str(root / "notes" / "never.md")}, status="error"),
        ev("read", {"filePath": str(root / "notes" / "summary.md")}),
        json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "write", "state": {"status": "error",
                    "input": {"filePath": str(home / "Desktop" / "secret.txt")},
                    "error": "The user has specified a rule which prevents you from using this directory"}}}),
    ]) + "\n")
    items = A.from_log(log, root)
    n = A.record(sd, items, access.allowed_roots(sd, root), {"turn_id": "t9", "member": "root", "request": "r9",
                                                            "title": "Sort my taxes"})
    g = A.listing(sd)
    paths = {f["path"]: f for f in g[0]["files"]} if g else {}
    check("files: what the turn wrote and edited, from its own log", n == 2 and g and g[0]["title"] == "Sort my taxes"
          and str(root / "notes" / "summary.md") in paths and paths.get(str(taxes / "2026.csv"), {}).get("action") == "edited",
          g)
    check("files: nothing outside its folders (Desktop), nothing that failed, nothing only read",
          str(home / "Desktop" / "secret.txt") not in paths and str(root / "notes" / "never.md") not in paths, paths)
    r = org("turtle", "files", "--json")
    gj = js(r).get("groups") or []
    check("files: listed for the app, newest first, grouped by task", r.returncode == 0 and gj and gj[0]["title"]
          == "Sort my taxes" and all(f["exists"] for f in gj[0]["files"]), r.stdout[-400:] + r.stderr)
    (root / "notes" / "summary.md").unlink()
    gj = js(org("turtle", "files", "--json")).get("groups") or []
    check("files: a file removed since is shown as no longer there",
          any(f["name"] == "summary.md" and f["exists"] is False for f in gj[0]["files"]), gj)
    # Files tab paging (owner 2026-12-17): a page looks at (stats) only the files it lists
    shots = [str(root / "shots" / f"s{i:03}.png") for i in range(45)]
    (root / "shots").mkdir(exist_ok=True)
    for x in shots:
        Path(x).write_bytes(b"png")
    A.record(sd, [(x, "created") for x in shots], access.allowed_roots(sd, root),
             {"turn_id": "t10", "member": "root", "request": "r10", "title": "Take screenshots"})
    import os as _os
    seen = []
    _real = _os.stat
    _os.stat = lambda p, *a, **k: (seen.append(p), _real(p, *a, **k))[1]
    try:
        pg = A.listing(sd, 200, 21)
    finally:
        _os.stat = _real
    check("files: a page of 21 lists 21 files, newest task first, and stats only those",
          sum(len(x["files"]) for x in pg) == 21 and pg[0]["title"] == "Take screenshots" and len(seen) <= 21,
          (sum(len(x["files"]) for x in pg), len(seen)))
    rj = org("turtle", "files", "--json", "--files", "21")
    n21 = sum(len(x["files"]) for x in (js(rj).get("groups") or []))
    check("files: CLI --files caps the listing", rj.returncode == 0 and n21 == 21, rj.stdout[-300:] + rj.stderr)
    check("files: no cap lists every file", sum(len(x["files"]) for x in A.listing(sd)) >= 46)
    snap0 = A.snapshot([root, taxes])
    (taxes / "chart.png").write_bytes(b"png")
    (taxes / "2026.csv").write_text("a,b,c")
    ch = dict(A.changed_since(snap0, [root, taxes]))
    check("files: what commands wrote (no tool call) is found by comparing the folders",
          ch.get(str(taxes / "chart.png")) == "created" and ch.get(str(taxes / "2026.csv")) == "edited", ch)
    check("files: the app's count reads no file of yours", T.artifacts.count(sd) == len(
          (sd / "artifacts.jsonl").read_text().splitlines()))
    gitlog = W / "turn_git.jsonl"
    gitlog.write_text(json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "bash", "state": {
        "status": "completed", "input": {"command": f"cd {home / 'Projects'} && git push"},
        "output": "git@github.com: Permission denied (publickey)."}}}) + "\n")
    (home / "Projects").mkdir()
    check("refused folder: a 'Permission denied' from git push is not a folder refusal",
          T.refused_folder(root, str(gitlog)) is None, T.refused_folder(root, str(gitlog)))
    nf = T.refused_folder(root, str(log))
    check("refused folder: the Desktop is offered (Allow Desktop)", nf == str(home / "Desktop"), nf)
    ew = T.ended_why(root, {"pipe": "open"}, "ok", 0, str(log), time.time())
    check("refused folder: recorded on a turn that otherwise finished", ew.get("needs_folder") == str(home / "Desktop"), ew)
    st = js(org("turtle", "app-state"))
    check("app-state: counts for the tabs", st.get("loops_on") == 0 and st.get("files_total") >= 1,
          {k: st.get(k) for k in ("loops_on", "files_total", "_raw")})

    r = org("browser", "check", "https://example.com", extra={"ORGANISM_CAP_BROWSER": "0", "BROWSER_AUTO_SETUP": "0"})
    check("browser off: a turn's browser command is refused in plain words",
          r.returncode == 5 and "turned the browser off" in r.stderr, r.stderr[-300:])
    r = org("image", "ask", "--prompt", "a turtle", extra={"ORGANISM_CAP_PICTURES": "0"})
    check("pictures off: a turn cannot ask for a picture", r.returncode != 0 and "turned pictures off" in r.stderr,
          r.stdout[-200:] + r.stderr[-300:])

    import turtle_files as TF          # noqa: E402
    check("files: exists is true / false for files it may look at", TF.exists(str(taxes)) is True
          and TF.exists(str(home / "gone.txt")) is False)
    import access as AC                # noqa: E402
    old_home = AC.HOME
    AC.HOME = home
    try:
        wf = AC.which_folder(str(home / "Library" / "Mail" / "x"), Path(sdp or W), root)
    finally:
        AC.HOME = old_home
    check("refused folder: never offers 'Allow Library' (it could not be granted)", wf is None, wf)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
