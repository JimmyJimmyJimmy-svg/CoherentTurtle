#!/usr/bin/env python3
"""app_review.py — the design check of an app: a builder session and a separate checker session take turns until the
app looks finished and is easy to use, or a round limit is reached. The same in both run modes: the turtle runs the
sessions one after the other from its queue; without the turtle each next session starts when the member's current
one has ended. Guide: docs/APP_DESIGN.md.

  organism app review start <id|folder> [--pages "/,/?state=empty"] [--max 4]
        (the builder, when the app is built or after fixing) screenshots the app at desktop and phone widths, light
        and dark, with the automatic checks (overflow, contrast, tap size, text size, console errors), prepares the
        round for the checker and queues a separate checker session. Then the builder ends its session.
  organism app review verdict <id>
        (the checker, after filling in the round's verdict.json) checks the verdict: PASS ends the check; FAIL queues
        the builder with the list of things to fix; after the last round the owner is told what is still open.
  organism app review status <id> [--json]      the rounds so far
  organism app look <file.png> [...] [--ask "..."] [--json]
        ask a model that can see pictures about screenshots: Turtle's own model when it has vision (a projector next
        to its model file), else the organism's default model endpoint. Prints its answer, or says plainly that no
        model here can see pictures (the check then rests on the automatic checks and the written checklist).
  organism app kit <folder>     copy the design kit (turtle-ui.css + Pico CSS) into <folder>/turtle-ui/ for pages
                                that are not opened from Turtle's address

Files: <organism>/.organism/app_reviews/<app id>/loop.json (the current check) and run_<time>/{check_<n>/,
review/pass_<n>/, task_<n>_*.txt} (one folder per check).
The pass folders and the sealed gate are `organism browser review` (integrations/browser/lib/review.mjs): the checker
must be a different session from the one that prepared the round. Stdlib only.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(KIT / "lib"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT / "core" / "model"))
import organism_common as oc  # noqa: E402
import launch  # noqa: E402 - how to start the organism command on this OS (lib/launch.py)
import runtime as rt  # noqa: E402

ORGANISM = launch.organism(KIT)
DEFAULT_MAX = 4
DEFAULT_PAGES = ["/", "/?state=full", "/?state=empty", "/?state=loading", "/?state=error"]
WIDTHS = "1440,390"
ACTIVE = ("checking", "fixing")
STALE_SEC = 3 * 3600          # an active check with no step for this long is shown as paused, and start may re-queue
REQUEUE_SEC = 45 * 60         # a checker that has not answered for this long is queued again by `review start`


# ------------------------------------------------------------------ files
def reviews_dir(root: Path, aid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", aid):
        raise SystemExit(f"bad app id {aid!r}")
    d = root / ".organism" / "app_reviews" / aid
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(p: Path) -> dict:
    """A JSON object from a file that is not a link (the organism tree is writable by tasks), else {}."""
    try:
        if p.is_symlink():
            return {}
        j = json.loads(p.read_text())
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


def load_loop(root: Path, aid: str) -> dict:
    j = _read_json(reviews_dir(root, aid) / "loop.json")
    if not isinstance(j.get("rounds", []), list):
        return {}
    return j


def save_loop(root: Path, aid: str, loop: dict) -> None:
    p = reviews_dir(root, aid) / "loop.json"
    loop["updated_at"] = oc.utc_now()
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(loop, indent=1) + "\n")
    os.replace(tmp, p)


def all_loops(root: Path) -> list[dict]:
    out = []
    base = root / ".organism" / "app_reviews"
    try:
        for d in sorted(base.iterdir()):
            if d.is_dir() and not d.is_symlink():
                j = _read_json(d / "loop.json")
                if j and isinstance(j.get("rounds", []), list):
                    out.append(j)
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ who is running this
def running_turn(root: Path) -> str | None:
    """The turn the turtle is running now, from its own record in its private state (a task cannot write it on a Mac:
    core/turtle/access.py), not from this process's environment."""
    try:
        sys.path.insert(0, str(KIT / "core" / "turtle")) if str(KIT / "core" / "turtle") not in sys.path else None
        import slot as slotmod
        cur = _read_json(slotmod.state_dir(root) / "current.json")
        return cur.get("turn_id") if cur.get("status") == "RUNNING" and cur.get("turn_id") else None
    except Exception:      # noqa: BLE001
        return None


def session_tag(root: Path | None = None) -> str:
    """Which session runs this command. In turtle mode: the turn the turtle is running (its private record), and a
    session that names another turn is refused; otherwise the session runner above this process, else the owner's
    shell. The builder that prepared a round and the checker that judges it must differ. This stops a builder from
    judging its own work by mistake or shortcut; like the review gate's ledger, it is not a wall against a session
    that sets out to fake a checker (docs/APP_DESIGN.md)."""
    t = os.environ.get("ORGANISM_TURN")
    if root is not None and (t or oc.member_session()) and rt.turtle_mode_active(root):
        cur = running_turn(root)
        if not cur or not t or t.split("/", 1)[-1] != cur:
            raise SystemExit("this runs only inside the session Turtle is running now (its turn does not match)")
        return "session " + cur
    try:
        import organism_proc as proc
        pid = os.getpid()
        for _ in range(64):
            pid = proc.ppid(pid)
            if not pid or pid <= 1:
                break
            av = [str(x) for x in (proc.argv(pid) or [])]
            if any(x.endswith("run_session.py") for x in av[:3]):
                return f"session pid {pid}"
    except Exception:      # noqa: BLE001
        pass
    if t:
        return "session " + t.split("/", 1)[-1]
    return "owner" if not oc.member_session() else f"session {os.environ.get('ORGANISM_MEMBER', '?')}-{os.getppid()}"


def turn_id(root: Path | None = None) -> str | None:
    in_session = bool(os.environ.get("ORGANISM_TURN") or oc.member_session())
    if root is not None and in_session and rt.turtle_mode_active(root):
        return running_turn(root)
    t = os.environ.get("ORGANISM_TURN")
    return t.split("/", 1)[-1] if t else None


def member() -> str:
    return os.environ.get("ORGANISM_MEMBER") or "root"


# ------------------------------------------------------------------ the next session
def queue_session(root: Path, mid: str, task_file: Path) -> str:
    """Start the next session of the loop the organism's way: `organism water` (in turtle mode that is a queue entry
    the turtle runs next; otherwise it starts the session, after the member's current session has ended)."""
    env = {**os.environ, "ORGANISM_ROOT": str(root)}
    if rt.turtle_mode_active(root):
        r = subprocess.run([*ORGANISM, "water", mid, "--task-file", str(task_file)], env=env,
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise SystemExit(f"could not queue the next session: {(r.stderr or r.stdout).strip()[-300:]}")
        return "queued for the turtle"
    log = task_file.with_suffix(".start.log")
    with open(log, "ab") as lf:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_after", mid, str(task_file)],
                         env=env, stdout=lf, stderr=lf, stdin=subprocess.DEVNULL, start_new_session=True,
                         cwd=str(root))
    return "starts when this session has ended"


def after(root: Path, mid: str, task_file: str) -> int:
    """(internal) wait until member `mid` has no live session, then water it with the task (up to 6 hours)."""
    sess = KIT / "core" / "registry" / "sessions.py"
    t0 = time.time()
    while time.time() - t0 < 6 * 3600:
        alive = subprocess.run([sys.executable, str(sess), "alive", mid], capture_output=True, text=True,
                               env={**os.environ, "ORGANISM_ROOT": str(root)}).stdout.strip()
        if not alive:
            r = subprocess.run([*ORGANISM, "water", mid, "--task-file", task_file],
                               env={**os.environ, "ORGANISM_ROOT": str(root)}, capture_output=True, text=True)
            if r.returncode == 0:
                print(f"{oc.utc_now()} started the next session of {mid}")
                return 0
            if "already has a live session" not in (r.stderr + r.stdout):
                # memory, capacity or a stuck start: try again a minute later (the check shows as paused after 3 h)
                print(f"{oc.utc_now()} could not start {mid} yet: {(r.stderr or r.stdout).strip()[-300:]}")
                time.sleep(60)
        time.sleep(10)
    print(f"{oc.utc_now()} gave up: {mid} kept running for 6 hours")
    return 1


# ------------------------------------------------------------------ helpers
def find_app(root: Path, ref: str) -> dict:
    d = rt.load_apps(root)
    p = os.path.realpath(ref) if ("/" in ref or ref.startswith(".")) else None
    if p:
        for a in d["apps"]:
            if os.path.realpath(a.get("dir") or "") == p:
                return a
        raise SystemExit(f"the folder {ref} is not served as an app yet: organism app add {ref} --name \"...\" first")
    row = rt.get_app(d, ref)
    if row.get("outside"):
        raise SystemExit(f"{row['id']} is an outside program (no pages to review)")
    return row


def run_browser(args: list[str], timeout: int = 1800) -> tuple[int, str]:
    r = subprocess.run([*ORGANISM, "browser", *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def plain(s, n: int = 200) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def inside(p: Path, base: Path) -> bool:
    """p is base or below it, with no link on the way (loop.json is in the task-writable organism tree)."""
    try:
        if any(x.is_symlink() for x in [p, *p.parents] if str(x).startswith(str(base))):
            return False
        return str(p.resolve()).startswith(str(base.resolve()) + os.sep)
    except OSError:
        return False


def write_new(p: Path, text: str) -> None:
    """Write a file in a check's folder, never through a link."""
    p.unlink(missing_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)


def age_sec(ts) -> float:
    try:
        import datetime as dt
        return time.time() - dt.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc).timestamp()
    except (ValueError, TypeError):
        return 1e9


def defects_of(pass_dir: Path) -> tuple[dict, list[dict]]:
    v = _read_json(pass_dir / "verdict.json")
    if not v:
        return {}, []
    ds = [d for d in (v.get("defects") or []) if isinstance(d, dict)]
    return v, ds


def emit(root: Path, text: str, **kw) -> None:
    try:
        import organism_events as events
        events.emit(root, "design_check", text=text, **kw)
    except Exception:      # noqa: BLE001
        pass


def short(s, n: int = 48) -> str:
    """The start of a defect's description, cut at a word: "Placeholder in the new-habit field is cut off"."""
    s = " ".join(str(s or "").split()).rstrip(".")
    if len(s) > n:
        s = s[:n].rsplit(" ", 1)[0].rstrip(",;:(") + "…"
    return s if s[:2].isupper() else s[:1].lower() + s[1:]      # keep "UI ...", lower "The ..."


def detail(loop: dict) -> str | None:
    """The plain line the owner's feed shows for this check (core/turtle/turtle.py feed)."""
    rounds = [r for r in (loop.get("rounds") or []) if isinstance(r, dict)]
    n, mx, st = len(rounds), loop.get("max") or DEFAULT_MAX, loop.get("state")
    if st in ACTIVE and age_sec(loop.get("updated_at")) > STALE_SEC:
        return (f"Design check paused after round {n} of {mx}: the next session did not run "
                "(it goes on when Turtle builds or fixes the app again)")
    if st == "checking":
        return f"Design check, round {n} of {mx}: a separate session is looking at the app"
    if st == "fixing":
        k = len((rounds[-1] if rounds else {}).get("defects") or [])
        return f"Design check, round {n} of {mx}: fixing {k} thing{'s' if k != 1 else ''} the check found"
    if st == "passed":
        imp = loop.get("improved") or []
        k = int(loop.get("fixed_count") or len(imp))
        head = f"Design checked in {n} round{'s' if n != 1 else ''}"
        if not imp:
            return head + ": it passed the first look"
        return head + f": {k} thing{'s' if k != 1 else ''} fixed, e.g. " + "; ".join(short(x) for x in imp[:3])
    if st == "stopped":
        left = (rounds[-1] if rounds else {}).get("defects") or []
        return (f"Design check stopped after {n} rounds; still open: "
                + "; ".join(plain(d.get("what"), 80) for d in left[:3]) if left else
                f"Design check stopped after {n} rounds")
    if st == "no_browser":
        return "Design check could not run: the browser for checks is not installed"
    return None


def feed_details(root: Path) -> dict:
    """{turn id of the session that started the check: {"active": bool, "detail": str}} for the feed. Plain text only;
    an unreadable check is skipped, never the others."""
    out = {}
    for lp in all_loops(root):
        try:
            t, d = lp.get("turn"), detail(lp)
            if isinstance(t, str) and d:
                out[t] = {"active": lp.get("state") in ACTIVE and age_sec(lp.get("updated_at")) <= STALE_SEC,
                          "detail": plain(d, 300)}
        except Exception:      # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ start a round
def still_queued(root: Path, pass_dir: str) -> bool:
    """A checker for this round is still waiting in the turtle's queue or running (its request stays in the queue
    until its turn ends): asking again would start a second one."""
    if not pass_dir:
        return False
    try:
        for f in (root / ".organism" / "turtle" / "requests").glob("*.json"):
            if not f.is_symlink() and pass_dir in str(_read_json(f).get("task") or ""):
                return True
    except OSError:
        pass
    return False


def start(root: Path, a: list[str]) -> int:
    if not a:
        raise SystemExit("usage: organism app review start <id|folder> [--pages \"/,/?state=empty\"] [--max 4]")
    row = find_app(root, a[0])
    aid = row["id"]
    pages = [p.strip() for p in (rt.opt(a, "--pages") or "").split(",") if p.strip()] or DEFAULT_PAGES
    mx = int(rt.opt(a, "--max") or DEFAULT_MAX)
    if not 1 <= mx <= 6:
        raise SystemExit("--max is 1 to 6 rounds")
    rd = reviews_dir(root, aid)
    loop = load_loop(root, aid)
    author = session_tag(root)
    if loop.get("state") == "checking" and loop.get("rounds"):
        rnd = loop["rounds"][-1]
        tf = Path(str(rnd.get("task_file") or ""))
        waited = age_sec(rnd.get("queued_at") or rnd.get("started_at"))
        if (rnd.get("queued") and (waited < REQUEUE_SEC or still_queued(root, str(rnd.get("pass_dir") or "")))
                or not tf.is_file() or not inside(tf, rd)):
            print(f"round {len(loop['rounds'])} is already waiting for its checker; end your session")
            return 0
        how = queue_session(root, loop.get("member") or member(), tf)      # the checker never ran: ask again
        rnd.update(queued=True, queued_at=oc.utc_now(), requeued=int(rnd.get("requeued") or 0) + 1)
        save_loop(root, aid, loop)
        print(f"round {len(loop['rounds'])}'s checker had not answered; asked again ({how}). End your session now.")
        return 0
    if loop and not inside(Path(str(loop.get("dir") or "")), rd):
        loop = {}                       # its files are not where they should be: a new check
    if loop.get("state") in ("passed", "stopped", "no_browser") or not loop:
        # each check has its own folder (a later check of the changed app starts at round 1; the old rounds stay,
        # and the review gate's sealed records are per folder)
        run = rd / f"run_{oc.utc_stamp()}_{secrets.token_hex(3)}"
        run.mkdir()
        loop = {"app": aid, "name": row.get("name"), "max": mx, "member": member(), "turn": turn_id(root),
                "started_at": oc.utc_now(), "state": "new", "rounds": [], "improved": [], "dir": str(run)}
    n = len(loop["rounds"]) + 1
    if n > int(loop.get("max") or mx):
        loop["state"] = "stopped"
        save_loop(root, aid, loop)
        print(detail(loop))
        return 4
    run = Path(str(loop.get("dir") or rd))
    if not inside(run, rd):
        raise SystemExit("the check's folder is not where it should be; start a new check")
    if not rt.in_task():
        rt.ensure(root)
    url = rt.public(row)["url"]
    if not rt.wait_for_port(url, 20):
        raise SystemExit(f"the app is not being served at {url} yet (organism app open {aid}); try again in a moment")
    chk = run / f"check_{n}"
    rc, out = run_browser(["check", "--kind", "app", "--widths", WIDTHS, "--themes", "light,dark", "--base",
                           url.rstrip("/"), "--out", str(chk), *pages])
    if rc in (2, 5) and not (chk / "report.json").is_file():
        loop["state"] = "no_browser" if rc == 5 else loop.get("state", "new")
        save_loop(root, aid, loop)
        raise SystemExit(f"the screenshots could not be taken ({out.splitlines()[-1] if out else 'no output'}); "
                         + ("install the browser once: organism browser setup" if rc == 5 else "is the app's address up?"))
    prep = ["review", "prepare", "--kind", "app", "--check", str(chk), "--dir", str(run / "review"), "--author", author,
            "--widths", WIDTHS, "--max", str(loop["max"])]
    notes = Path(row["dir"]) / "DESIGN.md"
    if notes.is_file() and not notes.is_symlink():
        prep += ["--direction", str(notes)]
    rc2, out2 = run_browser(prep, 300)
    if rc2 != 0:
        raise SystemExit(f"could not prepare the round: {out2[-400:]}")
    pdir = run / "review" / f"pass_{n}"
    try:
        rep = json.loads((chk / "report.json").read_text())
    except (OSError, ValueError):
        rep = {}
    fails = [g for p in rep.get("pages") or [] for g in p.get("grouped") or [] if g.get("level") == "FAIL"]
    loop["rounds"].append({"n": n, "author": author, "author_turn": turn_id(root), "started_at": oc.utc_now(),
                           "pass_dir": str(pdir), "check": rep.get("verdict"), "check_counts": rep.get("counts"),
                           "auto_fails": [plain(f"{g.get('check')}: {g.get('detail')}", 160) for g in fails[:12]]})
    task = (f"Design check of the app '{row.get('name')}' at {url}, round {n} of {loop['max']}.\n"
            "You are the CHECKER. You did not build this app and you do not change its files: you look at it and say "
            "what is wrong.\n"
            f"Read {pdir / 'REVIEWER_BRIEF.md'} and follow it: look at the screenshots in {pdir} (open them if you "
            "can see pictures, otherwise use organism app look), fill in "
            f"{pdir / 'verdict.json'}, then run: organism app review verdict {aid}\n"
            "If that command says the verdict is not valid, fix verdict.json and run it again. Then end your session.")
    tf = run / f"task_{n}_check.txt"
    write_new(tf, task + "\n")
    loop["rounds"][-1].update(task_file=str(tf), queued=False)
    loop["state"] = "checking"
    save_loop(root, aid, loop)
    how = queue_session(root, loop.get("member") or member(), tf)     # on failure: start again asks again
    loop["rounds"][-1].update(queued=True, queued_at=oc.utc_now())
    save_loop(root, aid, loop)
    auto = (f" The automatic checks found {len(fails)} problem{'s' if len(fails) != 1 else ''}: "
            + "; ".join(loop['rounds'][-1]['auto_fails'][:3]) + "." if fails else "")
    msg = f"Design check, round {n} of {loop['max']}: a separate checker session looks at the app next ({how}).{auto}"
    emit(root, msg, app=aid, round=n, state="checking")
    print(msg)
    print("End your session now; do not review the app yourself. The checker's findings come back to you as a task.")
    return 0


# ------------------------------------------------------------------ the checker's verdict
def verdict(root: Path, a: list[str]) -> int:
    if not a:
        raise SystemExit("usage: organism app review verdict <id>")
    row = find_app(root, a[0])
    aid = row["id"]
    loop = load_loop(root, aid)
    if loop.get("state") != "checking" or not loop.get("rounds"):
        raise SystemExit(f"no round of {aid} is waiting for a verdict (state: {loop.get('state') or 'none'})")
    rnd = loop["rounds"][-1]
    me = session_tag(root)
    rd = reviews_dir(root, aid)
    pdir = Path(str(rnd.get("pass_dir") or ""))
    run = Path(str(loop.get("dir") or ""))
    if not (inside(pdir, rd) and inside(run, rd)):
        raise SystemExit(f"the round's files are not where they should be; a new check starts with: organism app review start {aid}")
    # who prepared the round: the pass record the review gate keeps sealed (review status refuses an edited one)
    author = str(_read_json(pdir / "pass.json").get("author") or rnd.get("author") or "")
    if me != "owner" and me in (author, rnd.get("author")):
        raise SystemExit("this session prepared the round: the verdict must come from a separate checker session")
    v, ds = defects_of(pdir)
    if not str(v.get("reviewer") or "").strip():
        raise SystemExit(f"write who checked (\"reviewer\": the model or person) in {pdir / 'verdict.json'}")
    rc, out = run_browser(["review", "status", "--dir", str(pdir.parent)], 120)
    m = re.search(r"is (pending|invalid|fail):", out) or re.search(r"last: (pending|invalid|fail)", out)
    state = "pass" if rc == 0 else (m.group(1) if m else "invalid")
    if rc == 4 and state == "fail":
        state = "escalate"
    if state in ("pending", "invalid"):
        print(f"the verdict is not valid yet: {out.splitlines()[-1] if out else ''}")
        return 1
    rnd.update(result=state if state != "escalate" else "fail", checker=me, reviewer=plain(v.get("reviewer"), 80),
               defects=[{k: plain(d.get(k), 300) for k in ("severity", "where", "what", "fix", "screenshot")}
                        for d in ds], notes=plain(v.get("notes"), 400), ended_at=oc.utc_now())
    n = rnd["n"]
    if state == "pass":
        # what the checker found in earlier rounds and no longer finds: every blocker and major (a pass has none left;
        # minor ones may remain, so they are not claimed), each once
        seen, fixed = set(), []
        for r in loop["rounds"][:-1]:
            for d in r.get("defects") or []:
                key = " ".join(str(d.get("what") or "").lower().split())[:80]
                if d.get("severity") in ("blocker", "major") and key and key not in seen:
                    seen.add(key)
                    fixed.append(plain(d.get("what"), 160))
        loop.update(state="passed", improved=fixed[:8], fixed_count=len(fixed), ended_at=oc.utc_now())
        save_loop(root, aid, loop)
        msg = detail(loop)
        emit(root, msg, app=aid, round=n, state="passed")
        print(msg + ". The check is finished; end your session.")
        return 0
    if state == "escalate" or n >= int(loop.get("max") or DEFAULT_MAX):
        loop.update(state="stopped", ended_at=oc.utc_now())
        save_loop(root, aid, loop)
        msg = detail(loop)
        emit(root, msg, app=aid, round=n, state="stopped")
        print(msg + ". The owner is told; end your session.")
        return 0
    lines = []
    for d in sorted(rnd["defects"], key=lambda d: {"blocker": 0, "major": 1}.get(d.get("severity"), 2)):
        lines.append(f"- [{d.get('severity')}] {d.get('where')}: {d.get('what')} -> fix: {d.get('fix')}"
                     + (f" (screenshot {pdir / d['screenshot']})" if d.get("screenshot") else ""))
    auto = rnd.get("auto_fails") or []
    task = (f"Design check of your app '{row.get('name')}' ({rt.public(row)['url']}, folder {row.get('dir')}), "
            f"round {n} of {loop['max']}: a separate checker found these to fix:\n" + "\n".join(lines or ["- (none listed)"])
            + ("\nAutomatic checks that failed:\n" + "\n".join(f"- {x}" for x in auto) if auto else "")
            + f"\n\nFix them in the app's folder. Keep what works: its calls to Turtle must keep working. Look at the "
            "result in the browser yourself (organism browser check --kind app --base <address> /), then run:\n"
            f"organism app review start {aid}\n"
            "to start the next round, and end your session. In your last message say in plain words what you "
            "improved, and keep the line 'Main result: <the app's address>'.")
    tf = run / f"task_{n}_fix.txt"
    write_new(tf, task + "\n")
    loop["state"] = "fixing"
    rnd.update(fix_task=str(tf))
    save_loop(root, aid, loop)
    how = queue_session(root, loop.get("member") or member(), tf)
    msg = detail(loop)
    emit(root, msg, app=aid, round=n, state="fixing")
    print(f"{msg} ({how}). End your session now.")
    return 0


def status(root: Path, a: list[str], as_json: bool) -> int:
    if not a:
        raise SystemExit("usage: organism app review status <id>")
    row = find_app(root, a[0])
    loop = load_loop(root, row["id"])
    if as_json:
        print(json.dumps({**loop, "detail": detail(loop)}))
        return 0
    if not loop:
        print("no design check yet (organism app review start <id>)")
        return 0
    print(detail(loop) or loop.get("state"))
    for r in loop.get("rounds") or []:
        ds = r.get("defects") or []
        print(f"  round {r['n']}: automatic check {r.get('check')}; checker {r.get('result') or 'waiting'}"
              + (f" ({len(ds)} to fix)" if ds else ""))
    return 0


# ------------------------------------------------------------------ looking at screenshots
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


NO_REDIRECT = urllib.request.build_opener(_NoRedirect)


def vision_endpoints(root: Path) -> list[dict]:
    """Models here that may see pictures, best first: Turtle's own engine when it loaded a projector (llama.cpp /props
    says so), then the organism's default model endpoint (tried; a model without vision refuses)."""
    out = []
    try:
        b = rt.text_backend(root)
        if not b.get("why") and b.get("engine"):
            try:
                req = urllib.request.Request(b["base"].rsplit("/v1", 1)[0] + "/props",
                                             headers={"Authorization": f"Bearer {b.get('key') or ''}"})
                props = json.loads(urllib.request.urlopen(req, timeout=5).read())
                if (props.get("modalities") or {}).get("vision"):
                    out.append({**b, "label": "Turtle's own model"})
            except Exception:      # noqa: BLE001
                pass
    except (Exception, SystemExit):      # noqa: BLE001
        pass
    try:
        eps = json.loads((root / ".organism" / "open_endpoints.json").read_text())
        ep = (eps.get("endpoints") or {}).get(eps.get("default")) or {}
        if ep.get("base_url") and ep.get("vision") is not False:
            import local_model
            key = local_model.getenv(root, ep["key_env"]) if ep.get("key_env") else None
            if not any(o["base"] == ep["base_url"].rstrip("/") for o in out):
                out.append({"base": ep["base_url"].rstrip("/"), "key": key, "model": ep.get("model"),
                            "label": f"the organism's model endpoint ({eps.get('default')})"})
    except (OSError, ValueError, Exception):      # noqa: BLE001
        pass
    return out


def look(root: Path, a: list[str], as_json: bool) -> int:
    ask = rt.opt(a, "--ask") or ("Look at this app screenshot as a senior designer. List what looks wrong (layout, "
                                 "alignment, spacing, type, contrast, cut-off or overlapping things, empty or broken "
                                 "areas, controls too small to tap) and what looks good. Be specific and short.")
    files = []
    skip = False
    for x in a:
        if skip:
            skip = False
            continue
        if x == "--ask":
            skip = True
            continue
        if x.startswith("--ask="):       # rt.opt reads both forms
            continue
        if x.startswith("-"):
            raise SystemExit(f"unknown option {x} (organism app look <file.png> [...] [--ask \"...\"])")
        files.append(Path(x))
    if not files:
        raise SystemExit("usage: organism app look <file.png> [...] [--ask \"...\"]")
    for f in files:
        if not f.is_file() or f.suffix.lower() != ".png":
            raise SystemExit(f"{f}: not a PNG file")
    if len(files) > 4:
        raise SystemExit("at most 4 screenshots per question (ask about the rest separately)")
    content = [{"type": "text", "text": ask}]
    for f in files:
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode()}})
    tried = []
    for ep in vision_endpoints(root):
        req_body = {"model": ep.get("model") or "default", "max_tokens": 900, "temperature": 0.2,
                    "messages": [{"role": "user", "content": content}]}
        if ep.get("engine"):      # Turtle's own llama.cpp: answer directly (a thinking model spends the budget thinking)
            req_body["chat_template_kwargs"] = {"enable_thinking": False}
        body = json.dumps(req_body).encode()
        hdr = {"Content-Type": "application/json"}
        if ep.get("key"):
            hdr["Authorization"] = f"Bearer {ep['key']}"
        try:
            req = urllib.request.Request(ep["base"] + "/chat/completions", data=body, headers=hdr)
            t0 = time.time()
            # never follow a redirect (it would carry the key elsewhere); Turtle's own engine on a slow computer can
            # take many minutes for a picture, a model endpoint elsewhere gets 5
            ans = json.loads(NO_REDIRECT.open(req, timeout=3600 if ep.get("engine") else 300).read())
            text = ((ans.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            if isinstance(text, list):
                text = " ".join(str(p.get("text", "")) for p in text if isinstance(p, dict))
            if text.strip():
                if as_json:
                    print(json.dumps({"by": ep["label"], "model": ep.get("model"), "seconds": round(time.time() - t0),
                                      "answer": text.strip()}))
                else:
                    print(f"[{ep['label']}, {ep.get('model') or 'model'}, {round(time.time() - t0)} s]\n{text.strip()}")
                return 0
            tried.append(f"{ep['label']}: empty answer")
        except Exception as e:      # noqa: BLE001
            tried.append(f"{ep['label']}: {plain(str(e), 120)}")
    msg = ("No model here can see pictures" + (f" ({'; '.join(tried)})" if tried else "") + ". Judge from the "
           "automatic check report and the written checklist, and say in the verdict's notes that nobody looked at "
           "the screenshots. (Turtle's own model sees pictures when its vision projector, an mmproj .gguf file, sits "
           "next to the model file.)")
    print(json.dumps({"by": None, "answer": None, "why": msg}) if as_json else msg)
    return 3


# ------------------------------------------------------------------ the kit in a folder
def kit(root: Path, a: list[str]) -> int:
    if not a:
        raise SystemExit("usage: organism app kit <folder>")
    dst = Path(a[0]).resolve() / "turtle-ui"
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("turtle-ui.css", "pico.min.css", "LICENSE-pico.md"):
        shutil.copyfile(HERE / "ui" / name, dst / name)
    print(f"copied the design kit to {dst}; in the page: <link rel=\"stylesheet\" href=\"turtle-ui/turtle-ui.css\">")
    return 0


def main(argv: list[str]) -> int:
    a = list(argv)
    as_json = "--json" in a
    a = [x for x in a if x != "--json"]
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0 if a else 2
    cmd, rest = a[0], a[1:]
    root = rt.org_root()
    if cmd == "_after":
        return after(root, rest[0], rest[1])
    if cmd == "look":
        return look(root, rest, as_json)
    if cmd == "kit":
        return kit(root, rest)
    if cmd == "review":
        sub, r2 = (rest[0], rest[1:]) if rest else ("", [])
        if sub == "start":
            return start(root, r2)
        if sub == "verdict":
            return verdict(root, r2)
        if sub == "status":
            return status(root, r2, as_json)
        raise SystemExit("usage: organism app review start|verdict|status <id>")
    raise SystemExit(f"app_review: unknown command {cmd}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
