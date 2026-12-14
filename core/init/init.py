#!/usr/bin/env python3
"""organism init <dir> [--name N] [--binder "..."] [--pipe claude] [--no-git] [--no-hooks]

Creates a new organism in <dir> (created if missing; must not already hold one):
  CLAUDE.md (+ AGENTS.md symlink), CANON.md, .swarms/{state.json,HANDOFF.md}   root member files
  .organism/{organism.json,registry.json,urgent_hmac.key,run/}                  identity, members, URGENT signing key
  walls/ patches/ surprises/ archive/ stewards/ logs/                           the four pillars + member and log dirs
  .env (from the toolkit's env.example when present; mode 600), .gitignore, .claude/settings.json (hooks)
Runs `git init` when <dir> is not inside a git repository (skip with --no-git; skipped, with one line saying so,
when git is not installed). Writes nothing in the toolkit.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "speciate"), str(KIT / "core" / "hooks"),
                str(KIT / "core" / "pillars")]
import organism_common as oc  # noqa: E402
import scaffold  # noqa: E402

DEFAULT_BINDER = "REPLACE ME: one sentence saying what this organism exists to do, for whom."


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="organism init", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--name")
    ap.add_argument("--binder", default=DEFAULT_BINDER)
    ap.add_argument("--pipe", default="claude", help="the organism's default pipe (change later: organism pipe default P)")
    ap.add_argument("--no-git", action="store_true")
    ap.add_argument("--no-hooks", action="store_true")
    a = ap.parse_args(argv)
    base = a.pipe.split(":", 1)[0]
    if base not in ("claude", "codex", "gemini", "antigravity", "open") or (":" in a.pipe and base != "open"):
        oc.die(f"unknown pipe '{a.pipe}' (claude, codex, gemini, antigravity, open or open:<endpoint>)")

    root = Path(a.dir).expanduser().resolve()
    if (root / ".organism" / "organism.json").exists():
        oc.die(f"{root} already holds an organism")
    try:
        root.relative_to(KIT)
        oc.die("the organism must live outside the toolkit directory (the toolkit is never written at run time)")
    except ValueError:
        pass
    name = a.name or root.name
    now = oc.utc_now()
    for d in (".organism/run", "walls", "patches", "surprises", "archive", "stewards", "logs",
              "walls/root-to-owner", "walls/owner-to-root"):
        (root / d).mkdir(parents=True, exist_ok=True)
    for d in ("walls/root-to-owner", "walls/owner-to-root", "stewards", "logs"):
        (root / d / ".keep").touch()

    new_id = secrets.token_hex(6)
    oc.atomic_write(root / ".organism" / "organism.json",
                    json.dumps({"name": name, "id": new_id, "kit": str(KIT), "created_at": now, "schema": 1},
                               indent=2) + "\n")
    sys.path.insert(0, str(KIT / "core" / "turtle"))
    import slot                  # a new organism in this folder (also a reset): its id is the pinned one (M10)
    slot.pin(root, new_id)
    rootm = {"id": "root", "kind": "root", "dir": ".", "parent": None, "level": 0, "pipe": "default",
             "binder": a.binder, "owns": ["**"], "created_at": now, "status": "ACTIVE", "certification": None}
    oc.atomic_write(root / ".organism" / "registry.json", json.dumps({"schema": 1, "default_pipe": a.pipe, "members": [rootm]}, indent=2) + "\n")

    key = root / ".organism" / "urgent_hmac.key"
    if not key.exists():
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32) + "\n")

    os.environ["ORGANISM_ROOT"] = str(root)
    scaffold.write_member(root, rootm, name=name,
                          anti_binder="Root doing members' work itself instead of delegating, until it cannot hold "
                                      "the owner conversation and the organism's decisions in one context.")

    env = root / ".env"
    if not env.exists():
        ex = KIT / "env.example"
        text = ex.read_text() if ex.is_file() else "# Keys for this organism. One KEY=value per line. Never commit.\n"
        fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
    os.chmod(env, 0o600)

    gi = root / ".gitignore"
    want = (KIT / "templates" / "gitignore").read_text().splitlines()
    have = gi.read_text().splitlines() if gi.exists() else []
    add = [l for l in want if l not in have]
    if add:
        with open(gi, "a") as fh:
            fh.write(("\n" if have and have[-1] else "") + "\n".join(add) + "\n")

    use_git = not a.no_git and oc.real_tool("git") is not None
    if not a.no_git and not use_git:
        print("git is not installed, so the organism is not made a git repository (it works the same; "
              "install git later and run `git init` in it to keep its history)")
    if use_git:
        inside = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True).returncode == 0
        if not inside:
            subprocess.run(["git", "init", "-q", str(root)], check=False)

    if not a.no_hooks:
        import install as hooks_install
        hooks_install.install(root)
    import refresh
    refresh.refresh_all(root)

    print(f"organism '{name}' created at {root}")
    print("next:")
    print(f"  cd {root}")
    if a.binder == DEFAULT_BINDER:
        print("  $EDITOR CLAUDE.md          # write the binder (one sentence)")
    else:
        print("  $EDITOR CLAUDE.md          # read the root charter (your binder is in it)")
    print("  $EDITOR .env               # add the keys you need (see docs/QUICKSTART.md)")
    print("  organism doctor")
    if use_git:
        print("  git add -A && git commit -m 'organism init'   # keep your organism's history (.env is ignored)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
