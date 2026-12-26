"""hwcheck.py — the machine check: what this computer is, which engine build suits it, and an honest verdict BEFORE any
model download (Windows plan W2; owner 2026-12-26: "upfront and honest when results will be poor").

  probe()          -> the facts: OS, CPU (name, AVX2, AVX-512), memory, disk free where models go, GPUs (vendor,
                      name, dedicated memory, driver version/date, Vulkan loader present). Windows reads the display
                      driver's own registry records (64-bit memory size; WMI's AdapterRAM stops at 4 GB) and
                      IsProcessorFeaturePresent; Linux/macOS reuse machine.py.
  engine(p)        -> the llama.cpp build for it: cuda (NVIDIA, driver new enough), vulkan (AMD / Intel / NVIDIA
                      without a new enough driver is NOT silently moved: it is told to update), cpu (no usable GPU)
  verdict(p)       -> one of works_well / works_slowly / poor / not_yet_tested / fix_first, with the reason in plain
                      words (a missing AVX2 is a warning added to it, not a verdict: unmeasured). Only two things are
                      decided without a measurement, because they are facts, not guesses:
                      the smallest usable model does not fit in memory (poor), a driver is missing or too old
                      (fix_first: what to install). Everything else comes from hw_tiers.json, whose rows hold
                      measurements from real machines; a class with no measurement says "not yet tested", never
                      "supported" (F-CT-12).
  report(p)        -> the tester's report: the facts above + class + verdict, nothing personal (no user or computer
                      name, no paths, no serial numbers).

CLI: organism machine [report] [--json]      (report = the same facts, worded for sending back)
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(HERE)]
import machine  # noqa: E402

TIERS = HERE / "hw_tiers.json"
VENDORS = {"10DE": "nvidia", "1002": "amd", "1022": "amd", "8086": "intel", "1414": "microsoft", "5143": "qualcomm",
           "15AD": "vmware", "80EE": "virtualbox", "1AF4": "virtio"}
DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
SMALLEST = machine.PROFILES[0]          # the smallest model profile Turtle would use (tiny-cpu)


# ---------------------------------------------------------------- facts
def parse_display_keys(keys: list[dict]) -> list[dict]:
    """GPUs from the display class's registry subkeys (one dict of values per subkey, as winreg reads them).
    Pure function: tests feed it recorded records. Virtual/basic display adapters are kept but marked compute=False."""
    out = []
    for k in keys:
        desc = str(k.get("DriverDesc") or "").strip()
        dev = str(k.get("MatchingDeviceId") or "")
        m = re.search(r"VEN_([0-9A-Fa-f]{4})", dev)
        ven = VENDORS.get(m.group(1).upper(), "other") if m else "other"
        mem = k.get("HardwareInformation.qwMemorySize")
        if mem is None:
            mem = k.get("HardwareInformation.MemorySize")
            if isinstance(mem, (bytes, bytearray)):
                mem = int.from_bytes(bytes(mem[:8]), "little") if mem else None
        try:
            mem_mb = int(mem) // 2**20 if mem else None
        except (TypeError, ValueError):
            mem_mb = None
        if not desc and not dev:
            continue
        low = desc.lower()
        # virtual / fallback adapters compute nothing. Hyper-V video has no PCI vendor (MatchingDeviceId VMBUS\...,
        # measured on windows-latest run 51928016320), so it is recognised by name too
        basic = (ven in ("microsoft", "vmware", "virtualbox", "virtio") or dev.upper().startswith("VMBUS")
                 or any(w in low for w in ("basic display", "basic render", "hyper-v")))
        if basic and ven == "other":
            ven = "microsoft" if ("hyper-v" in low or "microsoft" in low) else ven
        # AMD processors with built-in graphics (APUs) report a BIOS-set share of system memory as "dedicated", often
        # 2-16 GB (review r2 M10): recognised by name, never counted as a graphics card
        apu = ven == "amd" and " rx " not in f" {low} " and (re.search(r"radeon\(tm\) graphics|radeon graphics|"
                                                                    r"\b[789]\d0m\b|8060s|8050s|vega \d+ graphics", low)
                                                          is not None)
        out.append({"vendor": ven, "name": desc or dev, "vram_mb": mem_mb,
                    "driver_version": str(k.get("DriverVersion") or "") or None,
                    "driver_date": str(k.get("DriverDate") or "") or None,
                    "integrated": apu or (ven == "intel" and (mem_mb or 0) < 2048 and "arc" not in low)
                                  or (ven == "amd" and (mem_mb or 0) < 1024),
                    "compute": not basic})
    return out


def parse_pci_display(devs: list[dict]) -> list[dict]:
    """Display devices on the PCI bus with no vendor driver bound (Windows then shows them through "Microsoft Basic
    Display Adapter", whose records carry no vendor). devs: {"id": "VEN_10DE&DEV_2803...", "DeviceDesc", "Service",
    "Driver"} per Enum\\PCI device instance whose ClassGUID is the display class. Pure: tests feed records."""
    out = []
    for d in devs:
        m = re.search(r"VEN_([0-9A-Fa-f]{4})", str(d.get("id") or ""))
        ven = VENDORS.get(m.group(1).upper(), "other") if m else "other"
        if ven not in ("nvidia", "amd", "intel"):
            continue
        svc = str(d.get("Service") or "").lower()
        if not d.get("Driver") or svc in ("", "basicdisplay"):
            name = str(d.get("DeviceDesc") or "").split(";")[-1].strip() or f"a {ven.upper()} graphics device"
            out.append({"vendor": ven, "name": name, "vram_mb": None, "driver_version": None, "driver_date": None,
                        "integrated": False, "compute": False, "driver_missing": True})
    return out


def _windows_pci_display() -> list[dict]:
    import winreg
    devs = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\PCI")
    except OSError:
        return []
    with root:
        i = 0
        while True:
            try:
                dev = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if not re.match(r"VEN_(10DE|1002|8086)&", dev, re.I):
                continue
            try:
                with winreg.OpenKey(root, dev) as dk:
                    j = 0
                    while True:
                        try:
                            inst = winreg.EnumKey(dk, j)
                        except OSError:
                            break
                        j += 1
                        vals = {"id": dev}
                        try:
                            with winreg.OpenKey(dk, inst) as ik:
                                for n in ("ClassGUID", "DeviceDesc", "Service", "Driver"):
                                    try:
                                        vals[n] = winreg.QueryValueEx(ik, n)[0]
                                    except OSError:
                                        pass
                        except OSError:
                            continue
                        if str(vals.get("ClassGUID", "")).lower() == DISPLAY_CLASS[-38:].lower():
                            devs.append(vals)
            except OSError:
                continue
    return parse_pci_display(devs)


def nvidia_driver(version: str | None) -> str | None:
    """Windows reports NVIDIA drivers as 32.0.15.6094; the NVIDIA number is the last 5 digits: 560.94."""
    if not version:
        return None
    parts = version.split(".")
    if len(parts) < 2 or not (parts[-2].isdigit() and parts[-1].isdigit()):
        return None
    digits = parts[-2][-1] + parts[-1].zfill(4)        # the last part drops leading zeros (32.0.16.12 -> 600.12)
    return f"{digits[:3]}.{digits[3:]}"


def _windows_gpus() -> list[dict]:
    import winreg
    keys = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS)
    except OSError:
        return []
    with root:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if not sub.isdigit():
                continue
            vals = {}
            try:
                with winreg.OpenKey(root, sub) as k:
                    j = 0
                    while True:
                        try:
                            n, v, _t = winreg.EnumValue(k, j)
                        except OSError:
                            break
                        j += 1
                        if n in ("DriverDesc", "MatchingDeviceId", "DriverVersion", "DriverDate",
                                 "HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            vals[n] = v
            except OSError:
                continue
            keys.append(vals)
    gs = parse_display_keys(keys)
    bound = {g["name"].lower() for g in gs}
    gs += [g for g in _windows_pci_display() if g["name"].lower() not in bound]
    for g in machine.gpus():                      # nvidia-smi (ships with the driver): free memory, exact name
        for x in gs:
            if x["vendor"] == "nvidia" and g["name"].strip().lower() == x["name"].strip().lower():
                x["vram_free_mb"] = g.get("vram_free_mb")
    return gs


def _windows_cpu() -> dict:
    import ctypes
    import winreg
    k32 = ctypes.WinDLL("kernel32")
    name = None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except OSError:
        pass
    return {"name": name, "avx2": bool(k32.IsProcessorFeaturePresent(40)),
            "avx512f": bool(k32.IsProcessorFeaturePresent(41)), "arch": platform.machine()}


def _posix_cpu() -> dict:
    flags, name = set(), None
    try:
        with open("/proc/cpuinfo") as fh:
            for line in fh:
                if line.startswith("flags") and not flags:
                    flags = set(line.split(":", 1)[1].split())
                elif line.startswith("model name") and not name:
                    name = line.split(":", 1)[1].strip()
    except OSError:
        pass
    return {"name": name or platform.processor() or None, "avx2": "avx2" in flags if flags else None,
            "avx512f": "avx512f" in flags if flags else None, "arch": platform.machine()}


def probe(data_dir: Path | None = None) -> dict:
    mi = machine.proc.memory()
    win = os.name == "nt"
    if win:
        gs = _windows_gpus()
        osinfo = {"system": "windows", "version": platform.version(), "release": platform.release(),
                  "vulkan_loader": (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
                                    / "vulkan-1.dll").exists()}
    else:
        gs = [{"vendor": "apple" if g.get("unified") else "nvidia", "name": g["name"], "vram_mb": g["vram_mb"],
               "vram_free_mb": g.get("vram_free_mb"), "driver_version": None, "driver_date": None,
               "integrated": bool(g.get("unified")), "compute": True} for g in machine.gpus()]
        osinfo = {"system": platform.system().lower(), "version": platform.release(), "vulkan_loader": None}
    d = data_dir or Path.home()
    try:
        free = shutil.disk_usage(d).free // 2**20
    except OSError:
        free = None
    return {"os": osinfo, "cpu": _windows_cpu() if win else _posix_cpu(), "cpus": os.cpu_count(),
            "ram_mb": mi.get("total_mb"), "ram_free_mb": mi.get("available_mb"), "disk_free_mb": free, "gpus": gs}


# ---------------------------------------------------------------- choice and verdict
def tiers() -> dict:
    return json.loads(TIERS.read_text())


def best_gpu(p: dict) -> dict | None:
    gs = [g for g in p.get("gpus") or [] if g.get("compute") and not g.get("integrated")]
    return max(gs, key=lambda g: g.get("vram_mb") or 0) if gs else None


def engine(p: dict, t: dict | None = None) -> dict:
    """{build, gpu, problem}: problem set when the right build cannot run yet (driver)."""
    t = t or tiers()
    miss = [x for x in p.get("gpus") or [] if x.get("driver_missing") and not x.get("integrated")]
    if miss:
        x = max(miss, key=lambda y: {"nvidia": 2, "amd": 1}.get(y["vendor"], 0))
        site = {"nvidia": "nvidia.com/drivers", "amd": "amd.com/support", "intel": "intel.com/support"}[x["vendor"]]
        return {"build": "cuda" if x["vendor"] == "nvidia" else "vulkan", "gpu": x,
                "problem": f"Windows found {x['name']} but no {x['vendor'].upper()} driver is installed for it: "
                           f"install the current driver from {site}"}
    g = best_gpu(p)
    if p.get("os", {}).get("system") == "darwin":
        return {"build": "metal", "gpu": g, "problem": None}
    if g and g["vendor"] == "nvidia":
        need = t["drivers"]["nvidia_cuda_min"]
        have = nvidia_driver(g.get("driver_version")) if p["os"]["system"] == "windows" else None
        if have is not None and _ver(have) < _ver(need):
            return {"build": "cuda", "gpu": g, "problem": f"the NVIDIA driver is {have}, older than {need}, the oldest "
                                                         "Turtle's CUDA engine is built for and tested with: install "
                                                         "the current driver from nvidia.com/drivers"}
        if have is None and p["os"]["system"] == "windows":
            return {"build": "cuda", "gpu": g, "problem": None,
                    "note": f"the NVIDIA driver version could not be read ({g.get('driver_version')!r}); if Turtle's "
                            f"engine fails to start, install the current driver from nvidia.com/drivers"}
        return {"build": "cuda", "gpu": g, "problem": None}
    if g and g["vendor"] in ("amd", "intel"):
        if p["os"].get("vulkan_loader") is False:
            return {"build": "vulkan", "gpu": g, "problem": f"no Vulkan driver was found for the {g['name']}: install "
                                                           f"the current {g['vendor'].upper()} graphics driver"}
        return {"build": "vulkan", "gpu": g, "problem": None}
    return {"build": "cpu", "gpu": None, "problem": None}


def _ver(s: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3])


def machine_class(p: dict, e: dict, t: dict | None = None) -> str:
    """The tier-table row this machine belongs to (hw_tiers.json classes, matched in order)."""
    t = t or tiers()
    g = e.get("gpu")
    for c in t["classes"]:
        m = c["match"]
        if m.get("system") and m["system"] != p["os"]["system"]:
            continue
        if m.get("arch") and m["arch"] != (p["cpu"].get("arch") or "").lower():
            continue
        if "build" in m and m["build"] != e["build"]:
            continue
        if "vendor" in m and (not g or g["vendor"] != m["vendor"]):
            continue
        vram = (g or {}).get("vram_mb") or 0
        if vram < m.get("vram_min_mb", 0) or vram > m.get("vram_max_mb", 10**9):
            continue
        ram = p.get("ram_mb") or 0
        if ram < m.get("ram_min_mb", 0) or ram > m.get("ram_max_mb", 10**9):
            continue
        return c["id"]
    return "unknown"


def verdict(p: dict, t: dict | None = None) -> dict:
    t = t or tiers()
    e = engine(p, t)
    cls = machine_class(p, e, t)
    row = next((c for c in t["classes"] if c["id"] == cls), None)
    out = {"class": cls, "class_label": row["label"] if row else "a machine Turtle has no class for",
           "engine": e["build"], "gpu": (e["gpu"] or {}).get("name")}
    if e["problem"]:
        return {**out, "verdict": "fix_first", "say": e["problem"] + ". Turtle will not quietly use a slower path."}
    ram = p.get("ram_mb") or 0
    vram = (e["gpu"] or {}).get("vram_mb") or 0
    if ram * machine.SAFETY < SMALLEST["ram_mb"] and vram < t["fit"]["gpu_min_vram_mb"]:
        return {**out, "verdict": "poor",
                "say": (f"this computer has {round(ram / 1024)} GB of memory and no graphics card Turtle can use; the "
                        f"smallest model Turtle runs needs about {SMALLEST['ram_mb'] // 1024 + 1} GB free. It would "
                        "not give good results.")}
    warn = ""
    if p.get("cpu", {}).get("avx2") is False and e["build"] == "cpu":
        warn = (" This processor lacks AVX2, which the processor-only engine relies on for speed; how much slower it "
                "is has not been measured, so expect it to be slow.")
    if e.get("note"):
        warn += " Note: " + e["note"] + "."
    m = (row or {}).get("measured")
    if not m:
        return {**out, "verdict": "not_yet_tested",
                "say": (f"Turtle has not yet been measured on {out['class_label']}. Turtle would use the "
                        f"{e['build'].upper() if e['build'] != 'cpu' else 'processor-only'} engine; how fast and how "
                        "well it works there is not known yet, so Turtle does not promise it." + warn)}
    return {**out, "verdict": m["verdict"], "say": m["say"] + warn, "measured_on": m["machine"], "speed": m.get("speed"),
            "success": m.get("success")}


def report(p: dict | None = None) -> dict:
    p = p or probe()
    v = verdict(p)
    gpus = [{k: g.get(k) for k in ("vendor", "name", "vram_mb", "driver_version", "driver_date", "integrated",
                                   "compute")} for g in p["gpus"]]
    return {"report": "coherent-turtle-machine/1", "os": p["os"], "cpu": p["cpu"], "cpus": p["cpus"],
            "ram_mb": p["ram_mb"], "disk_free_mb": p["disk_free_mb"], "gpus": gpus, "result": v,
            "not_included": "user and computer names, paths, serial numbers, network details"}


def words(r: dict) -> str:
    v = r["result"]
    head = {"works_well": "Works well", "works_slowly": "Works, but slowly", "poor": "Will not give good results",
            "not_yet_tested": "Not yet tested", "fix_first": "Fix this first"}[v["verdict"]]
    g = ", ".join(f"{x['name']} ({round((x['vram_mb'] or 0) / 1024)} GB)" for x in r["gpus"] if x.get("compute")) or "none"
    lines = [f"{head}: {v['say']}", "",
             f"Processor: {r['cpu'].get('name') or 'unknown'} ({r['cpus']} threads; AVX2 "
             f"{'yes' if r['cpu'].get('avx2') else 'no' if r['cpu'].get('avx2') is False else 'unknown'})",
             f"Memory: {round((r['ram_mb'] or 0) / 1024)} GB", f"Graphics: {g}", f"Engine: {v['engine']}",
             f"Class: {v['class_label']}"]
    return "\n".join(lines)


def main(a: list[str]) -> int:
    js = "--json" in a
    a = [x for x in a if x != "--json"]
    if a and a[0] not in ("report", "check"):
        print("usage: organism machine [check|report] [--json]", file=sys.stderr)
        return 2
    r = report()
    print(json.dumps(r, indent=1) if js else words(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
