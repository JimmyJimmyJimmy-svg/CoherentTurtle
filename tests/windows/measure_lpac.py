"""W3d measurement (not a gate): why Turtle's Python does not start under LPAC (a less privileged AppContainer).
Recorded so far (runs 51941427499..51944828516): plain AppContainer starts Python and cmd.exe; LPAC starts cmd.exe but
Python exits 0xC0000022 at load, even with its folder granted to the package SID or to ALL RESTRICTED APPLICATION
PACKAGES and traverse on every parent. This run: programs with their own DLLs from Program Files (git, node), and a
copy of Turtle's Python placed under Program Files (whose list already grants restricted packages)."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib" / "win"))
import winjail  # noqa: E402

kit = winjail.kit_sid()
winjail.ensure_grant(KIT, kit, "RX")
d = tempfile.mkdtemp(prefix="lpac-")
pyroot = Path(sys.executable).resolve().parent
pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
dest = pf / "TurtleLpacProbe" / "python"
try:
    shutil.copytree(pyroot, dest, ignore=shutil.ignore_patterns("site-packages", "test", "idlelib", "tkinter",
                                                                 "turtledemo", "include", "libs", "tcl", "share"))
    copied = "ok"
except Exception as e:
    copied = f"error {e}"
out = {"copy_to_program_files": copied}
cands = {"python (kit)": [sys.executable, "-I", "-S", "-c", "print(1)"],
         "python copy in Program Files": [str(dest / "python.exe"), "-I", "-S", "-c", "print(1)"],
         "git (Program Files)": [str(pf / "Git" / "cmd" / "git.exe"), "--version"],
         "node (Program Files)": [str(pf / "nodejs" / "node.exe"), "-e", "console.log(1)"]}
for lpac in (False, True):
    for name, argv in cands.items():
        if not os.path.exists(argv[0]):
            out[f"lpac={lpac} {name}"] = "missing"
            continue
        try:
            with winjail.Jail("m", [kit], lpac=lpac) as j:
                log = open(os.path.join(d, "l.txt"), "w")
                p = j.spawn(argv, cwd=j.folder, env={}, stdout=log, stderr=log)
                log.close()
                c = p.wait(60)
                out[f"lpac={lpac} {name}"] = f"0x{c:08X} " + open(os.path.join(d, "l.txt"), errors="replace").read().strip()[:120]
        except Exception as e:
            out[f"lpac={lpac} {name}"] = f"error {e}"
shutil.rmtree(dest.parent, ignore_errors=True)
print(json.dumps(out, indent=1))
