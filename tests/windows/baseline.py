"""W0 baseline of the Windows port: what of the toolkit runs on Windows as it is (plan WINDOWS_PORT_PLAN.md, stage W0).

A measurement, not a gate: it records, it does not pass or fail tests. Three parts:
  machine   Windows version, CPU count and features (AVX2/AVX-512), memory, GPUs as Windows lists them
  imports   every Python module under core/ and lib/ loaded on its own; the error if it does not load
  tests     every tests/runtime/test_*.py run with the given Python, its exit code, time and the cause found in its
            output (missing POSIX module, missing command, ...). Shell suites are listed, not run (bash comes in W4).

  python baseline.py <kit> <out-dir> [--python EXE] [--jobs N] [--only PATTERN]
Writes <out-dir>/baseline.json and <out-dir>/baseline.md; exits 0 when the survey itself completed.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

POSIX_ONLY = ("fcntl", "termios", "pwd", "grp", "resource", "pty", "tty", "posix", "syslog", "crypt", "readline")
CAUSES = [
    (re.compile(r"No module named '(" + "|".join(POSIX_ONLY) + r")'"), "posix-module:{0}"),
    (re.compile(r"No module named '([\w\.]+)'"), "missing-module:{0}"),
    (re.compile(r"module 'os' has no attribute '(\w+)'"), "os-attr:{0}"),
    (re.compile(r"module 'signal' has no attribute '(\w+)'"), "signal-attr:{0}"),
    (re.compile(r"\[WinError 2\][^\n]*?'([^']+)'"), "missing-file:{0}"),
    (re.compile(r"FileNotFoundError: \[WinError 2\]"), "missing-program"),
    (re.compile(r"(?:bash|sh|sandbox-exec|pgrep|pkill|ps|lsof|jq|setsid|flock)(?:\.exe)?: (?:command )?not found"),
     "missing-command"),
    (re.compile(r"UnicodeDecodeError|UnicodeEncodeError"), "encoding"),
    (re.compile(r"PermissionError"), "permission"),
    (re.compile(r"NotImplementedError"), "not-implemented"),
    (re.compile(r"AssertionError"), "assertion"),
]


def machine() -> dict:
    m: dict = {"platform": platform.platform(), "release": platform.release(), "version": platform.version(),
               "machine": platform.machine(), "cpus": os.cpu_count(), "python": sys.version.split()[0]}
    if sys.platform == "win32":
        k = ctypes.windll.kernel32

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        if k.GlobalMemoryStatusEx(ctypes.byref(ms)):
            m["ram_mb"] = ms.ullTotalPhys // 1048576
            m["ram_free_mb"] = ms.ullAvailPhys // 1048576
        # IsProcessorFeaturePresent: 40 = AVX2, 41 = AVX-512F (winnt.h PF_* constants)
        m["avx2"] = bool(k.IsProcessorFeaturePresent(40))
        m["avx512f"] = bool(k.IsProcessorFeaturePresent(41))
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,"
                                  "AdapterCompatibility,AdapterRAM | ConvertTo-Json -Compress"],
                                 capture_output=True, text=True, timeout=60)
            g = json.loads(out.stdout or "[]")
            m["gpus_cim"] = g if isinstance(g, list) else [g]
        except Exception as e:  # noqa: BLE001 - a measurement records what it could not read
            m["gpus_cim_error"] = repr(e)
    return m


def import_survey(kit: Path, py: str) -> list[dict]:
    rows = []
    files = sorted(p for d in ("core", "lib") for p in (kit / d).rglob("*.py")
                   if "node_modules" not in p.parts and "tests" not in p.parts)
    code = ("import importlib.util,sys;p=sys.argv[1];sys.path[:0]=[sys.argv[2],sys.argv[3]];sys.argv=[p];"
            "s=importlib.util.spec_from_file_location('_probe',p);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m)")
    for f in files:
        try:
            r = subprocess.run([py, "-B", "-c", code, str(f), str(f.parent), str(kit / "lib")], capture_output=True,
                               text=True, timeout=60, cwd=str(kit), encoding="utf-8", errors="replace")
            err = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
            rows.append({"file": f.relative_to(kit).as_posix(), "ok": r.returncode == 0,
                         "error": err[-1] if (err and r.returncode) else ""})
        except subprocess.TimeoutExpired:
            rows.append({"file": f.relative_to(kit).as_posix(), "ok": False, "error": "timeout at import (60 s)"})
    return rows


def cause_of(text: str) -> str:
    for rx, label in CAUSES:
        mm = rx.search(text)
        if mm:
            return label.format(*mm.groups()) if mm.groups() else label
    return "other"


MIN_FREE = 3 << 30          # a test is stopped when a watched drive falls below this (it filled the runner's C: twice)


def _free(path: str) -> int:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 1 << 62


def _allocated(path: str) -> int:
    """Bytes the file really takes on disk (sparse ranges not counted): GetCompressedFileSizeW on Windows,
    st_blocks elsewhere; apparent size if neither is available."""
    if sys.platform == "win32":
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCompressedFileSizeW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
        k.GetCompressedFileSizeW.restype = ctypes.c_ulong
        hi = ctypes.c_ulong(0)
        lo = k.GetCompressedFileSizeW(path, ctypes.byref(hi))
        if lo != 0xFFFFFFFF or ctypes.get_last_error() == 0:
            return (hi.value << 32) + lo
    st = os.lstat(path)
    return st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size


def _tree_size(p: Path) -> int:
    n = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                n += _allocated(os.path.join(root, f))
            except OSError:
                pass
    return n


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def run_test(kit: Path, py: str, t: Path, scratch: Path) -> dict:
    lim = 120
    mm = re.search(r"^# test-timeout: (\d+)", t.read_text(encoding="utf-8", errors="replace"), re.M)
    if mm:
        lim = int(mm.group(1))
    lim = min(lim, 300)
    tmp = scratch / t.stem
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    watch = {str(tmp), os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"}
    low_before = {w: _free(w) for w in watch}
    t0 = time.time()
    rc: object = None
    stopped = ""
    with open(tmp.parent / (t.stem + ".out"), "w+", encoding="utf-8", errors="replace") as out_f:
        # own hidden console + process group: a test's Ctrl-C (or a toolkit bug sending one) cannot reach this runner
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
        proc = subprocess.Popen([py, "-B", str(t)], stdout=out_f, stderr=subprocess.STDOUT, cwd=str(kit), env=env,
                                creationflags=flags)
        peak, next_sample = 0, time.time() + 5
        while True:
            try:
                rc = proc.wait(timeout=1)
                break
            except subprocess.TimeoutExpired:
                pass
            if time.time() >= next_sample:
                peak, next_sample = max(peak, _tree_size(tmp)), time.time() + 5
            if time.time() - t0 > lim:
                stopped = "timeout"
            else:
                low = [w for w in watch if _free(w) < MIN_FREE]
                if low:
                    stopped = "disk-hog"
            if stopped:
                _kill_tree(proc)
                proc.wait(timeout=60)
                rc = stopped
                break
        out_f.seek(0)
        out = out_f.read()
    size = max(peak, _tree_size(tmp))
    free_after = {w: _free(w) for w in watch}
    shutil.rmtree(tmp, ignore_errors=True)
    ran = re.search(r"Ran (\d+) tests?", out)
    fails = re.search(r"FAILED \(([^)]*)\)", out)
    return {"test": t.relative_to(kit).as_posix(), "rc": rc, "secs": round(time.time() - t0, 1),
            "ran": int(ran.group(1)) if ran else None, "unittest_failed": fails.group(1) if fails else "",
            "cause": "" if rc == 0 else (stopped or cause_of(out)),
            "error": "" if rc == 0 else first_error(out),
            "temp_mb": size >> 20,
            "free_drop_mb": {w: (low_before[w] - free_after[w]) >> 20 for w in watch},
            "tail": "\n".join(out.strip().splitlines()[-30:]) if rc != 0 else ""}


def first_error(text: str) -> str:
    """The line that names what went wrong: the first exception line, else the first FAIL line, else the last line."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        if re.match(r"^[\w.]+(Error|Exception|Exit)\b", ln):
            return ln[:240]
    for ln in lines:
        if ln.startswith(("FAIL", "ERROR:")):
            return ln[:240]
    return lines[-1][:240] if lines else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("kit")
    ap.add_argument("out")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    if sys.platform == "win32":
        import signal
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    kit, out = Path(a.kit).resolve(), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res: dict = {"machine": machine(), "python": a.python}
    res["imports"] = import_survey(kit, a.python)
    tests = sorted((kit / "tests/runtime").glob("test_*.py"))
    if a.only:
        tests = [t for t in tests if re.search(a.only, t.name)]
    res["shell_suites_not_run"] = sorted(p.relative_to(kit).as_posix() for p in (kit / "tests").rglob("test_*.sh"))
    scratch = out / "scratch"
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        res["tests"] = list(ex.map(lambda t: run_test(kit, a.python, t, scratch), tests))
    shutil.rmtree(scratch, ignore_errors=True)
    (out / "baseline.json").write_text(json.dumps(res, indent=1), encoding="utf-8")

    imp_bad = [r for r in res["imports"] if not r["ok"]]
    passed = [r for r in res["tests"] if r["rc"] == 0]
    by_cause: dict[str, list[str]] = {}
    for r in res["tests"]:
        if r["rc"] != 0:
            by_cause.setdefault(r["cause"], []).append(Path(r["test"]).name)
    md = ["# Windows W0 baseline", "", f"Machine: `{json.dumps(res['machine'])[:600]}`", "",
          f"Modules: {len(res['imports']) - len(imp_bad)}/{len(res['imports'])} load on their own.", "",
          f"Python test files: {len(passed)}/{len(res['tests'])} pass as they are (run {a.jobs} at a time).", "",
          "## Test failures by cause", ""]
    for c, names in sorted(by_cause.items(), key=lambda kv: -len(kv[1])):
        md.append(f"- **{c}** ({len(names)}): " + ", ".join(sorted(names)))
    md += ["", "## Disk per test (peak bytes really allocated in its temp folder, sampled every 5 s; free-space drop per drive, shared by parallel tests)", ""]
    for r in sorted(res["tests"], key=lambda r: -max(list(r["free_drop_mb"].values()) + [r["temp_mb"]]))[:15]:
        md.append(f"- `{Path(r['test']).name}`: temp {r['temp_mb']} MB, drop {r['free_drop_mb']}")
    md += ["", "## First error per failing test", ""]
    for r in res["tests"]:
        if r["rc"] != 0:
            md.append(f"- `{Path(r['test']).name}` ({r['cause']}): {r['error']}")
    md += ["", "## Modules that do not load", ""]
    for r in imp_bad:
        md.append(f"- `{r['file']}`: {r['error'][:200]}")
    md += ["", f"## Shell suites listed, not run (W4): {len(res['shell_suites_not_run'])}", ""]
    (out / "baseline.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
