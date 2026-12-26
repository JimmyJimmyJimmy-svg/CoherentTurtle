#!/usr/bin/env python3
"""Turtle 0.2 M1 Artifacts: finished outputs instead of every file written (owner 2026-12-23: "get rid of the folder
noise ... replace it with finished outputs of whatever the turtle made, be it a video, a picture, an app").

  - kinds come from content (magic bytes, zip structure, text shape), a name that disagrees is warned about
  - a turn that writes 40 files gives 1-3 artifacts: its declared main result, apps it registered, the film it rendered
  - pictures from the picture step are artifacts; WIP images are not
  - promote / demote are the person's (refused inside a task); demote keeps the file
  - old turns' main results and pictures are migrated once, dated when they were made
  - listing: newest first, Mine / Shared with me, a revoked app is not listed, a deleted file says so

Hermetic: temp organism, HOME and state; no loop, no AI session, no network.
  python3 tests/runtime/test_artifacts_020.py
"""
from __future__ import annotations

import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "turtle"))
sys.path.insert(0, str(KIT / "lib"))
W = Path(tempfile.mkdtemp(prefix="test-artifacts-020-")).resolve()
FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail="") -> None:
    global N
    N += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"\n       {str(detail)[:800]}"))
    if not cond:
        FAILS.append(name)


def mk(p: Path, data: bytes | str) -> str:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return str(p)


def zip_with(p: Path, names: list[str]) -> str:
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        for n in names:
            z.writestr(n, "x")
    return str(p)


def kinds() -> None:
    import artifact_ledger as L
    d = W / "kinds"
    cases = {
        "a.png": (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, "image"),
        "b.jpg": (b"\xff\xd8\xff\xe0" + b"\0" * 20, "image"),
        "c.mp4": (b"\0\0\0\x18ftypisom" + b"\0" * 20, "video"),
        "c2.mov": (b"\0\0\0\x14ftypqt  " + b"\0" * 20, "video"),
        "d.webm": (b"\x1a\x45\xdf\xa3" + b"\0" * 20, "video"),
        "e.pdf": (b"%PDF-1.7\n", "document"),
        "f.md": ("# Plan\n\nWords.", "document"),
        "g.csv": ("a,b\n1,2\n", "table"),
        "h.json": ('[{"a": 1}]', "table"),
        "h2.json": ('{"config": true}', "other"),
        "i.html": ("<!doctype html><title>x</title>", "app"),
        "j.svg": ('<svg xmlns="http://www.w3.org/2000/svg"/>', "app"),
        "j2.md": ("BM notes for the board", "document"),
        "j3.txt": ("ID3 tags explained", "document"),
        "j4.csv": ("FORM,name\n1,a\n", "table"),
        "j5.md": ("<html>notes about markup</html>", "document"),
        "k.py": ("print('hi')\n", "other"),
        "l.mp3": (b"ID3\x04" + b"\0" * 20, "audio"),
        "m.wav": (b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 10, "audio"),
        "n.heic": (b"\0\0\0\x18ftypheic" + b"\0" * 20, "image"),
        "o.m4a": (b"\0\0\0\x18ftypM4A " + b"\0" * 20, "audio"),
        "p.bin": (b"\x00\x01\x02\x03", "other"),
    }
    for name, (data, want) in cases.items():
        got = L.sniff(mk(d / name, data))
        check(f"kind: {name} is {want}", got == want, got)
    check("kind: a .docx (word/document.xml) is a document",
          L.sniff(zip_with(d / "r.docx", ["word/document.xml", "[Content_Types].xml"])) == "document")
    check("kind: an .xlsx (xl/) is a table", L.sniff(zip_with(d / "s.xlsx", ["xl/workbook.xml"])) == "table")
    check("kind: a plain zip is other", L.sniff(zip_with(d / "t.zip", ["a.txt"])) == "other")
    fake = mk(d / "movie.mp4", b"\x89PNG\r\n\x1a\n" + b"\0" * 20)
    k = L.sniff(fake)
    check("kind: a picture named .mp4 is an image, with a warning", k == "image" and "video" in
          (L.kind_warning(fake, k) or ""), (k, L.kind_warning(fake, k)))
    check("kind: no warning when name and content agree", L.kind_warning(str(d / "a.png"), "image") is None)
    bad = mk(d / "broken.pdf", b"")
    check("kind: an empty .pdf is warned about in plain words",
          L.kind_warning(bad, L.sniff(bad)) == "its name says document, but what is inside is not one",
          L.kind_warning(bad, L.sniff(bad)))
    os.symlink(d / "a.png", d / "link.png")
    check("kind: a link is not followed", L.sniff(str(d / "link.png")) == "other" and
          L.file_row(str(d / "link.png"), "promoted") is None)


def from_turn() -> None:
    import artifact_ledger as L
    import turtle_files as TF
    sd = W / "state1"
    root = W / "org1"
    proj = root / "members" / "maker" / "site"
    before = TF.snapshot([root]) if root.exists() else {}
    items = []
    for i in range(36):             # WIP: code, notes, screenshots of checks, storyboard stills
        items.append((mk(proj / f"src/part{i}.js", f"// {i}"), "created"))
    items.append((mk(proj / "shots/check1.png", b"\x89PNG\r\n\x1a\n"), "created"))
    items.append((mk(proj / "notes.md", "wip"), "created"))
    items.append((mk(proj / "node_modules/x/movie.mp4", b"\0\0\0\x18ftypisom"), "created"))
    mk(root / "members" / "maker" / "film" / "video.json", "{}")
    video = mk(root / "members" / "maker" / "film" / "out" / "video.mp4", b"\0\0\0\x18ftypisom" + b"\0" * 64)
    items.append((video, "created"))
    clip = mk(root / "members" / "maker" / "clips" / "stock1.mp4", b"\0\0\0\x18ftypisom" + b"\0" * 64)
    items.append((clip, "created"))
    draft = mk(root / "members" / "maker" / "film" / "out" / "draft.mp4", b"\0\0\0\x18ftypisom" + b"\0" * 64)
    items.append((draft, "created"))
    report = mk(proj / "REPORT.md", "# Report\n")
    items.append((report, "created"))
    check("turn: 40+ files written", len(items) >= 40, len(items))
    final = f"Done.\n\nMain result: {report}\n"
    files = TF.ranked(items, [root])
    main, kind = TF.main_result(final, files, [], [root])
    apps = [{"id": "ap1", "name": "Storyboard", "url": "http://127.0.0.1:4100/", "created_at": "2026-12-24T10:00:01Z"},
            {"id": "ap0", "name": "Old app", "url": "http://127.0.0.1:4099/", "created_at": "2026-12-01T00:00:00Z"}]
    n = L.from_turn(sd, main=main, main_kind=kind, items=items, before=set(before), apps=apps, roots=[root],
                    meta={"turn_id": "t1", "from_task": "Make a site", "request": "r1",
                          "made_at": "2026-12-01T00:00:00Z"}, started_at="2026-12-24T10:00:00Z")
    out = L.listing(sd, apps)
    got = {r.get("path") or r.get("app_id"): r for r in out["artifacts"]}
    check("turn: 40 files -> 1-3 artifacts (main result, app made during the turn, the rendered video)",
          n == 3 and set(got) == {report, "ap1", video}, sorted(got))
    check("turn: main result is a document, why main_result, from its task",
          got.get(report, {}).get("kind") == "document" and got[report].get("why") == "main_result"
          and got[report].get("from_task") == "Make a site", got.get(report))
    check("turn: the app resolves to its address", got.get("ap1", {}).get("url") == "http://127.0.0.1:4100/"
          and got["ap1"].get("kind") == "app")
    check("turn: an app made before the turn is not added", "ap0" not in got)
    check("turn: a video the task downloaded is a work file (only the video tool's render counts)", clip not in got)
    check("turn: a draft render is a work file", draft not in got)
    guess, gk = TF.main_result("Done, all good.", files, [], [root])
    dm = TF.declared_main("Done, all good.", [], [root])
    check("turn: no Main result line -> the feed's Open still guesses, but nothing is declared",
          guess and dm == (None, None), (guess, dm))
    check("turn: sha256 + bytes recorded for a file", len(got[video].get("sha256") or "") == 64
          and got[video].get("bytes") == os.path.getsize(video))
    # a later turn that edits the same main result: one artifact, newer
    n2 = L.from_turn(sd, main=report, main_kind="file", items=[(report, "edited")], before=None, apps=apps,
                     roots=[root], meta={"turn_id": "t2", "from_task": "Fix the report", "request": "r2"})
    out = L.listing(sd, apps)
    check("turn: the same file again is one artifact, now newest", n2 == 1 and out["total"] == 3
          and out["artifacts"][0].get("path") == report and out["artifacts"][0].get("turn_id") == "t2",
          [(r.get("path"), r.get("turn_id")) for r in out["artifacts"]])
    outside = mk(W / "elsewhere" / "x.md", "x")
    L.from_turn(sd, main=outside, main_kind="file", items=[], before=None, apps=[], roots=[root], meta={"request": "r3"})
    check("turn: a main result outside its folders is not an artifact",
          all(r.get("path") != outside for r in L.listing(sd, apps)["artifacts"]))
    code = mk(proj / "tool.py", "print(1)\n")
    verdict = mk(proj / "VERDICT.md", "# pass\n")
    L.from_turn(sd, main=code, main_kind="file", items=[], before=None, apps=[], roots=[root], meta={"request": "r4"})
    L.from_turn(sd, main=verdict, main_kind="file", items=[], before=None, apps=[], roots=[root], meta={})
    got2 = [r.get("path") for r in L.listing(sd, apps)["artifacts"]]
    check("turn: a code file as main result is a work file, not an artifact", code not in got2, got2)
    check("turn: a turn without a task (a checker, a member's own work) adds no main result", verdict not in got2, got2)
    c0 = L.count(sd)
    rid = next(r["id"] for r in L.listing(sd, apps)["artifacts"] if r.get("path") == report)
    L.demote(sd, rid)
    L.from_turn(sd, main=report, main_kind="file", items=[], before=None, apps=[], roots=[root], meta={"request": "r5"})
    check("turn: what the person removed is not put back by a later turn",
          all(r.get("path") != report for r in L.listing(sd, apps)["artifacts"]))
    L.promote(sd, report)
    check("turn: Add a file brings it back", any(r.get("path") == report for r in L.listing(sd, apps)["artifacts"]))
    check("count: the same artifact again is not new (badge)", L.count(sd) == c0, (c0, L.count(sd)))
    fut = mk(proj / "FUTURE.md", "# x\n")
    L.from_turn(sd, main=fut, main_kind="file", items=[], before=None, apps=[], roots=[root],
                meta={"request": "r6", "made_at": "9999-01-01T00:00:00Z"})
    r = next(r for r in L.listing(sd, apps)["artifacts"] if r.get("path") == fut)
    check("dates: a row is never dated in the future (would stay on top)", r["made_at"] <= L.now(), r["made_at"])
    # revoked app and deleted file
    apps[0]["revoked"] = True
    os.unlink(video)
    out = L.listing(sd, apps)
    rows = {r.get("path") or r.get("app_id"): r for r in out["artifacts"]}
    check("listing: a revoked app is not listed", "ap1" not in rows)
    check("listing: a deleted file says so", rows.get(video, {}).get("exists") is False)
    # picture step
    pic = mk(root / "members" / "maker" / "images" / "20261224T101010Z-a-red-fox.png", b"\x89PNG\r\n\x1a\n")
    L.add_picture(sd, pic, "Picture: a red fox", {"turn_id": "img1", "from_task": "Draw a fox"})
    r = next(r for r in L.listing(sd, apps)["artifacts"] if r.get("path") == pic)
    check("picture: an artifact, kind image, titled from its prompt", r["kind"] == "image" and r["why"] == "picture"
          and r["title"] == "Picture: a red fox", r)


def person_actions() -> None:
    import artifact_ledger as L
    sd = W / "state2"
    f = mk(W / "mine" / "Budget 2027.xlsx", b"")
    os.unlink(f)
    zip_with(Path(f), ["xl/workbook.xml"])
    r = L.promote(sd, f)
    rows = L.listing(sd, [])["artifacts"]
    check("promote: the person's file is listed, promoted, kind table, title from its name",
          len(rows) == 1 and rows[0]["promoted"] and rows[0]["kind"] == "table" and rows[0]["title"] == "Budget 2027",
          rows)
    check("demote: taken off the list, the file kept", L.demote(sd, r["id"]) and L.listing(sd, [])["total"] == 0
          and os.path.isfile(f))
    check("demote: an unknown id is refused", not L.demote(sd, "a_nope"))
    L.promote(sd, f)
    check("promote again after demote: back on the list", L.listing(sd, [])["total"] == 1)
    ex = mk(W / "mine" / "run.command", "#!/bin/sh\n")
    try:
        L.promote(sd, ex)
        ok = False
    except ValueError:
        ok = True
    check("promote: a launcher is refused (opening it would run it)", ok)
    x = mk(W / "mine" / "tool", "#!/bin/sh\n")
    os.chmod(x, 0o755)
    try:
        L.promote(sd, x)
        ok = False
    except ValueError:
        ok = True
    check("promote: an executable file is refused", ok)
    # shared rows (M2/M3 write them; one record type): filter
    L._append(sd, [{"op": "add", "id": "a_shared1", "key": "q:abc", "kind": "document", "title": "Their notes",
                    "path": f, "made_at": "2026-12-24T00:00:00Z", "origin": "shared",
                    "shared_by": {"name": "Ann's turtle", "fingerprint": "ab12"}, "promoted": False, "why": "received"}])
    sh = L.listing(sd, [], which="shared")["artifacts"]
    mine = L.listing(sd, [], which="mine")["artifacts"]
    check("filter: Shared with me lists only received, with the sharer's name",
          [r["id"] for r in sh] == ["a_shared1"] and sh[0]["shared_by"]["name"] == "Ann's turtle", sh)
    check("filter: Mine excludes received", all(r.get("origin") == "own" for r in mine) and len(mine) == 1, mine)
    L._append(sd, [{"op": "add", "id": "a_bad", "kind": "virus", "title": "x", "path": f}])
    check("ledger: an unknown kind is ignored", all(r["id"] != "a_bad" for r in L.listing(sd, [])["artifacts"]))
    check("count: monotone adds (the app badge)", L.count(sd) >= 3)
    check("ledger: private mode 600", (os.stat(L.path(sd)).st_mode & 0o777) == 0o600)


def migration() -> None:
    import artifact_ledger as L
    sd = W / "state3"
    sd.mkdir()
    m1 = mk(W / "org3" / "notes" / "plan.md", "# plan")
    pic = mk(W / "org3" / "members" / "a" / "images" / "20261201T000000Z-sunset.png", b"\x89PNG\r\n\x1a\n")
    wip = mk(W / "org3" / "notes" / "scratch.js", "x")
    (sd / "artifacts.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": "2026-12-01T00:00:00Z", "path": pic, "action": "created", "turn_id": "img9", "title": "Picture: sunset"},
        {"t": "2026-12-02T00:00:00Z", "path": wip, "action": "created", "turn_id": "t9", "title": "Plan the week"},
        {"t": "2026-12-02T00:00:00Z", "path": m1, "action": "created", "turn_id": "t9", "title": "Plan the week"},
    ]) + "\n")
    rq = [".organism/turtle/requests/r9.json"]
    turns = [{"turn_id": "t9", "ended_at": "2026-12-02T00:00:05Z", "main": m1, "main_kind": "file", "refs": rq},
             {"turn_id": "t10", "ended_at": "2026-12-03T00:00:00Z", "main": "http://127.0.0.1:4200/", "main_kind": "app",
              "refs": rq},
             {"turn_id": "t11", "ended_at": "2026-12-04T00:00:00Z", "main": str(W / "org3" / "gone.md"),
              "main_kind": "file", "refs": rq},
             {"turn_id": "t12", "ended_at": "2026-12-05T00:00:00Z", "main": wip, "main_kind": "file", "refs": rq},
             {"turn_id": "t13", "ended_at": "2026-12-06T00:00:00Z", "main": m1, "main_kind": "file", "refs": []}]
    guessed = mk(W / "org3" / "notes" / "guess.md", "# a ranked guess")
    turns.append({"turn_id": "t14", "ended_at": "2026-12-07T00:00:00Z", "main": guessed, "main_kind": "file",
                  "refs": rq})
    apps = [{"id": "ap9", "name": "Quiz", "url": "http://127.0.0.1:4200/", "created_at": "2026-11-01T00:00:00Z"},
            {"id": "ap8", "name": "Old tool", "url": "http://127.0.0.1:4201/", "created_at": "2026-11-02T00:00:00Z"},
            {"id": "ap7", "name": "Gone", "url": "http://127.0.0.1:4202/", "created_at": "2026-11-03T00:00:00Z",
             "revoked": True}]
    said = {"t9": (m1, "file"), "t10": ("http://127.0.0.1:4200/", "app"), "t11": (str(W / "org3" / "gone.md"), "file"),
            "t12": (wip, "file"), "t13": (m1, "file")}
    n = L.migrate(sd, turns, apps, lambda t: said.get(t["turn_id"], (None, None)))
    out = L.listing(sd, apps)
    ids = [r.get("path") or r.get("app_id") for r in out["artifacts"]]
    check("migrate: declared results + pictures + registered apps; not WIP, not guesses, not gone, not revoked",
          set(ids) == {m1, pic, "ap9", "ap8"} and wip not in ids and guessed not in ids, ids)
    check("migrate: dated when made (newest first)", ids == ["ap9", m1, pic, "ap8"], ids)
    check("migrate: nothing hashed while the app waits", all(r.get("sha256") is None for r in out["artifacts"]))
    check("migrate: the import is not counted as new (no badge after upgrade)", L.count(sd) == 0, L.count(sd))
    check("migrate: titled from the task", next(r for r in out["artifacts"] if r.get("path") == m1)["from_task"]
          == "Plan the week")
    import turtle_files as TF
    real = TF.exists
    TF.exists = lambda p: None             # as for ~/Documents on a Mac: never looked at during the import
    try:
        ghost = str(W / "org3" / "docs" / "Q3 plan.pdf")
        got = TF.declared_main(f"Main result: {ghost}", [], [W / "org3"], look=False)
        out_of = TF.declared_main("Main result: /etc/passwd.pdf", [], [W / "org3"], look=False)
        r = L.file_row(ghost, "migrated", None, {}, look=False)
    finally:
        TF.exists = real
    check("migrate: a declared result in a protected folder is taken without opening it",
          got == (ghost, "file") and out_of == (None, None) and r and r["kind"] == "document" and "bytes" not in r,
          (got, out_of, r))
    check("migrate: once only", L.migrate(sd, turns, apps) == 0 and L.listing(sd, apps)["total"] == 4)


def cli() -> None:
    home = W / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("ORGANISM_ROOT", "WATERING_DOMAIN", "ORGANISM_MEMBER", "ORGANISM_TURN", "ORGANISM_ALLOWED_DIRS")}
    env.update({"HOME": str(home), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "xstate"),
                "ORGANISM_MACHINE_DIR": str(W / "xstate" / "m"), "PYTHONDONTWRITEBYTECODE": "1"})
    root = W / "org"
    r = subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    env["ORGANISM_ROOT"] = str(root)

    def org(*args, extra=None):
        return subprocess.run([*organism_cmd.organism(KIT), *args], env={**env, **(extra or {})}, cwd=str(root),
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    r = org("turtle", "artifacts", "--json")
    j = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    check("cli: empty list, v2 shape", r.returncode == 0 and j.get("v") == 2 and j.get("artifacts") == []
          and j.get("more") is False, r.stdout[-300:] + r.stderr[-300:])
    f = mk(home / "Report.pdf", b"%PDF-1.4\n")
    r = org("turtle", "artifacts", "promote", f, "--json")
    j = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    aid = (j.get("artifact") or {}).get("id")
    check("cli: the person promotes a file", r.returncode == 0 and j.get("ok") and aid and
          j["artifact"]["kind"] == "document", r.stdout[-300:] + r.stderr[-300:])
    r = org("turtle", "artifacts", "promote", f, "--json", extra={"ORGANISM_MEMBER": "root", "ORGANISM_TURN": "t-x"})
    check("cli: a task cannot promote", r.returncode != 0 and "owner" in r.stderr, r.stderr[-300:])
    r = org("turtle", "artifacts", "demote", str(aid), extra={"ORGANISM_MEMBER": "root", "ORGANISM_TURN": "t-x"})
    check("cli: a task cannot demote", r.returncode != 0, r.stderr[-300:])
    r = org("turtle", "artifacts", "show", str(aid))
    check("cli: show one, with its hash", r.returncode == 0 and len(json.loads(r.stdout).get("sha256") or "") == 64,
          r.stdout[-300:] + r.stderr[-300:])
    r = org("turtle", "artifacts", "--which", "shared", "--json")
    check("cli: Shared with me is empty", r.returncode == 0 and json.loads(r.stdout)["artifacts"] == [])
    r = org("turtle", "artifacts", "demote", str(aid), "--json")
    check("cli: the person demotes", r.returncode == 0 and json.loads(r.stdout).get("ok") and os.path.isfile(f),
          r.stderr[-300:])
    r = org("turtle", "artifacts", "promote", str(W / "nope.txt"))
    check("cli: a missing file is refused in words", r.returncode == 2 and "not added" in r.stderr, r.stderr[-200:])
    st = json.loads(org("turtle", "app-state").stdout or "{}")
    check("app-state: artifacts_total for the tab badge", isinstance(st.get("artifacts_total"), int)
          and st["artifacts_total"] >= 1, {k: st.get(k) for k in ("artifacts_total", "files_total")})
    r = org("turtle", "files", "--json")
    check("cli: the old by-task listing is `turtle files`", r.returncode == 0 and "groups" in json.loads(r.stdout))


def e2e_turn_end() -> int:
    """Loop.finish on a real turn record (no AI, no process ended): 40 files written, one declared main result ->
    the Artifacts list has that one file (run in its own process: it imports the turtle with a temp HOME)."""
    import time
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))}
    env.update({"HOME": str(W / "home"), "SEEDLING_DATA_HOME": str(W / "data"), "XDG_STATE_HOME": str(W / "state"),
                "ORGANISM_MACHINE_DIR": str(W / "state" / "m")})
    (W / "home").mkdir()
    root = W / "org"
    assert subprocess.run([*organism_cmd.organism(KIT), "init", str(root)], env=env,
                          capture_output=True).returncode == 0
    os.environ.update({k: env[k] for k in ("HOME", "SEEDLING_DATA_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR")})
    for k in [k for k in os.environ if k.startswith(("ORGANISM_", "WATERING_", "TURTLE_"))]:
        os.environ.pop(k, None)
    sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "core" / "water")]
    import turtle as T
    import progress
    import turtle_files
    import artifact_ledger as L
    T.slotmod.sweep = lambda *a, **k: []          # never end a process here (the box runs other turtles)
    T.stop_scope = lambda *a, **k: None
    T.watch.end = lambda *a, **k: None
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    lp = T.Loop(root)
    t0 = time.time() - 30
    work = root / "site"
    roots = [root]
    before = progress.snap(root, "root")
    lp.files_before = turtle_files.snapshot(roots)
    time.sleep(0.02)
    for i in range(39):
        mk(work / "src" / f"m{i}.js", f"// {i}")
    report = mk(work / "SUMMARY.md", "# Summary\n")
    (logs / f"root-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0 + 1))}.jsonl").write_text(
        json.dumps({"type": "text", "part": {"type": "text", "text": f"All done.\n\nMain result: {report}"}}) + "\n"
        + json.dumps({"type": "step_finish", "part": {"type": "step-finish", "reason": "stop"}}) + "\n")
    cur = {"turn_id": "t-art", "member": "root", "pipe": "open:engine", "kinds": ["owner"],
           "refs": ["owner-requests/2026-12-24T10-00-00Z_owner.json"],
           "why": "root - work", "started_at": T.oc.utc_now(), "status": "RUNNING", "water_pid": 1}
    T.save_cur(root, cur)
    lp.finish(cur, 0, False, before=before, t_start=t0)
    rows = L.listing(T.sdir(root), [])["artifacts"]
    check("turn end: 40 files written, the Artifacts list has the declared result only",
          [r.get("path") for r in rows] == [report] and rows[0]["turn_id"] == "t-art", rows)
    lname = next(x.name for x in logs.glob("root-*.jsonl"))
    (logs / "usage.jsonl").write_text(json.dumps({"turn": "t-art", "log": f"logs/{lname}"}) + "\n")
    L.path(T.sdir(root)).unlink()          # as after an upgrade from 0.1.8: no ledger yet
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        T._artifacts_cli(root, T.sdir(root), ["--json"])
    mig = json.loads(buf.getvalue())["artifacts"]
    check("upgrade: the old turn's declared result is imported (log found through the usage record)",
          [(r.get("path"), r.get("why")) for r in mig] == [(report, "migrated")], mig)
    check("turn end: the file activity record still has every file (turtle files)",
          len(turtle_files.listing(T.sdir(root))[0]["files"]) >= 40 if turtle_files.listing(T.sdir(root)) else False)
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


def main() -> int:
    if "--e2e" in sys.argv:
        return e2e_turn_end()
    kinds()
    from_turn()
    person_actions()
    migration()
    cli()
    r = subprocess.run([sys.executable, "-u", __file__, "--e2e"], capture_output=True, text=True, timeout=300,
                       stdin=subprocess.DEVNULL)
    print(r.stdout.rstrip())
    check("turn end (own process)", r.returncode == 0, r.stdout[-600:] + r.stderr[-800:])
    print(f"{N - len(FAILS)}/{N} passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
