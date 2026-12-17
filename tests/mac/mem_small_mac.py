#!/usr/bin/env python3
"""mem_small_mac.py: measure models on a small Mac (GitHub's macOS arm64 runner: 7 GB of memory, the closest thing to
an 8 GB Mac; owner 2026-12-17). For each candidate, through the toolkit's own path (organism model use / start):
time to ready, peak memory (the engine's processes by RSS, and the whole machine's used memory from vm_stat: active +
wired + compressed, which also counts GPU buffers that RSS can miss), macOS swap growth and the worst memory pressure,
time to the first word and tokens per second on a ~4,000-token prompt, and whether it calls a tool; and whether the
machine has a Metal GPU (without one the numbers are CPU numbers and MLX engines cannot run). Then the model is removed
to free the disk for the next one. Results: JSON lines + a Markdown table (for the job summary).

  mem_small_mac.py --org ORG --out DIR [--only id1,id2] [--quick]
Candidates (id@context): the GGUF default as 0.1.7 starts it on this machine (no context given: the fit decides; on
the 7 GB runner the 4B does not fit the budget at any context, so it starts at the smallest, 8k), at 16k (what an 8 GB Mac gets) and at 32k (what froze an 8 GB Mac); then the
LookAtMyQuant builds closest to the 8 GB budget (by the fit rule only the 3.5 GB Qwen4 split fits it; the others are
measured to see how far off they are), forced past the CLI's fit check with SEEDLING_LAMQ_ANY=1. A candidate is
skipped, with the reason, when the disk lacks room. Stdlib only; macOS only (pressure and swap come from sysctl).
Each GGUF row also carries what the fit rule predicted (core/model/found.py need_mb and the model budget), so the
rule is checked against the measurement. Without a Metal GPU (GitHub's runner is a VM without one: run 50128745713)
speeds are CPU speeds, not Mac speeds, and MLX cannot use a GPU: the lamq engine install is still checked (the pinned
archive and its one in-archive link), the smallest lamq build is tried once to record what happens, the bigger ones
are skipped with the reason. Speed on real Macs is measured by the owner (organism model bench; release notes)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "model"))
import found as fitmod  # noqa: E402  (the fit rule: stdlib only)
ORG_BIN = str(KIT / "bin" / "organism")
CANDIDATES = [("qwen3.5-4b", None), ("qwen3.5-4b", 16384), ("qwen3.5-4b", 32768), ("lamq-qwen3.5-4b-turbo4", 16384),
              ("lamq-inkling-2-mini-3.9gb-split", 16384), ("lamq-qwen4-35b-a3b-3.5gb", 16384)]
PROMPT_WORDS = ("The turtle keeps a careful record of every task it finishes, what it changed, and why. " * 260)


def sh(*a: str, timeout: float = 120) -> str:
    try:
        return subprocess.run(list(a), capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def sysctl(name: str) -> str:
    return sh("sysctl", "-n", name, timeout=10).strip()


def swap_mb() -> float:
    import re
    m = re.search(r"used\s*=\s*([\d.]+)([KMG])", sysctl("vm.swapusage"))
    return float(m.group(1)) * {"K": 1 / 1024, "M": 1, "G": 1024}[m.group(2)] if m else 0.0


def pressure() -> int:
    v = sysctl("kern.memorystatus_vm_pressure_level")
    return int(v) if v.isdigit() else 0


def used_mb() -> float:
    """The machine's used memory (vm_stat: active + wired + compressor-occupied pages)."""
    import re
    out = sh("vm_stat", timeout=10)
    ps = re.search(r"page size of (\d+)", out)
    size = int(ps.group(1)) if ps else 16384

    def n(label):
        m = re.search(label + r":\s+(\d+)", out)
        return int(m.group(1)) if m else 0
    return (n("Pages active") + n("Pages wired down") + n("Pages occupied by compressor")) * size / (1 << 20)


def metal() -> str:
    out = sh("system_profiler", "SPDisplaysDataType", timeout=60)
    lines = [ln.strip() for ln in out.splitlines() if "Metal" in ln or "Chipset Model" in ln]
    return "; ".join(lines) or "no Metal device reported"


def tree_rss_mb(pids: list[int]) -> float:
    """RSS of the engine's processes and their children (the keyed proxy and the server behind it)."""
    rows = [ln.split() for ln in sh("ps", "-axo", "pid=,ppid=,rss=").splitlines()]
    kids: dict[int, list[int]] = {}
    rss: dict[int, int] = {}
    for r in rows:
        if len(r) == 3 and all(x.isdigit() for x in r):
            kids.setdefault(int(r[1]), []).append(int(r[0]))
            rss[int(r[0])] = int(r[2])
    seen, todo = set(), list(pids)
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.add(p)
            todo += kids.get(p, [])
    return sum(rss.get(p, 0) for p in seen) / 1024


class Sampler(threading.Thread):
    def __init__(self, pids_fn):
        super().__init__(daemon=True)
        self.pids_fn, self.stop_ev = pids_fn, threading.Event()
        self.peak_rss = 0.0
        self.swap0 = swap_mb()
        self.used0 = used_mb()
        self.used_peak = self.used0
        self.swap_peak = self.swap0
        self.worst = pressure()
        self.free_pct_min = 100
        self.warn_sec = 0.0
        self.last = time.time()

    def run(self):
        while not self.stop_ev.is_set():
            try:
                self.peak_rss = max(self.peak_rss, tree_rss_mb(self.pids_fn()))
                self.swap_peak = max(self.swap_peak, swap_mb())
                self.used_peak = max(self.used_peak, used_mb())
                pl = pressure()
                self.worst = max(self.worst, pl)
                now = time.time()
                if pl >= 2:
                    self.warn_sec += now - self.last
                self.last = now
                fp = sysctl("kern.memorystatus_level")
                if fp.isdigit():
                    self.free_pct_min = min(self.free_pct_min, int(fp))
            except Exception:      # noqa: BLE001
                pass
            self.stop_ev.wait(0.5)


def org_run(org: Path, *a: str, timeout: float = 3600) -> subprocess.CompletedProcess:
    return subprocess.run([ORG_BIN, "model", *a], capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "ORGANISM_ROOT": str(org)}, cwd=str(org))


def endpoint(org: Path) -> tuple[str, str, str]:
    ep = json.loads((org / ".organism" / "open_endpoints.json").read_text())["endpoints"]["engine"]
    key = ""
    for ln in (org / ".env").read_text().splitlines():
        if ln.startswith("ORGANISM_ENGINE_KEY="):
            key = ln.split("=", 1)[1].strip()
    return ep["base_url"], ep["model"], key


def chat(base: str, model: str, key: str, body: dict, timeout: float = 900) -> tuple[float | None, float, int, dict]:
    """(seconds to the first word, total seconds, completion tokens, last JSON) for one streamed request."""
    req = urllib.request.Request(base + "/chat/completions", method="POST",
                                 data=json.dumps(dict(body, model=model, stream=True,
                                                      stream_options={"include_usage": True})).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.time()
    first, n, last = None, 0, {}
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            ln = raw.decode("utf-8", "replace").strip()
            if not ln.startswith("data:") or ln == "data: [DONE]":
                continue
            try:
                j = json.loads(ln[5:])
            except ValueError:
                continue
            last = j
            for c in j.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content") or d.get("reasoning_content") or d.get("tool_calls"):
                    n += 1
                    if first is None:
                        first = time.time() - t0
    usage = (last.get("usage") or {}).get("completion_tokens")
    return first, time.time() - t0, int(usage or n), last


def free_gb(p: Path) -> float:
    return shutil.disk_usage(p).free / (1 << 30)


def remove_model(mid: str, cat: dict) -> None:
    """Free the disk for the next candidate (the toolkit's models folder, as core/model/model.py models_dir)."""
    d = Path(os.environ.get("SEEDLING_DATA_HOME") or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local"
                                                              / "share") / "seedling") / "models"
    c = cat.get(mid) or {}
    x = d / "lamq" / mid if c.get("format") == "lamq" else d / str(c.get("file"))
    if x.is_dir():
        shutil.rmtree(x, ignore_errors=True)
    elif x.is_file():
        x.unlink()


def measure(org: Path, mid: str, ctx: int, cat: dict, quick: bool) -> dict:
    c = cat[mid]
    row = {"id": mid, "context": ctx or "fit", "format": c["format"], "download_gb": round(c["size"] / 1e9, 2),
           "ram_mb": int(sysctl("hw.memsize") or 0) // (1 << 20), "machine": sysctl("machdep.cpu.brand_string")}
    need = c["size"] / (1 << 30) + 2
    if free_gb(Path.home()) < need:
        return dict(row, skipped=f"disk: {free_gb(Path.home()):.1f} GB free, {need:.1f} GB needed")
    t0 = time.time()
    r = org_run(org, "use", mid, *(["--context", str(ctx)] if ctx else []))
    row["get_and_use_sec"] = round(time.time() - t0)
    if r.returncode != 0:
        return dict(row, error="model use failed: " + (r.stderr or r.stdout)[-600:])
    st = {"pids": []}

    def pids():
        return st["pids"]
    smp = Sampler(pids)
    smp.start()
    t0 = time.time()
    holder = {}

    def start():
        holder["r"] = org_run(org, "start", "--timeout", "1500", timeout=1600)
    th = threading.Thread(target=start, daemon=True)
    th.start()
    while th.is_alive():
        try:
            s = json.loads(org_run(org, "status", "--json", timeout=60).stdout or "{}")
            st["pids"] = s.get("pids") or st["pids"]
        except ValueError:
            pass
        th.join(2)
    r = holder.get("r")
    row["ready_sec"] = round(time.time() - t0)
    if not r or r.returncode != 0:
        smp.stop_ev.set()
        log = sorted((org / "logs").glob("model-engine*.log"))
        tail = log[-1].read_text(errors="replace").splitlines()[-15:] if log else []
        return dict(row, error="start failed: " + ((r.stderr if r else "") or "")[-400:], log_tail=tail,
                    peak_rss_mb=round(smp.peak_rss), pressure_worst=smp.worst)
    base, model, key = endpoint(org)
    try:
        row["context_started"] = json.loads((org / ".organism" / "open_endpoints.json").read_text())[
            "endpoints"]["engine"]["context"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        tools = json.loads(subprocess.run([sys.executable, str(KIT / "lib" / "install" / "local_model.py"),
                                           "toolcheck", base, model], capture_output=True, text=True, timeout=900,
                                          env={**os.environ, "SEEDLING_MODEL_KEY": key}).stdout or "{}")
        row["tool_call_ok"] = bool(tools.get("ok"))
        row["tool_call_detail"] = tools.get("detail")
    except (ValueError, subprocess.SubprocessError) as e:
        row["tool_call_ok"], row["tool_call_detail"] = False, str(e)[:200]
    words = 600 if quick else 3000
    try:
        ttft, total, n, _ = chat(base, model, key, {"max_tokens": 200, "temperature": 0, "messages": [
            {"role": "user", "content": " ".join(PROMPT_WORDS.split()[:words]) +
             "\n\nIn three sentences, what does the turtle keep a record of?"}]})
        row.update(prompt_words=words, ttft_sec=round(ttft, 1) if ttft is not None else None,
                   total_sec=round(total, 1), completion_tokens=n,
                   tok_per_sec=round(n / max(total - (ttft or 0), 0.01), 1) if n > 1 else None)
    except Exception as e:      # noqa: BLE001
        row["chat_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    smp.stop_ev.set()
    smp.join(5)
    row.update(peak_rss_mb=round(smp.peak_rss), swap_growth_mb=round(smp.swap_peak - smp.swap0),
               machine_used_base_mb=round(smp.used0), machine_used_peak_mb=round(smp.used_peak),
               pressure_worst={0: "?", 1: "normal", 2: "warn", 4: "critical"}.get(smp.worst, str(smp.worst)),
               free_pct_min=smp.free_pct_min, pressure_warn_sec=round(smp.warn_sec))
    started = row.get("context_started")
    if c["format"] == "gguf" and isinstance(started, int):
        need = fitmod.need_mb(c["size"] / (1 << 20), c.get("kv_mb_per_1k"), started)
        row.update(fit_need_mb=need, fit_budget_mb=fitmod.model_budget_mb(row["ram_mb"]),
                   fit_budget_8gb_mb=fitmod.model_budget_mb(8192), rss_minus_need_mb=row["peak_rss_mb"] - need,
                   machine_delta_minus_need_mb=row["machine_used_peak_mb"] - row["machine_used_base_mb"] - need)
    elif c.get("resident_mb"):
        row["build_resident_mb"] = c["resident_mb"]
    org_run(org, "stop", timeout=120)
    return row


def lamq_install_check(org: Path) -> dict:
    """Install the lamq engine alone (pinned archive, sha256) and import the module its one in-archive link points
    to (written as a copy since 0.1.7-test build 2; run 50128745713 refused the archive)."""
    t0 = time.time()
    r = org_run(org, "engines", "install", "lamq", timeout=1800)
    row = {"id": "lamq-engine-install", "context": "-", "format": "lamq", "install_sec": round(time.time() - t0)}
    if r.returncode != 0:
        return dict(row, error="engine install failed: " + (r.stderr or r.stdout)[-400:])
    out = org_run(org, "engines").stdout
    home = next((ln.split("installed at ", 1)[1].strip() for ln in out.splitlines()
                 if ln.strip().startswith("lamq") and "installed at" in ln), "")
    py = Path(home) / "python" / "bin" / "python3"
    link = Path(home) / "src" / "runtime_mlx" / "inkling" / "_format_metadata.py"
    same = (link.is_file() and not link.is_symlink() and
            link.read_bytes() == (Path(home) / "src" / "runtime_cuda" / "format_metadata.py").read_bytes())
    ok, err = False, "no python"
    if py.is_file():      # imports MLX: may fail on a machine without a Metal GPU (recorded, not a failed install)
        p = subprocess.run([str(py), "-c", "import runtime_mlx.cli; print('ok')"], capture_output=True, text=True,
                           timeout=300)
        ok, err = p.returncode == 0 and "ok" in p.stdout, "" if p.returncode == 0 else (p.stderr or "")[-160:]
    return dict(row, installed=bool(home), link_copied_same_bytes=same, cli_import_ok=ok,
                note=("installed; linked file copied" if same else "installed; linked file NOT the same")
                + ("; cli imports" if ok else "; cli import: " + err))


def main(a: list[str]) -> int:
    def opt(n, d=None):
        return a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else d
    org, out = Path(opt("--org")).resolve(), Path(opt("--out")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    only = set((opt("--only") or "").split(",")) - {""}
    cat = {c["id"]: c for c in json.loads((KIT / "lib" / "install" / "models.json").read_text())["models"]}
    gpu = metal()
    print("GPU: " + gpu, flush=True)
    (out / "gpu.txt").write_text(gpu + "\n")
    rows = []
    no_gpu = gpu.startswith("no Metal")
    if no_gpu and any(cat.get(m, {}).get("format") == "lamq" for m, _ in CANDIDATES if not only or m in only):
        try:
            row = lamq_install_check(org)
        except Exception as e:      # noqa: BLE001  (a timeout here must not cost the memory rows)
            row = {"id": "lamq-engine-install", "context": "-", "error": f"{type(e).__name__}: {e}"[:300]}
        print(json.dumps(row), flush=True)
        rows.append(row)
        with open(out / "small_mac.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
    tried_lamq = False
    for mid, ctx in CANDIDATES:
        if only and mid not in only:
            continue
        if no_gpu and cat.get(mid, {}).get("format") == "lamq":
            if tried_lamq:
                row = {"id": mid, "context": ctx, "format": "lamq",
                       "skipped": "no Metal GPU on this machine: MLX builds are measured on a Mac with one"}
                rows.append(row)
                with open(out / "small_mac.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")
                continue
            tried_lamq = True
        print(f"== {mid} @ {ctx}", flush=True)
        try:
            row = measure(org, mid, ctx, cat, "--quick" in a)
        except Exception as e:      # noqa: BLE001
            row = {"id": mid, "context": ctx, "error": f"{type(e).__name__}: {e}"[:400]}
        print(json.dumps(row), flush=True)
        rows.append(row)
        with open(out / "small_mac.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
        if not (mid == "qwen3.5-4b" and ctx != 32768):      # the 4B file serves its three rows
            remove_model(mid, cat)
    md = [f"GPU: {gpu}", ""] + (["**No Metal GPU: first-word and tok/s are CPU numbers, not Mac speeds (the owner "
                                 "measures speed on a Mac). Memory numbers hold.**", ""] if no_gpu else []) + [
          "| model | context | ready s | engine RSS MB | fit predicted MB (budget) | machine used MB (base -> peak) "
          "| swap +MB | pressure (s in warn) | first word s | tok/s | tools | note |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        mu = f"{r.get('machine_used_base_mb', '')} -> {r.get('machine_used_peak_mb', '')}" if r.get("machine_used_peak_mb") else ""
        md.append(f"| {r['id']} | {r.get('context_started') or r.get('context')} | {r.get('ready_sec', '')} | "
                  f"{r.get('peak_rss_mb', '')} | "
                  f"{str(r['fit_need_mb']) + ' (' + str(r['fit_budget_mb']) + ')' if r.get('fit_need_mb') else ''} | "
                  f"{mu} | {r.get('swap_growth_mb', '')} | "
                  f"{r.get('pressure_worst', '')}{' (' + str(r['pressure_warn_sec']) + ')' if r.get('pressure_warn_sec') else ''} | "
                  f"{r.get('ttft_sec', '')} | "
                  f"{r.get('tok_per_sec', '')} | {r.get('tool_call_ok', '')} | "
                  f"{' '.join(str(r.get('skipped') or r.get('error') or r.get('chat_error') or r.get('note') or '').split()).replace('|', '/')[:160]} |")
    (out / "small_mac.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
