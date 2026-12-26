"""organism for systems without bash as a program loader (Windows): the same commands as bin/organism.

One source: the command table and the help text are read from bin/organism (the bash dispatcher) every run, so the
two can never list different commands (tests/windows/test_win_organism.py checks every line parses). Python commands
run with this interpreter (on Windows the toolkit's pinned Python, which loads lib/win at start). Commands that are
bash scripts run with a bash if one is found (Git for Windows' bash, plan decision D6), else the command says so.

  python bin/organism.py <command> [args]     (bin\\organism.cmd does this on Windows)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
if os.name == "nt":
    # Python's UTF-8 mode for every Python this command starts (the turtle, a task's tools, the jail's programs):
    # Windows Pythons otherwise read and write text in the PC's code page (cp1252), and a charter with "λ" or a
    # model's answer in another script cannot be written (W4b run 51981292864). lib/win checks it at every start.
    os.environ["PYTHONUTF8"] = "1"
sys.path.insert(0, str(KIT / "lib"))

# owner commands that take --org DIR or find the one organism with a turtle service (same list as bin/organism)
ORG_PREFIXES = ("turtle status", "turtle uninstall", "turtle install", "turtle urgent", "turtle --org", "urgent ",
                "doctor ", "model ")


def die(msg: str, code: int = 1) -> None:
    print(f"[organism] error: {msg}", file=sys.stderr)
    sys.exit(code)


def table(src: str | None = None) -> tuple[str, dict[str, tuple[str, str, list[str]]], dict[str, str]]:
    """(usage text, {command: (runner, path, fixed args)}, {sensors sub: ...}) parsed from bin/organism."""
    s = (src if src is not None else (HERE / "organism").read_text(encoding="utf-8")).replace("\r\n", "\n")
    m = re.search(r"usage\(\) \{\n  cat <<'EOF'\n(.*?)\nEOF\n\}", s, re.S)
    if not m:
        raise RuntimeError("bin/organism: usage text not found")
    usage = m.group(1)
    body = s[s.index('case "$cmd" in\n  help|'):]
    cmds: dict[str, tuple[str, str, list[str]]] = {}
    rx = re.compile(r'^  ([a-z|-]+)\)\s+exec (\$PY|bash) "\$KIT/([^"]+)"((?: "\$cmd"| [a-z-]+)*) "\$@" ;;$', re.M)
    for mm in rx.finditer(body):
        names, runner, path, fixed = mm.group(1), mm.group(2), mm.group(3), mm.group(4).split()
        for n in names.split("|"):
            cmds[n] = ("py" if runner == "$PY" else "bash", path, fixed)
    sub: dict[str, tuple[str, str, list[str]]] = {}
    sm = re.search(r"  sensors\)\n(.*?)\n    esac ;;", body, re.S)
    if sm:
        for mm in re.finditer(r'^      ([a-z]+)\)\s+exec (\$PY|bash) "\$KIT/([^"]+)" "\$@" ;;$', sm.group(1), re.M):
            sub[mm.group(1)] = ("py" if mm.group(2) == "$PY" else "bash", mm.group(3), [])
    return usage, cmds, sub


def _bash() -> str | None:
    for c in (os.environ.get("ORGANISM_BASH"), str(KIT / ".tools" / "git" / "bin" / "bash.exe"), shutil.which("bash")):
        if c and Path(c).exists() and "System32" not in c:       # System32\bash.exe is WSL's, not a POSIX shell here
            return c
    return None


def _pinned_python3_first() -> None:
    """Windows: the toolkit's bash scripts call `python3`; it must be the toolkit's own Python (which loads lib/win),
    never another one on PATH (W4c run 52002842848: 'No module named fcntl'). A hard link python3.exe next to the
    pinned python.exe (same folder, so its DLLs are found) goes first on PATH for the script and what it starts."""
    d = Path(sys.executable).resolve().parent
    p3 = d / "python3.exe"
    if not p3.exists():
        try:
            os.link(d / "python.exe", p3)
        except OSError:
            pass
    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def _org_root() -> Path | None:
    e = os.environ.get("ORGANISM_ROOT")
    if e:
        if not (Path(e) / ".organism" / "organism.json").is_file():
            die(f"ORGANISM_ROOT={e} is not an organism (no .organism/organism.json)")
        return Path(e)
    d = Path.cwd().resolve()
    for p in (d, *d.parents):
        if (p / ".organism" / "organism.json").is_file():
            return p
    return None


def _owner_org(cmd: str, args: list[str]) -> list[str]:
    key = f"{cmd} {args[0] if args else ''}"
    if not key.startswith(ORG_PREFIXES):
        return args
    rest, want = [], ""
    i = 0
    while i < len(args):
        if args[i] == "--org":
            if i + 1 >= len(args) or not args[i + 1]:
                die("--org needs a directory", 2)
            want = args[i + 1]
            i += 2
            continue
        rest.append(args[i])
        i += 1
    if want:
        w = Path(want).resolve()
        if not (w / ".organism" / "organism.json").is_file():
            die("--org: not an organism (no .organism/organism.json)", 2)
        os.environ["ORGANISM_ROOT"] = str(w)
    elif not os.environ.get("ORGANISM_ROOT") and _org_root() is None:
        import organism_common as oc
        known = [str(p) for p in oc.known_organisms()]
        if len(known) == 1:
            os.environ["ORGANISM_ROOT"] = known[0]
            print(f"organism: using {known[0]} (not inside an organism; it is the one whose turtle service is "
                  "installed here)", file=sys.stderr)
        elif len(known) > 1:
            print("organism: not inside an organism, and several have a turtle service here; name one with --org:",
                  file=sys.stderr)
            for k in known:
                print(f"  organism {cmd} {rest[0] if rest else ''} --org {k}", file=sys.stderr)
            sys.exit(2)
        else:
            stale = oc.stale_registrations()
            if stale:
                print("organism: not inside an organism. A turtle service is still installed for an organism folder "
                      "that no\nlonger exists; remove it with:", file=sys.stderr)
                for ln in stale:
                    print("  " + ln, file=sys.stderr)
                sys.exit(2)
    return rest


def _run(runner: str, path: str, argv: list[str]) -> int:
    target = KIT / path
    if runner == "py":
        cmd = [sys.executable, *(["-X", "utf8"] if os.name == "nt" else []), "-B", str(target), *argv]
    else:
        b = _bash()
        if not b:
            die(f"this command is a bash script ({path}) and no bash was found on this machine")
        cmd = [b, str(target), *argv]
        if os.name == "nt":
            _pinned_python3_first()
    if os.name != "nt":
        os.execv(cmd[0], cmd)
    # Windows has no exec: run it as a child, hand Ctrl-C to it, and exit with its code
    p = subprocess.Popen(cmd)
    while True:
        try:
            return p.wait()
        except KeyboardInterrupt:
            continue


def main(args: list[str]) -> int:
    usage, cmds, sub = table()
    cmd = args[0] if args else "help"
    args = args[1:]
    if cmd in ("help", "-h", "--help"):
        print(usage)
        return 0
    args = _owner_org(cmd, args)
    if cmd == "sensors":
        s = args[0] if args else ""
        if s not in sub:
            print("usage: organism sensors drift|host [--help]", file=sys.stderr)
            return 2
        r, p, _ = sub[s]
        return _run(r, p, args[1:])
    if cmd in ("env-example", "smoke"):
        tool = KIT / "core" / "integrations-cli" / cmd.replace("-", "_")
        for cand in (tool, tool.with_suffix(".py"), tool.with_suffix(".sh")):
            if cand.is_file():
                return _run("py" if cand.suffix == ".py" else "bash", str(cand.relative_to(KIT)), args)
        die(f"integrations not installed (no {tool})")
    if cmd not in cmds:
        print(f"organism: unknown command '{cmd}'", file=sys.stderr)
        print(usage, file=sys.stderr)
        return 2
    runner, path, fixed = cmds[cmd]
    fixed = [cmd if f == '"$cmd"' else f for f in fixed]
    return _run(runner, path, [*fixed, *args])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
