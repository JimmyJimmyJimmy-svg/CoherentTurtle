"""fresh.py — Start Fresh: a clean Turtle without losing anything (owner 2026-12-14: "Every time I install it it starts on
the same project with the default org folder and all of my failed requests from previous runs").

  organism turtle start-fresh --dry-run [--include-models] [--org DIR ...]   what would move (JSON), nothing changes
  organism turtle start-fresh --go      [--include-models] [--org DIR ...]   stop, unregister, move (JSON of the moves)
      (both also take --keep-other-engines: leave running the engines of organisms that are not moved)
  organism turtle engines [--stop-orphans]                                   the toolkit engines running (JSON)

--go stops each organism's turtle loop, its running turn and its model engine (and any toolkit engine whose organism
is gone: an engine outlives the app, so a reset by hand left the old organism's engine running with the old organism's
key file; and the engine of an organism that is not moved, unless --keep-other-engines), removes the launchd agents / systemd unit the turtle registered, and MOVES, never deletes, into
~/turtle-reset-<UTC>/: the organisms (the one in use, the one the Mac app points at, every one with a turtle service on
this machine, and any --org), their private turtle state, the agents' files, the Mac app's support folder and, with
--include-models, the downloaded models and engines. manifest.json there records every move (move each back to undo).
The Mac app's own login item (SMAppService) is the app's: the app unregisters it before calling --go.
Owner only: refused inside a member session.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE)]
import organism_common as oc  # noqa: E402
import organism_proc as proc  # noqa: E402
import slot as slotmod  # noqa: E402

APP_NAME = "Coherent Turtle"
KEY_FLAGS = ("--api-key-file", "--key-file")


def app_support() -> Path:
    return Path.home() / "Library" / "Application Support" / APP_NAME


def data_home() -> Path:
    d = os.environ.get("SEEDLING_DATA_HOME") or str(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "seedling")
    return Path(d)


def _is_org(p: Path) -> bool:
    return (p / ".organism" / "organism.json").is_file()


def targets(extra: list[str]) -> list[Path]:
    """The organisms to reset: --org ones, the one this command runs in, the Mac app's, every one with a service."""
    cands: list[Path] = [Path(x).expanduser() for x in extra]
    env = os.environ.get("ORGANISM_ROOT")
    if env:
        cands.append(Path(env))
    else:
        d = Path.cwd().resolve()
        cands += [c for c in [d, *d.parents] if _is_org(c)][:1]
    try:
        line = (app_support() / "organism-path").read_text().splitlines()[0].strip()
        if line.startswith("/"):
            cands.append(Path(line))
    except (OSError, IndexError):
        pass
    cands += oc.known_organisms()
    out: list[Path] = []
    for c in cands:
        try:
            r = c.resolve()
        except OSError:
            continue
        if _is_org(r) and r not in out:
            out.append(r)
    return out


def _unsafe(root: Path) -> str | None:
    home = Path.home().resolve()
    if root in (Path("/"), home) or root in home.parents:
        return "it is your home folder or above it"
    try:
        KIT.resolve().relative_to(root)
        return "the toolkit is inside it"
    except ValueError:
        return None


# ------------------------------------------------------------------ engines (the toolkit's own model servers)
def _key_id(av: list[str]) -> str | None:
    """The organism id of a toolkit engine: its key file is <state base>/<id>/turtle/engine.key."""
    for f in KEY_FLAGS:
        if f in av:
            i = av.index(f)
            if i + 1 < len(av):
                k = Path(av[i + 1])
                try:
                    k.parent.parent.parent.resolve().relative_to(slotmod.state_base().resolve())
                except (ValueError, OSError):
                    return None
                if k.name == "engine.key" and k.parent.name == "turtle" and \
                        k.parent.parent.parent.resolve() == slotmod.state_base().resolve():
                    return k.parent.parent.name
    return None


def live_ids() -> dict[str, str]:
    """id -> organism folder, for organism folders that still exist (pinned ids, then each folder's own id)."""
    out: dict[str, str] = {}
    try:
        pins = json.loads((slotmod.machine_dir() / slotmod.PINS).read_text())
    except (OSError, ValueError):
        pins = {}
    for k, v in (pins if isinstance(pins, dict) else {}).items():
        if isinstance(v, str) and not k.startswith("ino:") and _is_org(Path(k)):
            out.setdefault(v, k)
    for r in oc.known_organisms():      # an organism with a service but no pin yet (made by an older build)
        out.setdefault(slotmod._file_id(r), str(r))
    return out


def _modelmod():
    sys.path.insert(0, str(KIT / "core" / "model"))
    import model as modelmod
    return modelmod


def engines() -> list[dict]:
    """Every toolkit engine running for this user: pid, organism id, the organism folder (None = gone: an orphan).
    Found two ways: a key file in this machine's turtle state (any program), and Turtle's own engine binary with a
    Turtle key file wherever its state was (an engine started by an older toolkit or app version, another state folder:
    the owner's 5.5 h old engine survived Start Fresh, U2 D1)."""
    live = live_ids()
    rows, seen = [], set()
    for pid in proc.pids():
        if pid == os.getpid():
            continue
        av = proc.argv(pid) or []
        oid = _key_id(av)
        if not oid:
            continue
        seen.add(pid)
        rows.append({"pid": pid, "organism_id": oid, "organism": live.get(oid), "orphan": oid not in live,
                     "program": os.path.basename(av[0]) if av else "?"})
    try:
        more = _modelmod().turtle_engines()
    except Exception:      # noqa: BLE001  (the key-file scan above still stands)
        more = []
    for e in more:
        if e["pid"] in seen:
            continue
        oid = e["organism_id"]
        rows.append({"pid": e["pid"], "organism_id": oid, "organism": live.get(oid), "orphan": oid not in live,
                     "program": "llama-server" if e["kind"] == "llama.cpp" else "mlx", "model_path": e["model_path"]})
    return rows


def _end(pids: list[int], grace: float = 15.0) -> list[int]:
    for p in pids:          # the engine and what it started (the keyed proxy's mlx server): its group when it leads one
        try:
            if os.getpgid(p) == p:
                os.killpg(p, signal.SIGTERM)
            else:
                os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    end = time.time() + grace
    while time.time() < end and any(proc.alive(p) for p in pids):
        time.sleep(0.2)
    for p in pids:
        if proc.alive(p):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
    return pids


# ------------------------------------------------------------------ services
def _service_files(oid: str) -> list[Path]:
    la = Path.home() / "Library" / "LaunchAgents"
    unit = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / \
        f"organism-turtle-{oid}.service"
    return [p for p in (la / f"to.organism.turtle.{oid}.plist", la / f"to.organism.turtle.{oid}.ensure.plist", unit)
            if p.exists()]


def _stop_services(root: Path, oid: str) -> list[str]:
    """Stop and unregister the agents / unit (their files are moved afterwards, not deleted)."""
    import service
    done = []
    for p in _service_files(oid):
        if p.suffix == ".plist":
            service._unload(p, p.name[:-len(".plist")])
            done.append(f"launchd agent {p.name[:-len('.plist')]} stopped")
        elif shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "disable", "--now", p.name], capture_output=True)
            done.append(f"systemd unit {p.name} stopped")
    if shutil.which("crontab"):      # the backstop line, only when this organism has one (never rewrite otherwise)
        tag = f"# organism-turtle-ensure {root}"
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout.splitlines()
        if any(x.endswith(tag) for x in cur):
            subprocess.run(["crontab", "-"], input="\n".join(x for x in cur if not x.endswith(tag)) + "\n", text=True)
            done.append("cron backstop line removed")
    return done


def _stop_running(root: Path, by: str = "Start Fresh", why: str = "this Turtle folder was moved to the backup") -> list[int]:
    """The loop (holders of its lock) and whatever a turn still runs (processes carrying its marker)."""
    pids = set()
    d = slotmod.state_base() / slotmod.org_id(root) / "turtle"       # (not state_dir(): it would create the folder)
    for lk in (d / "loop.lock", d / "slot.lock"):
        if not lk.exists():
            continue
        try:
            pids |= set(proc.fd_holders(lk))
        except Exception:      # noqa: BLE001
            pass
    try:
        pids |= set(slotmod.marked(root))
    except Exception:      # noqa: BLE001
        pass
    pids.discard(os.getpid())
    if pids:
        slotmod.note_stop(root, by, why)
    return _end(sorted(pids), grace=20) if pids else []


# ------------------------------------------------------------------ plan and go
def plan(extra: list[str], include_models: bool, stamp: str | None = None, keep_other_engines: bool = False) -> dict:
    stamp = stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = Path.home() / f"turtle-reset-{stamp}"
    moves, refused, orgs = [], [], []
    seen_dest: set = set()

    def add(src: Path, rel: str, what: str):
        d = base / rel
        i = 2
        while str(d) in seen_dest:
            d = base / f"{rel}-{i}"
            i += 1
        seen_dest.add(str(d))
        moves.append({"what": what, "from": str(src), "to": str(d)})

    for root in targets(extra):
        why = _unsafe(root)
        if why:
            refused.append({"organism": str(root), "why": f"not moved: {why}"})
            continue
        oid = slotmod.org_id(root)
        orgs.append({"organism": str(root), "id": oid})
        add(root, f"organisms/{root.name}", "organism")
        st = slotmod.state_base() / oid
        if st.is_dir():
            add(st, f"turtle-state/{oid}", "turtle private state")
        for f in _service_files(oid):
            add(f, f"services/{f.name}", "service file")
    sup = app_support()
    if sup.is_dir():
        add(sup, f"app-support/{APP_NAME}", "app support folder")
    if include_models and data_home().is_dir():
        add(data_home(), "models/seedling", "downloaded models and engines")
    ids = {o["id"] for o in orgs}
    # every toolkit engine stops (check m3): also one whose organism still exists but has no service (moved off the
    # service by hand, or made by an older build), which would otherwise keep its model in memory and its port. Stopping
    # loses nothing: an engine starts again when its organism next needs it. --keep-other-engines leaves those running.
    eng = []
    for e in engines():
        if e["organism_id"] in ids:
            e["why"] = "its organism is part of this reset"
        elif e["orphan"]:
            e["why"] = "its organism folder is gone"
        elif keep_other_engines:
            continue
        else:
            e["why"] = "its organism is not part of this reset; it starts again when that organism needs it"
            e["other"] = True
        eng.append(e)
    return {"backup": str(base), "organisms": orgs, "moves": moves, "refused": refused,
            "engines_to_stop": eng, "include_models": include_models, "keep_other_engines": keep_other_engines,
            "kept": [] if include_models else [str(data_home())],
            "app_login_item": "the app unregisters its own login item before --go"}


def go(p: dict) -> dict:
    base = Path(p["backup"])
    stopped: list = []
    for o in p["organisms"]:
        root = Path(o["organism"])
        stopped += _stop_services(root, o["id"])
        pids = _stop_running(root)
        if pids:
            stopped.append(f"ended the loop / turn processes {pids}")
    eng = [e["pid"] for e in p["engines_to_stop"]]
    if eng:
        _end(eng)
    # checked, not assumed: a second look stops an engine started meanwhile (a loop that was still winding down) and
    # names any that would not stop, instead of leaving 13 GB in memory without a word (U2 D1)
    ids = {o["id"] for o in p["organisms"]}
    again = [e["pid"] for e in engines() if e["organism_id"] in ids or e["orphan"]
             or not p.get("keep_other_engines")]
    if again:
        _end(again)
    end = time.time() + 5             # a process killed a moment ago may still be exiting
    while time.time() < end and any(proc.alive(x) for x in eng + again):
        time.sleep(0.2)
    survivors = sorted({x for x in eng + again if proc.alive(x)})
    done_eng = sorted({x for x in eng + again if x not in survivors})
    if done_eng:
        stopped.append(f"stopped model engines {done_eng}")
    done, failed = [], []
    first = base
    for n in range(2, 100):          # two runs in the same second: a new folder, never an error (check m1)
        try:
            base.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            base = first.with_name(f"{first.name}-{n}")
    else:
        raise SystemExit("start-fresh: could not make a new backup folder")
    if base != first:
        for m in p["moves"]:
            if str(m.get("to", "")).startswith(str(first) + os.sep):
                m["to"] = str(base / Path(m["to"]).relative_to(first))
        p["backup"] = str(base)
    os.chmod(base, 0o700)       # private state and keys move here
    for m in p["moves"]:
        src, dst = Path(m["from"]), Path(m["to"])
        if not os.path.lexists(src):
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done.append(m)
        except OSError as e:
            failed.append({**m, "error": f"{type(e).__name__}: {e}"[:300]})
    forgot = _forget_pins([Path(o["organism"]) for o in p["organisms"]], [Path(m["to"]) for m in done
                                                                          if m["what"] == "organism"])
    if any(m["what"] == "service file" and m["from"].endswith(".service") for m in done) and shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    out = {"ok": not failed and not survivors, "backup": str(base), "moved": done, "failed": failed, "stopped": stopped,
           "engines_still_running": survivors,
           "pins_forgotten": forgot, "refused": p["refused"], "kept": p["kept"],
           "undo": "move each 'to' back to its 'from' (manifest.json)"}
    (base / "manifest.json").write_text(json.dumps({**out, "at": oc.utc_now()}, indent=1) + "\n")
    return out


def _forget_pins(paths: list[Path], moved_to: list[Path]) -> list[str]:
    """The machine dir's id pins for the old folder paths (a new organism made there later gets its own id anyway:
    organism init re-pins). Inode pins stay: they follow the moved folders into the backup."""
    pins_p = slotmod.machine_dir() / slotmod.PINS
    try:
        pins = json.loads(pins_p.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(pins, dict):
        return []
    gone = [str(p) for p in paths if str(p) in pins]
    for k in gone:
        pins.pop(k, None)
    if gone:
        tmp = pins_p.with_name(f"{slotmod.PINS}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(pins, indent=1) + "\n")
        os.replace(tmp, pins_p)
    return gone


def main(a: list[str]) -> int:
    from owner_seal import in_session
    cmd = a[0] if a else ""
    if in_session():
        oc.die(f"turtle {cmd} is the owner's (the app or the owner's own shell), not a member session's", 2)
    if cmd == "engines":
        rows = engines()
        if "--stop-orphans" in a:
            orph = [e["pid"] for e in rows if e["orphan"]]
            _end(orph)
            print(json.dumps({"stopped": orph, "engines": engines()}, indent=1))
            return 0
        print(json.dumps({"engines": rows}, indent=1))
        return 0
    rest = a[1:]
    extra = []
    while "--org" in rest:
        i = rest.index("--org")
        if i + 1 >= len(rest):
            oc.die("--org needs a directory", 2)
        extra.append(rest[i + 1])
        del rest[i:i + 2]
    dry, doit = "--dry-run" in rest, "--go" in rest
    if dry == doit or any(x not in ("--dry-run", "--go", "--include-models", "--keep-other-engines") for x in rest):
        oc.die("usage: organism turtle start-fresh --dry-run|--go [--include-models] [--keep-other-engines] "
               "[--org DIR ...]", 2)
    p = plan(extra, "--include-models" in rest, keep_other_engines="--keep-other-engines" in rest)
    if dry:
        print(json.dumps({"dry_run": True, **p}, indent=1))
        return 0
    out = go(p)
    print(json.dumps(out, indent=1))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
