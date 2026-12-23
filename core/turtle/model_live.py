"""model_live.py — what the local model is doing right now, for the app (owner 2026-12-14: "the last step was just a
loading screen for about 2m without any context"; "in between steps is very slow and it doesn't show what's happening").

Read only; nothing here changes what a session does. Sources, all on this machine:
  - the engine's own log (logs/model-engine.log, llama-server): 'load_model: loading model', 'model loaded',
    'listening on', 'prompt processing, n_tokens = N, progress = 0.51', 'n_gen = 100, tg = 0.85 t/s, tg_3s = 1.2 t/s'
  - the engine process's resident memory against the model's size on disk, while it loads (llama.cpp memory-maps the
    file, so what is resident is what has been read; mlx-lm reads it all into memory)
  - the turn's tap (lib/live_tap.py, <turtle private state>/live_tap.json): the words as they are written, tokens
    per second, whether the model is still reading the request

  load_status(root)            -> {phase, model, pct, pct_from, since_sec, detail} or None (no engine of Turtle's own)
  answer_status(root, since)   -> {phase, prompt_pct, tokens, tokens_per_sec, text, thinking, since_sec, slow_why}
  python3 model_live.py ROOT   -> both, as JSON (organism turtle loading --json)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
for _p in (str(KIT / "lib"), str(HERE), str(KIT / "core" / "model")):
    if _p not in sys.path:
        sys.path.append(_p)      # after what the caller already has (never shadows its modules)

EP = "engine"
START = re.compile(r"(load_model: loading model|^main: loading model|keyed_proxy: starting|llama_server: initializing)")
LOADED = re.compile(r"(model loaded|listening on|server is listening|Starting httpd|Uvicorn running)", re.I)
PROMPT = re.compile(r"prompt processing, n_tokens =\s*(\d+), progress =\s*([0-9.]+)")
GEN = re.compile(r"n_gen =\s*(\d+), tg =\s*([0-9.]+) t/s(?:, tg_3s =\s*([0-9.]+) t/s)?")
TS = re.compile(r"^(\d+)\.(\d\d)\.(\d{3})\.(\d+) ")       # llama.cpp log time since start: m.ss.mmm.uuu


def _log(root: Path) -> Path:
    return root / "logs" / f"model-{EP}.log"


def _tail(p: Path, n: int = 262144) -> list[str]:
    try:
        with open(p, "rb") as fh:
            fh.seek(max(0, p.stat().st_size - n))
            return fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def _since_start(lines: list[str]) -> list[str]:
    """The lines of the engine's last start (a log is appended to by every start)."""
    idx = [i for i, x in enumerate(lines) if START.search(x)]
    if not idx:
        return lines
    i = idx[-1]
    while i > 0 and idx and (i - 1) in idx:      # 'initializing' then 'loading model' belong to one start
        i -= 1
    return lines[i:]


def _model_bytes(path: str | None) -> int:
    if not path:
        return 0
    p = Path(path)
    try:
        if p.is_dir():
            return sum(f.stat().st_size for f in p.glob("*.safetensors"))
        m = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", p.name)
        if m:      # a split GGUF: every part counts
            return sum(f.stat().st_size for f in p.parent.glob(p.name[:m.start()] + "-*-of-" + m[2] + ".gguf"))
        return p.stat().st_size
    except OSError:
        return 0


def _choice(root: Path) -> dict | None:
    try:
        import model as modelmod
        return modelmod.choice(root)
    except Exception:      # noqa: BLE001
        return None


def model_name(ch: dict | None) -> str:
    if not ch:
        return "the model"
    n = ch.get("name") or ch.get("api_model") or ch.get("model") or ""
    if not n and ch.get("path"):
        n = Path(ch["path"]).stem
    return re.sub(r"-0000\d-of-0000\d$", "", str(n)) or "the model"


def load_status(root: Path) -> dict | None:
    """Where the turtle's own engine is in starting: phase starting | loading | ready | stopped, with a real
    percentage while loading when one can be measured (resident memory of the engine against the model's size)."""
    ch = _choice(root)
    if not ch or ch.get("engine") in ("unsloth", "lmstudio"):
        return None
    try:
        import model as modelmod
        pids = modelmod.engine_pids(root, ch)
    except Exception:      # noqa: BLE001
        pids = []
    lg = _log(root)
    lines = _since_start(_tail(lg))
    try:
        mt = lg.stat().st_mtime
    except OSError:
        mt = None
    out = {"model": model_name(ch), "engine": ch.get("engine") or "llama.cpp", "phase": "stopped", "pct": None,
           "pct_from": None, "since_sec": None, "detail": None}
    if not pids:
        return out
    started = None
    if lines and mt:         # the engine stamps each line with the time since it started (m.ss.mmm.uuu)
        m = next((TS.match(x) for x in reversed(lines) if TS.match(x)), None)
        if m:
            started = mt - (int(m[1]) * 60 + int(m[2]) + int(m[3]) / 1000)
    out["since_sec"] = int(time.time() - started) if started else None
    if any(LOADED.search(x) for x in lines):
        out["phase"] = "ready"
        return out
    out["phase"] = "loading"
    size = _model_bytes(ch.get("path"))
    try:
        import organism_proc as proc
        allp = set(pids)
        try:          # the MLX server runs under the keyed proxy: count the engine's children too
            import watch
            for p in pids:
                allp |= set(watch.descendants(p))
        except Exception:      # noqa: BLE001
            pass
        rss = sum((proc.rss_kb(p) or 0) for p in allp) * 1024
    except Exception:      # noqa: BLE001
        rss = 0
    if size and rss:
        out["pct"] = max(1, min(99, int(rss * 100 / size)))
        out["pct_from"] = "memory"
        out["detail"] = f"{rss / (1 << 30):.1f} of {size / (1 << 30):.1f} GB read into memory"
    return out


def _tap(root: Path) -> dict:
    try:
        import slot as slotmod
        p = slotmod.state_base() / slotmod.org_id(root) / "turtle" / "live_tap.json"
        j = json.loads(p.read_text())
        return j if isinstance(j, dict) else {}
    except Exception:      # noqa: BLE001
        return {}


def tap_file(root: Path) -> Path:
    import slot as slotmod
    return slotmod.state_dir(root) / "live_tap.json"


def answer_status(root: Path, since: float) -> dict | None:
    """What the model is doing in this turn: reading (the request; with the engine's own progress), thinking / writing
    (words as they come, tokens per second), or idle (the agent is running tools, not the model)."""
    now = time.time()
    t = _tap(root)
    if t and (t.get("at") or 0) < since - 1:
        t = {}          # left from an earlier turn
    lines = [x for x in _since_start(_tail(_log(root), 131072))]
    try:
        log_age = now - _log(root).stat().st_mtime
    except OSError:
        log_age = None
    prompt = None
    gen = None
    for x in lines[-400:]:
        m = PROMPT.search(x)
        if m:
            prompt = (int(m[1]), float(m[2]))
            gen = None              # a new request: its generation has not begun
            continue
        g = GEN.search(x)
        if g:
            gen = (int(g[1]), float(g[2]), float(g[3]) if g[3] else None)
    out = {"phase": "idle", "prompt_pct": None, "tokens": None, "tokens_per_sec": None, "text": None,
           "thinking": False, "since_sec": None, "slow_why": None, "last_token_sec": None}
    in_flight = bool(t.get("in_flight"))
    if in_flight:
        sent = t.get("sent_at") or now
        if not t.get("first_token_at"):
            out["phase"] = "reading"
            out["since_sec"] = int(now - sent)
            # the engine's progress line for this request (a line at 100% left by the previous one is not)
            if prompt and prompt[1] < 1.0 and log_age is not None and log_age < now - sent + 1:
                out["prompt_pct"] = int(prompt[1] * 100)
        else:
            out["phase"] = "thinking" if t.get("thinking") else "writing"
            out["since_sec"] = int(now - t["first_token_at"])
            n = int(t.get("tokens") or 0)
            dt = max(0.5, (t.get("last_token_at") or now) - t["first_token_at"])
            out["tokens"] = n
            out["tokens_per_sec"] = round(n / dt, 1) if n > 1 else None
            out["last_token_sec"] = int(now - (t.get("last_token_at") or now))
        out["text"] = (t.get("text") or "")[-400:] or None
    elif not t and gen and log_age is not None and log_age < 20:
        out["phase"] = "writing"       # no tap (an older turn): the engine's own counter still says it is working
        out["tokens"] = gen[0]
        out["tokens_per_sec"] = gen[2] if gen[2] is not None else gen[1]
    elif t.get("done_at"):
        out["since_sec"] = int(now - t["done_at"])        # the model answered; the agent is working with it
    rate = out["tokens_per_sec"]
    if (out["phase"] in ("writing", "thinking") and rate is not None and rate < 3) or (
            out["phase"] == "reading" and (out["since_sec"] or 0) > 60):
        out["slow_why"] = slow_why(root)
    return out


def slow_why(root: Path) -> str | None:
    """Plain words for a slow local model when memory is the reason (the model is bigger than what fits)."""
    ch = _choice(root)
    if not ch or ch.get("format") != "gguf" or not ch.get("path"):
        return None
    try:
        import found as foundmod
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1 << 20)
        fit = foundmod.gguf_fit(Path(ch["path"]), _model_bytes(ch["path"]), ram)
    except Exception:      # noqa: BLE001
        return None
    if fit.get("how") == "moe":
        return ("This model is bigger than the memory it can use on this Mac, so parts of it are read from the disk "
                "as it works. That makes it slow; a smaller model answers faster.")
    if fit.get("how") == "too_big":
        return "This model needs more memory than this Mac has free, so it is slow. A smaller model answers faster."
    return None


def main(a: list[str]) -> int:
    root = Path(a[0] if a else os.environ.get("ORGANISM_ROOT") or ".").resolve()
    print(json.dumps({"load": load_status(root), "answer": answer_status(root, 0)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
