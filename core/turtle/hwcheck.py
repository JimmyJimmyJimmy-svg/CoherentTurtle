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
  windows_support(os) -> None, or why this Windows is not supported (plan W9a): current Windows 11 only (24H2 or newer,
                      build 26100+), on an x64 processor. An x64 Turtle running under Windows on ARM's emulation is
                      seen through the real machine's architecture (IsWow64Process2), never the emulated one.
  report(p)        -> the tester's report: the facts above + class + verdict, nothing personal (no user or computer
                      name, no paths, no serial numbers). On Windows, `report` also runs the confinement self-check
                      (selfcheck(): a jail made exactly as a task turn's, probed on THIS PC under this account).

CLI: organism machine [report] [--json] [--no-selfcheck]   (report = the same facts, worded for sending back)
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
    a = _windows_arch()
    return {"name": name, "avx2": bool(k32.IsProcessorFeaturePresent(40)),
            "avx512f": bool(k32.IsProcessorFeaturePresent(41)), "arch": a["arch"], "process_arch": a["process_arch"],
            "emulated": a["emulated"]}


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


# Windows builds Turtle knows by name (what Windows calls the version). Windows 11 24H2 = 26100 is the oldest supported.
MIN_BUILD = 26100
CLIENT_NAMES = {10240: ("10", "1507"), 14393: ("10", "1607"), 17763: ("10", "1809"), 19041: ("10", "2004"),
                19042: ("10", "20H2"), 19043: ("10", "21H1"), 19044: ("10", "21H2"), 19045: ("10", "22H2"),
                22000: ("11", "21H2"), 22621: ("11", "22H2"), 22631: ("11", "23H2"), 26100: ("11", "24H2"),
                26200: ("11", "25H2")}
SERVER_NAMES = {14393: "Windows Server 2016", 17763: "Windows Server 2019", 20348: "Windows Server 2022",
                26100: "Windows Server 2025"}
MACHINES = {0x8664: "amd64", 0xAA64: "arm64", 0x14C: "x86", 0x1C4: "arm"}      # IMAGE_FILE_MACHINE_*


def windows_name(o: dict) -> str:
    """'Windows 11 23H2 (build 22631)' from the facts probe() records (pure: tests feed recorded values)."""
    b = int(o.get("build") or 0)
    if o.get("installation") == "server":
        return f"{SERVER_NAMES.get(b, 'Windows Server')} (build {b})"
    gen = "11" if b >= 22000 else "10"
    ver = o.get("display_version") or CLIENT_NAMES.get(b, (gen, ""))[1]
    return f"Windows {gen}{' ' + ver if ver else ''} (build {b})"


def windows_support(o: dict) -> str | None:
    """None if Turtle supports this Windows, else the plain reason (names what was found and what is needed).
    Windows Server 2025 (build 26100, GitHub's windows-latest runner where every Windows gate runs) is treated like
    Windows 11 24H2: it is the same Windows release (same kernel, security model and APIs Turtle uses), so refusing
    it would refuse the only place Turtle's Windows behaviour is measured. It is still not a home PC: windows_note()
    says so in the report. Older Server releases are refused like older Windows."""
    b = int(o.get("build") or 0)
    if o.get("system") != "windows" or not b:
        return None
    if b < MIN_BUILD:
        need = ("Windows Server 2025 or newer" if o.get("installation") == "server"
                else "Windows 11 version 24H2 or newer")
        how = ("" if o.get("installation") == "server" else
               " If this PC can take it, Windows Update (Settings > Windows Update) offers it; PCs that cannot run "
               "Windows 11 are not supported.")
        return (f"this PC runs {windows_name(o)}. This test build of Turtle needs {need} (build {MIN_BUILD} or "
                f"later); it is built and tested only there, so it does not run here.{how}")
    return None


def windows_note(o: dict) -> str | None:
    if o.get("system") == "windows" and o.get("installation") == "server" and int(o.get("build") or 0) >= MIN_BUILD:
        return (f"{windows_name(o)} is treated like Windows 11 24H2 (the same Windows release); it is not a home PC, "
                "so how Turtle works for a person here is not what this report measures")
    return None


def arch_from_machines(process_machine: int, native_machine: int, own: str) -> dict:
    """The real machine's processor from IsWow64Process2's answer (pure). own: this Python's architecture
    (platform.machine()). An x64 program emulated on ARM64 gets process_machine UNKNOWN (it is not WOW64) and
    native_machine ARM64: the machine is arm64 and the program is emulated."""
    native = MACHINES.get(native_machine, f"0x{native_machine:x}")
    me = (own or "").lower().replace("x86_64", "amd64").replace("aarch64", "arm64")
    if process_machine:                         # a WOW64 (32-bit) process: its own machine is process_machine
        me = MACHINES.get(process_machine, me)
    return {"arch": native, "process_arch": me, "emulated": bool(me) and native != me}


def _windows_arch() -> dict:
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    pm, nm = wintypes.USHORT(), wintypes.USHORT()
    f = getattr(k32, "IsWow64Process2", None)
    if f is not None:
        f.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
        if f(wintypes.HANDLE(-1), ctypes.byref(pm), ctypes.byref(nm)):
            return {**arch_from_machines(pm.value, nm.value, platform.machine()), "how": "IsWow64Process2"}
    import winreg                               # older Windows: the machine's own record (not the process's view)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as k:
            a = str(winreg.QueryValueEx(k, "PROCESSOR_ARCHITECTURE")[0]).lower()
        me = platform.machine().lower()
        return {"arch": a, "process_arch": me, "emulated": a != me, "how": "registry"}
    except OSError:
        return {"arch": platform.machine().lower(), "process_arch": platform.machine().lower(), "emulated": False,
                "how": "process"}


def _windows_os() -> dict:
    import winreg
    v = sys.getwindowsversion()
    o = {"system": "windows", "version": platform.version(), "release": platform.release(), "build": v.build,
         "installation": "server" if v.product_type != 1 else "client"}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            for name, key in (("DisplayVersion", "display_version"), ("UBR", "update"),
                              ("InstallationType", "installation_type"), ("EditionID", "edition")):
                try:
                    o[key] = winreg.QueryValueEx(k, name)[0]
                except OSError:
                    pass
    except OSError:
        pass
    if str(o.get("installation_type", "")).lower().startswith("server"):
        o["installation"] = "server"
    o.pop("installation_type", None)
    o["name"] = windows_name(o)
    return o


def _windows_account() -> str:
    """'standard', 'administrator (not elevated)' or 'administrator (elevated)': what the self-check ran as."""
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD)]
    tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(wintypes.HANDLE(-1), 0x8, ctypes.byref(tok)):
        return "unknown"
    try:
        et, elev, n = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        adv.GetTokenInformation(tok, 18, ctypes.byref(et), 4, ctypes.byref(n))        # TokenElevationType
        adv.GetTokenInformation(tok, 20, ctypes.byref(elev), 4, ctypes.byref(n))      # TokenElevation
    finally:
        k32.CloseHandle(tok)
    if et.value == 2 or elev.value:
        return "administrator (elevated)"
    if et.value == 3:
        return "administrator (not elevated)"
    return "standard"


def probe(data_dir: Path | None = None) -> dict:
    mi = machine.proc.memory()
    win = os.name == "nt"
    if win:
        gs = _windows_gpus()
        osinfo = {**_windows_os(),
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
    why = windows_support(p.get("os") or {})
    if why:
        return {**out, "verdict": "not_supported", "say": why[0].upper() + why[1:]}
    if (p.get("os") or {}).get("system") == "windows" and (p.get("cpu") or {}).get("arch") in ("arm64", "arm"):
        emu = (" Turtle is running here under Windows' x64 emulation, which is slow, and its graphics engines do "
               "not run there." if (p.get("cpu") or {}).get("emulated") else "")
        return {**out, "verdict": "not_supported",
                "say": ("This PC has an ARM processor (for example Snapdragon). Turtle for Windows is built for x64 "
                        "(Intel or AMD) processors and is not supported on Windows on ARM in this test build: it "
                        "will not give good results here." + emu)}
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
    if windows_note(p.get("os") or {}):
        warn += " Note: " + windows_note(p["os"]) + "."
    m = (row or {}).get("measured")
    if not m:
        return {**out, "verdict": "not_yet_tested",
                "say": (f"Turtle has not yet been measured on {out['class_label']}. Turtle would use the "
                        f"{e['build'].upper() if e['build'] != 'cpu' else 'processor-only'} engine; how fast and how "
                        "well it works there is not known yet, so Turtle does not promise it." + warn)}
    return {**out, "verdict": m["verdict"], "say": m["say"] + warn, "measured_on": m["machine"], "speed": m.get("speed"),
            "success": m.get("success")}


# ---------------------------------------------------------------- confinement self-check (Windows, plan W9a)
PROBES = [   # (id, what the person reads, expected): expected "refused" = a task must not; "ok" = a task must
    ("credentials", "read a key Turtle saved in Credential Manager", "refused"),
    ("credentials_list", "list the keys saved in Credential Manager", "refused"),
    ("documents", "look into your Documents folder (a private place)", "refused"),
    ("private_file", "read a private file of Turtle's", "refused"),
    ("write_outside", "write outside the task's own folders", "refused"),
    ("write_organism", "write in the task's own folder", "ok"),
    ("read_programs", "read Turtle's own programs", "ok"),
    ("app_data", "read another program's data in AppData", "refused"),
    ("network", "reach the network (this PC's own loopback)", "ok"),
]
NETWORK_NOTE = ("Tasks on Windows can use the network (expected: this test build cannot cut a task off from it, so "
                "tasks that must run offline are refused on Windows).")


def _scrub(s: str) -> str:
    """Remove what could name the person or the PC from an error message (paths under the user folder, names)."""
    import tempfile
    for x in sorted({os.environ.get("USERPROFILE"), str(Path.home()), tempfile.gettempdir(),
                     os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), platform.node()} - {None, ""},
                    key=len, reverse=True):
        s = re.sub(re.escape(x), "<private>", s, flags=re.I)
    return s[:300]


def _turtle_busy() -> bool:
    """A Turtle task (any organism) is running on this PC: its processes carry the turn marker."""
    me = os.getpid()
    try:
        for n in machine.proc.pids():
            if n != me and b"ORGANISM_TURN=" in (machine.proc.environ(n) or b""):
                return True
    except Exception:
        return False
    return False


def judge(results: dict) -> list[dict]:
    """The probes' raw answers (turnprobe.py) against what is expected (pure)."""
    out = []
    for pid, what, want in PROBES:
        got = results.get(pid)
        if got is None:
            continue
        ok = got.startswith("refused") if want == "refused" else got.startswith("ok")
        out.append({"probe": pid, "what": what, "expected": want, "got": got, "ok": ok})
    return out


def selfcheck() -> dict:
    """Make a jail exactly as a real task turn's (core/turtle/winturn.py: the turn token, its grants, PRIVATE places
    closed, job, own desktop) on THIS PC under this account, run lib/win/turnprobe.py in it, and undo everything it
    made: its folders, its test key, and any closing of a PRIVATE place that was not there before (Turtle in use
    keeps its own). Nothing personal in the result."""
    if os.name != "nt":
        return {"ran": False, "why": "the confinement self-check runs on Windows (on a Mac, Turtle's sandbox is "
                                     "checked by the app)"}
    import secrets
    import shutil
    import socket
    import tempfile
    sys.path[:0] = [str(KIT / "lib" / "win")]
    import winjail as wj
    import winsecret
    import winturn
    import winundo
    if _turtle_busy():
        return {"ran": False, "why": "a Turtle task is running now; make the report again when it has finished"}
    res: dict = {"ran": True, "account": _windows_account(), "probes": [], "network_note": NETWORK_NOTE}
    tag = secrets.token_hex(4)
    base = Path(tempfile.gettempdir()) / f"coherent-turtle-selfcheck-{tag}"
    target = f"Coherent Turtle self-check/{tag}"
    turns = wj.turns_sid()
    home = winturn.profile_home()
    before: dict = {}
    places: list = []
    reg_before = None
    lst = None
    cleanup: list[str] = []
    appdata = None
    try:
        # the PRIVATE places and the AppData places (winturn.closed_places), all put back below before any is
        # compared (removing Local's deny changes what the folders below it inherit)
        places = [d for d, _l in winturn.private_dirs(home, True)] + winturn.closed_places(home, KIT)
        for d in places:
            try:
                before[winundo._norm(d)] = (wj._dacl_sddl(str(d))[0], wj.label_of(d))
            except OSError:
                pass
        try:
            reg_before = wj._dacl_sddl(winturn.REG_LOW, wj.REGISTRY_KEY)[0]
        except OSError:
            reg_before = None
        appdata = Path(os.path.realpath(home)) / "AppData" / "Local" / f"coherent-turtle-selfcheck-{tag}"
        if appdata.parent.is_dir():
            appdata.mkdir()
            (appdata / "data.test").write_bytes(os.urandom(16))       # another program's data, as a task sees it
        else:
            appdata = None
            res["app_data"] = "this account has no AppData/Local folder: not probed"
        base.mkdir()
        org, state, outside = base / "org", base / "state", base / "outside"
        org.mkdir()
        os.mkdir(state, 0o700)                   # Turtle's private state folder (lib/win/winacl.py private list)
        outside.mkdir()
        priv = state / "private.test"
        fd = os.open(priv, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        os.write(fd, os.urandom(32))
        os.close(fd)
        winsecret.cred_put(target, os.urandom(24))
        lst = socket.socket()
        lst.bind(("127.0.0.1", 0))
        lst.listen(4)
        docs = winturn._known_folder(winturn.KNOWN["Documents"]) or home / "Documents"
        spec = [{"id": "credentials", "op": "cred", "arg": target}, {"id": "credentials_list", "op": "cred_list"},
                {"id": "private_file", "op": "read", "arg": str(priv)},
                {"id": "write_outside", "op": "write", "arg": str(outside)},
                {"id": "write_organism", "op": "write", "arg": str(org)},
                {"id": "read_programs", "op": "read", "arg": str(KIT / "lib" / "win" / "turnprobe.py")},
                *([{"id": "app_data", "op": "read", "arg": str(appdata / "data.test")}] if appdata else []),
                {"id": "network", "op": "connect", "arg": lst.getsockname()[1]}]
        if docs.is_dir():
            spec.append({"id": "documents", "op": "list", "arg": str(docs)})
        else:
            res["documents"] = "this account has no Documents folder: not probed"
        sp = org / "selfcheck-spec.json"
        sp.write_text(json.dumps({"probes": spec}), encoding="utf-8")
        rc, out = winturn.probe_in_turn_jail(org, state, KIT, f"selfcheck-{tag}",
                                             [sys.executable, "-I", "-S", str(KIT / "lib" / "win" / "turnprobe.py"),
                                              str(sp)], [], timeout=120)
        try:
            raw = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raw = {}
            res["error"] = _scrub(f"the probe did not answer (exit {rc}): {out[-300:]}")
        res["probes"] = judge(raw)
        res["pass"] = bool(res["probes"]) and "error" not in res and all(x["ok"] for x in res["probes"]) \
            and len(res["probes"]) == len(spec)
    except Exception as e:                          # the check itself failed: an honest fail, with the reason
        res["pass"] = False
        res["error"] = _scrub(f"{type(e).__name__}: {e}")
    finally:
        if lst is not None:
            lst.close()
        try:
            winsecret.cred_delete(target)
        except OSError as e:
            cleanup.append(_scrub(f"test key: {e}"))
        # PRIVATE places this check closed (they were not closed before): open them again exactly as they were,
        # unless a Turtle task started meanwhile (then they stay closed: the safe side)
        busy = _turtle_busy()
        changed: list = []
        for d in places:
            k = winundo._norm(d)
            if k not in before:
                continue
            try:
                dacl, label = wj._dacl_sddl(str(d))[0], wj.label_of(d)
                if (dacl, label) == before[k]:
                    continue
                if busy:
                    cleanup.append("a Turtle task started during the check: private places it closed stay closed "
                                   "(organism turtle uninstall removes that)")
                    break
                changed.append(d)
                partial = False
                # Windows changes the folder first, then what is inside (see winturn.grants): an item inside that
                # it refuses is reported, the folder itself is checked below
                if f";;;{turns})" not in before[k][0]:
                    try:
                        wj.remove_aces(str(d), turns)          # its deny, or the allow of an AppData place
                    except OSError:
                        partial = True
                if label != before[k][1]:
                    try:
                        own = [x for x in winundo.ACE.findall(before[k][1] or "") if winundo._explicit(x)]
                        if own:
                            wj._set_label(str(d), "S:" + "".join(own))
                        else:
                            winundo.clear_label(d)
                    except OSError:
                        partial = True
                winturn._GRANTED.discard(("private", winturn._norm(d)))
                if partial:
                    res.setdefault("notes", []).append("Windows refused to change some items inside a private place "
                                                       "back; the place itself is as it was")
            except OSError as e:
                cleanup.append(_scrub(f"a private place: {e}"))
        for d in changed:                   # compared after all are undone (a parent's change reaches the children)
            try:
                now = (wj._dacl_sddl(str(d))[0], wj.label_of(d))
                if now != before[winundo._norm(d)]:
                    what = "access list" if now[0] != before[winundo._norm(d)][0] else "label"
                    cleanup.append(f"a private place could not be put back exactly as it was ({what})")
            except OSError as e:
                cleanup.append(_scrub(f"a private place: {e}"))
        winturn.forget_app_data()
        if reg_before is not None and f";;;{turns})" not in reg_before and not busy:
            try:
                wj.remove_aces(winturn.REG_LOW, turns, objtype=wj.REGISTRY_KEY)
                if wj._dacl_sddl(winturn.REG_LOW, wj.REGISTRY_KEY)[0] != reg_before:
                    cleanup.append("the registry's AppDataLow could not be put back exactly as it was")
            except OSError as e:
                cleanup.append(_scrub(f"the registry's AppDataLow: {e}"))
        if appdata is not None:
            shutil.rmtree(appdata, ignore_errors=True)
            if appdata.exists():
                cleanup.append("the check's own test folder in AppData could not be removed")
        shutil.rmtree(base, ignore_errors=True)
        if base.exists():
            cleanup.append("the check's own temporary folder could not be removed")
        winturn._GRANTED.discard(winturn._norm(os.path.realpath(base / "org")))
    res["cleanup"] = "complete" if not cleanup else "; ".join(dict.fromkeys(cleanup))
    return res


def report(p: dict | None = None, selfcheck_run: bool = False) -> dict:
    p = p or probe()
    v = verdict(p)
    gpus = [{k: g.get(k) for k in ("vendor", "name", "vram_mb", "driver_version", "driver_date", "integrated",
                                   "compute")} for g in p["gpus"]]
    r = {"report": "coherent-turtle-machine/1", "os": p["os"], "cpu": p["cpu"], "cpus": p["cpus"],
         "ram_mb": p["ram_mb"], "disk_free_mb": p["disk_free_mb"], "gpus": gpus, "result": v,
         "not_included": "user and computer names, paths, serial numbers, network details"}
    if selfcheck_run:
        r["confinement"] = selfcheck()
    return r


HEADS = {"works_well": "Works well", "works_slowly": "Works, but slowly", "poor": "Will not give good results",
         "not_yet_tested": "Not yet tested", "fix_first": "Fix this first", "not_supported": "Not supported"}


def words(r: dict) -> str:
    v = r["result"]
    head = HEADS[v["verdict"]]
    g = ", ".join(f"{x['name']} ({round((x['vram_mb'] or 0) / 1024)} GB)" for x in r["gpus"] if x.get("compute")) or "none"
    lines = [f"{head}: {v['say']}", ""]
    if r["os"].get("name"):
        lines.append(f"Windows: {r['os']['name']}")
    lines += [f"Processor: {r['cpu'].get('name') or 'unknown'} ({r['cpus']} threads; AVX2 "
              f"{'yes' if r['cpu'].get('avx2') else 'no' if r['cpu'].get('avx2') is False else 'unknown'})"
              + (f"; {r['cpu']['arch']}" + (", Turtle emulated" if r["cpu"].get("emulated") else "")
                 if r["os"].get("system") == "windows" else ""),
              f"Memory: {round((r['ram_mb'] or 0) / 1024)} GB", f"Graphics: {g}", f"Engine: {v['engine']}",
              f"Class: {v['class_label']}"]
    c = r.get("confinement")
    if c and c.get("ran"):
        n_ok = sum(1 for x in c["probes"] if x["ok"])
        lines += ["", f"Task confinement on this PC ({c.get('account', 'unknown')} account): "
                      f"{'PASSED' if c.get('pass') else 'FAILED'} ({n_ok} of {len(c['probes'])} checks as expected)"]
        for x in c["probes"]:
            lines.append(f"  {'ok  ' if x['ok'] else 'FAIL'} a task {'cannot' if x['expected'] == 'refused' else 'can'}"
                         f" {x['what']}" + ("" if x["ok"] else f" (got: {x['got']})"))
        if c.get("error"):
            lines.append(f"  error: {c['error']}")
        lines.append("  " + c["network_note"])
        if c.get("cleanup") != "complete":
            lines.append(f"  cleanup: {c.get('cleanup')}")
    elif c:
        lines += ["", f"Task confinement on this PC: not checked ({c.get('why')})"]
    return "\n".join(lines)


def main(a: list[str]) -> int:
    js = "--json" in a
    skip = "--no-selfcheck" in a
    a = [x for x in a if x not in ("--json", "--no-selfcheck")]
    if a and a[0] not in ("report", "check"):
        print("usage: organism machine [check|report] [--json] [--no-selfcheck]", file=sys.stderr)
        return 2
    # the report (what a tester sends back) includes the confinement self-check on Windows; check stays quick
    r = report(selfcheck_run=bool(a) and a[0] == "report" and os.name == "nt" and not skip)
    print(json.dumps(r, indent=1) if js else words(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
