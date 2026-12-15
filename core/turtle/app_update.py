"""The Mac app replaces itself (Sparkle): before that, nothing may run from inside it.

The toolkit, its Python, OpenCode and the model engine all live inside the app (Contents/Resources/toolkit). An update
swaps the whole app folder, so a loop, a task or an engine still running from the old copy would go on with files that
are gone, or start new ones from a half-swapped folder (the orphan engine of fce2cf6 was one such leftover).

  organism turtle app-update hold [--max-sec N] [--json]   stop the loop, the task and the engines of this toolkit and
                                                           keep them stopped while the app is replaced
  organism turtle app-update release [--json]              the new app is open: the loop may start again
  organism turtle app-update status [--json]

The hold is one file in the machine folder naming this toolkit's path. While it is there (at most --max-sec, default
900 s, so a failed update never leaves Turtle off for good), `organism turtle run` and `ensure` started from this
toolkit start nothing: launchd's restarts (every 10 s) become short waits that exit, so the next start after the
release is a fresh process from the new app. A task that was running is stopped like a restart of the Mac: the loop's
recovery picks it up again after the update. Models, the Turtle folder and settings live outside the app and are
never touched.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE)]
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402
import slot as slotmod  # noqa: E402

HOLD = "app-update-hold.json"
TURN_FILE = "app_update_turn.json"     # (in the loop's private state: the turn the update cut short; turtle.py reads it)
MAX_SEC = 900
WAIT_SEC = 10          # one launchd start during the hold waits this long, then exits (ThrottleInterval is 10 s)


def kit_path() -> str:
    return os.path.realpath(KIT)


def hold_file() -> Path:
    return slotmod.machine_dir() / HOLD


def current() -> dict | None:
    """The hold for this toolkit, if one is in force (an expired one is removed)."""
    f = hold_file()
    try:
        h = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(h, dict) or h.get("kit") != kit_path():
        return None
    if time.time() - float(h.get("at") or 0) > float(h.get("max_sec") or MAX_SEC):
        try:      # only the expired hold just read (a new one written meanwhile stays)
            if json.loads(f.read_text()).get("at") == h.get("at"):
                f.unlink()
        except (OSError, ValueError):
            pass
        return None
    return h


def held() -> bool:
    return current() is not None


def wait_out(under_service: bool) -> int:
    """`turtle run` / `ensure` during a hold: start nothing. Under launchd, wait a little and exit (the next start is a
    new process, from the new app once it is in place); in a terminal, say why and stop."""
    if not under_service:
        print("turtle: the app is being updated; it starts the loop again when the new version opens", file=sys.stderr)
        return 4
    end = time.time() + WAIT_SEC
    while time.time() < end and held():
        time.sleep(1)
    return 0


def _ancestors() -> set[int]:
    out, p = set(), os.getpid()
    for _ in range(64):
        out.add(p)
        try:
            q = proc.ppid(p)
        except Exception:      # noqa: BLE001
            q = None
        if not q or q in out or q <= 1:
            break
        p = q
    return out


def _runs_from_kit(av: list[str], kit: str) -> bool:
    """The program, or the script a shell or Python runs (`python3 -B <kit>/core/...`), is a file inside this toolkit."""
    script = next((x for x in av[1:6] if not x.startswith("-")), None)
    for a in (av[0], script) if av else ():
        if not a:
            continue
        if a.startswith("/"):
            try:
                if os.path.realpath(a).startswith(kit + os.sep):
                    return True
            except OSError:
                pass
    return False


def kit_processes() -> list[dict]:
    """Every process of this user running a program from inside this toolkit, except this command and its callers."""
    kit, skip, rows = kit_path(), _ancestors(), []
    for pid in proc.pids():
        if pid in skip:
            continue
        av = proc.argv(pid) or []
        if av and _runs_from_kit(av, kit):
            rows.append({"pid": pid, "program": os.path.basename(av[0]),
                         "what": " ".join(os.path.basename(x) if x.startswith("/") else x for x in av[:4])[:160]})
    return rows


def hold(root: Path | None, max_sec: float = MAX_SEC, by: str = "the app update") -> dict:
    import fresh
    f = hold_file()
    was = current() or {}
    engine_on = False
    if root is not None:
        try:
            engine_on = bool(_modelmod().engine_pids(root, _modelmod().choice(root) or {}))
        except (Exception, SystemExit):      # noqa: BLE001
            engine_on = False
    # a second hold (the app quitting after Sparkle's own) keeps what the first one saw running
    engine_on = engine_on or bool(was.get("engine_was_running"))
    oc.atomic_write(f, json.dumps({"at": time.time(), "kit": kit_path(), "by": by, "max_sec": max_sec,
                                   "pid": os.getpid(), "engine_was_running": engine_on}) + "\n")
    out: dict = {"hold": str(f), "max_sec": max_sec, "stopped": [], "engines": [], "engine_was_running": engine_on}
    if root is not None:
        # the turn running now is named, so the loop (now or after the update) keeps its requests open
        try:
            cur = json.loads((slotmod.state_dir(root) / "current.json").read_text())
            if isinstance(cur, dict) and cur.get("status") in ("PLANNED", "RUNNING") and cur.get("turn_id"):
                oc.atomic_write(slotmod.state_dir(root) / TURN_FILE,
                                json.dumps({"turn_id": cur["turn_id"], "at": time.time()}) + "\n")
                out["turn"] = cur["turn_id"]
        except (OSError, ValueError):
            pass
        pids = fresh._stop_running(root, by="the app update",
                                   why="Coherent Turtle is being updated; the loop starts again when the new version opens")
        if pids:
            out["stopped"].append(f"ended the loop / task processes {pids}")
    # Turtle's engines started from this toolkit (any organism): their program is inside the app being replaced
    kit = kit_path()
    eng = [e["pid"] for e in fresh.engines() if _runs_from_kit(proc.argv(e["pid"]) or [], kit)]
    if eng:
        fresh._end(eng)
        out["engines"] = eng
        out["stopped"].append(f"stopped model engines {eng}")
    # anything else still running from inside the app (a task's helpers, the live view, Advanced, a loop that was
    # starting): stopped too, then checked, never assumed (fce2cf6: name what would not stop)
    rest = [r["pid"] for r in kit_processes()]
    if rest:
        fresh._end(rest, grace=10)
        out["stopped"].append(f"stopped other programs from the app {rest}")
    # launchd restarts the loop every 10 s meanwhile: such a start sees the hold, starts nothing and exits (a waiter);
    # it is not something left running
    def left_now() -> list[dict]:
        return [r for r in kit_processes() if not _waiter(proc.argv(r["pid"]) or [])]
    end = time.time() + 5
    while time.time() < end and left_now():
        time.sleep(0.2)
    left = left_now()
    out["still_running"] = left
    out["ok"] = not left
    return out


def release() -> dict:
    """Lift this toolkit's hold (another app copy's hold is left alone)."""
    h = current()
    if not h:
        return {"ok": True, "released": False, "was": None}
    try:
        hold_file().unlink()
    except FileNotFoundError:
        return {"ok": True, "released": False, "was": h}
    except OSError as e:
        return {"ok": False, "released": False, "error": f"{type(e).__name__}: {e}"}
    return {"ok": True, "released": True, "was": h}


def _waiter(av: list[str]) -> bool:
    """A loop or check launchd started during the hold: it starts nothing and exits within WAIT_SEC (turtle.py main)."""
    script = next((x for x in av[1:6] if not x.startswith("-")), "")
    i = av.index(script) if script in av else -1
    return script.endswith("core/turtle/turtle.py") and 0 <= i < len(av) - 1 and av[i + 1] in ("run", "ensure")


def _modelmod():
    sys.path.insert(0, str(KIT / "core" / "model"))
    import model as modelmod
    return modelmod


def main(root: Path | None, a: list[str]) -> int:
    sub = a[0] if a else "status"
    as_json = "--json" in a
    if sub == "hold":
        ms = MAX_SEC
        if "--max-sec" in a and a.index("--max-sec") + 1 < len(a):
            try:
                ms = max(30.0, min(3600.0, float(a[a.index("--max-sec") + 1])))
            except ValueError:
                oc.die("--max-sec takes a number of seconds", 2)
        out = hold(root, ms)
    elif sub == "release":
        out = release()
    elif sub == "status":
        h = current()
        out = {"held": bool(h), "hold": h, "running_from_app": kit_processes()}
    else:
        oc.die(f"unknown app-update command '{sub}' (hold | release | status)", 2)
        return 2
    if as_json:
        print(json.dumps(out, indent=1, default=str))
    elif sub == "hold":
        print("app-update: hold set; " + ("; ".join(out["stopped"]) or "nothing was running")
              + ("" if out["ok"] else "; still running: " + ", ".join(f"{r['pid']} {r['what']}" for r in out["still_running"])))
    elif sub == "release":
        print("app-update: released" if out.get("released") else "app-update: no hold was set")
    else:
        print(f"app-update: {'held' if out['held'] else 'not held'}; {len(out['running_from_app'])} program(s) from the app running")
    return 0 if out.get("ok", True) else 1
