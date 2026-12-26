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
