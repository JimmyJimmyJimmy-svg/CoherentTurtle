"""W3d measurement (not a gate): which jail options let a process start. Combos of LPAC and an own desktop, for
Turtle's Python and for cmd.exe; exit codes recorded (0xC0000022 = access denied at start, 0xC0000142 = user32 init)."""
import json
import os
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib" / "win"))
import winjail  # noqa: E402

out = {}
kit = winjail.kit_sid()
winjail.ensure_grant(KIT, kit, "RX")
d = tempfile.mkdtemp(prefix="lpac-")
for lpac in (False, True):
    for desk in (False, True):
        for name, argv in (("python", [sys.executable, "-I", "-S", "-c", "print(1)"]),
                           ("cmd", [os.path.join(os.environ["SYSTEMROOT"], "System32", "cmd.exe"), "/c", "echo 1"])):
            k = f"lpac={lpac} desktop={desk} {name}"
            try:
                with winjail.Jail("m", [kit], lpac=lpac, desktop=desk) as j:
                    log = open(os.path.join(d, "l.txt"), "w")
                    p = j.spawn(argv, env={}, stdout=log, stderr=log)
                    log.close()
                    c = p.wait(30)
                    out[k] = f"0x{c:08X} " + open(os.path.join(d, "l.txt")).read().strip()[:80]
            except Exception as e:
                out[k] = f"error {e}"
print(json.dumps(out, indent=1))

# which grant lets LPAC start Turtle's Python: the package SID, or ALL RESTRICTED APPLICATION PACKAGES (as Program Files)
pyroot = Path(sys.executable).resolve().parent
out2 = {}
for label in ("package_sid", "all_restricted_packages", "files_capability_data_write"):
    try:
        with winjail.Jail("m2", [kit, winjail.files_sid("m2org")], lpac=True, desktop=True) as j:
            if label == "package_sid":
                winjail.grant(pyroot, j.sid, "RX")
            elif label == "all_restricted_packages":
                winjail.grant(pyroot, "S-1-15-2-2", "RX")
            work = Path(d) / label
            work.mkdir()
            winjail.grant(work, winjail.files_sid("m2org"), "M")
            log = open(os.path.join(d, "l2.txt"), "w")
            p = j.spawn([sys.executable, "-I", "-S", "-c", "import os;open('w.txt','w').write('x');print(os.listdir('.'))"],
                        cwd=str(work), env={}, stdout=log, stderr=log)
            log.close()
            c = p.wait(30)
            out2[label] = f"0x{c:08X} " + open(os.path.join(d, "l2.txt")).read().strip()[:160]
            if label == "package_sid":
                winjail.revoke(pyroot, j.sid)
    except Exception as e:
        out2[label] = f"error {e}"
print(json.dumps(out2, indent=1))


# where LPAC can start a program from: a copy of cmd.exe next to Turtle's Python (D:), a copy of Python under TEMP
# (inside the user profile), each granted to ALL RESTRICTED APPLICATION PACKAGES; then with traverse (X, this folder
# only) also granted on every parent folder
import shutil
out3 = {}
ARAP = "S-1-15-2-2"
cmd = os.path.join(os.environ["SYSTEMROOT"], "System32", "cmd.exe")
cdir = KIT / ".tools" / "cmdcopy"
cdir.mkdir(exist_ok=True)
shutil.copy2(cmd, cdir / "cmd.exe")
pycopy = Path(tempfile.mkdtemp(prefix="pycopy-")) / "python"
shutil.copytree(pyroot, pycopy, ignore=shutil.ignore_patterns("Lib", "include", "libs", "tcl", "share"))
shutil.copytree(pyroot / "Lib", pycopy / "Lib", ignore=shutil.ignore_patterns("site-packages", "test", "idlelib",
                                                                              "tkinter", "turtledemo"))
for path in (cdir, pycopy):
    winjail.grant(path, ARAP, "RX")


def parents(p):
    p = Path(p).resolve()
    return [q for q in p.parents]


def trial(label, argv):
    try:
        with winjail.Jail("m3", [kit], lpac=True, desktop=True) as j:
            log = open(os.path.join(d, "l3.txt"), "w")
            p = j.spawn(argv, env={}, stdout=log, stderr=log)
            log.close()
            c = p.wait(30)
            out3[label] = f"0x{c:08X} " + open(os.path.join(d, "l3.txt")).read().strip()[:120]
    except Exception as e:
        out3[label] = f"error {e}"


trial("cmd copy on D: (kit)", [str(cdir / "cmd.exe"), "/c", "echo 1"])
trial("python copy under TEMP", [str(pycopy / "python.exe"), "-I", "-S", "-c", "print(1)"])
for path in (cdir, pycopy):
    for q in parents(path):
        r = __import__("subprocess").run(["icacls", str(q), "/grant", f"*{ARAP}:(X)", "/Q"], capture_output=True, text=True)
        out3.setdefault("traverse_grants", []).append(f"{q}: {r.returncode}")
trial("cmd copy on D: + traverse on parents", [str(cdir / "cmd.exe"), "/c", "echo 1"])
trial("python copy under TEMP + traverse on parents", [str(pycopy / "python.exe"), "-I", "-S", "-c", "print(1)"])
trial("kit python + traverse", [sys.executable, "-I", "-S", "-c", "print(1)"])
winjail.grant(pyroot, ARAP, "RX")
trial("kit python + traverse + ARAP on its folder", [sys.executable, "-I", "-S", "-c", "print(1)"])
print(json.dumps(out3, indent=1))


# from inside an LPAC cmd: what does Python's start trip on?
out4 = {}
py = str(Path(sys.executable).resolve())
for label, line in (("dir", f'dir "{pyroot}" /b'),
                    ("read python312.dll", f'type "{pyroot}\\python312.dll" > NUL & echo T=%ERRORLEVEL%'),
                    ("read vcruntime", f'type "{pyroot}\\vcruntime140.dll" > NUL & echo T=%ERRORLEVEL%'),
                    ("run python", f'"{py}" -I -S -c "print(1)" & echo EXIT=%ERRORLEVEL%'),
                    ("run python -X frozen_modules=off -E", f'"{py}" -E -S -c "print(2)" & echo EXIT=%ERRORLEVEL%'),
                    ("where vcruntime", "where vcruntime140.dll & where python312.dll")):
    try:
        with winjail.Jail("m4", [kit], lpac=True, desktop=True) as j:
            log = open(os.path.join(d, "l4.txt"), "w")
            p = j.spawn([cmd, "/d", "/s", "/c", line], env={"PATH": str(pyroot) + ";" + os.environ["SYSTEMROOT"] + "\\System32"},
                        stdout=log, stderr=log)
            log.close()
            c = p.wait(30)
            out4[label] = f"0x{c:08X} " + open(os.path.join(d, "l4.txt"), errors="replace").read().strip()[:400]
    except Exception as e:
        out4[label] = f"error {e}"
print(json.dumps(out4, indent=1))


import subprocess as _sp
for q in (pyroot, pyroot / "python.exe", cdir, cdir / "cmd.exe", KIT / ".tools"):
    r = _sp.run(["icacls", str(q)], capture_output=True, text=True)
    print("ICACLS", r.stdout.strip())
    r = _sp.run(["powershell", "-NoProfile", "-Command", f"(Get-Acl -LiteralPath '{q}').Sddl"], capture_output=True, text=True)
    print("SDDL", q, r.stdout.strip())


out5 = {}
for lp in (True, False):
    with winjail.Jail("m5", [kit], lpac=lp, desktop=True) as j:
        for label, line in (("own AC folder", f'dir "{j.folder}" /b'),
                            ("system drivers\\etc", r'dir C:\Windows\System32\drivers\etc /b'),
                            ("cmdcopy (ARAP)", f'dir "{cdir}" /b'),
                            ("python dir", f'dir "{pyroot}" /b'),
                            ("whoami groups", "whoami /groups /fo csv"),
                            ("cd", "cd")):
            log = open(os.path.join(d, "l5.txt"), "w")
            p = j.spawn([cmd, "/d", "/s", "/c", line], cwd=j.folder, env={}, stdout=log, stderr=log)
            log.close()
            c = p.wait(30)
            out5[f"lpac={lp} {label}"] = f"0x{c:08X} " + open(os.path.join(d, "l5.txt"), errors="replace").read().strip()[-500:]
print(json.dumps(out5, indent=1))
