#!/usr/bin/env python3
"""context_budget.py — how much context one session may use, read from the model that serves it (owner 2026-12-14:
"If my Mac can only hold 128K context, then that is the absolute upper limit (with a ~10% buffer) for a single session").

The same for every session on the same model, whichever runs it (the turtle or the organism): the budget comes from
the model, never from the run mode.

  window(root, pipe, env)  -> {"tokens", "source", "detail"}
      open pipe, model server on this machine: the context the engine actually loaded, asked from the engine
        (llama.cpp / Unsloth: GET /props default_generation_settings.n_ctx, the per-request context after --fit;
        LM Studio: loaded_context_length; vLLM: max_model_len)                          source "engine"
      engine not answering or not telling: the context it was started with (the endpoint's "context", which is
        the -c the turtle passes to llama.cpp)                                           source "launch settings"
      hosted open endpoint: its "context" setting                                        source "endpoint setting"
      claude / codex / gemini / antigravity: the harness's own window (PIPE_WINDOW)      source "pipe default"
      ORGANISM_CONTEXT_WINDOW=<tokens> (environment, else .env) overrides all            source "set by hand"
  budget(root, pipe, env)  -> window + {"buffer", "budget", "wrap_at", "end_at", "compact_at"}
      budget     = window x (1 - buffer); buffer = ORGANISM_CONTEXT_BUFFER (default 0.10, 0..0.5). The hard ceiling:
                   prompt, reads, tool output and answers of the session must fit inside it.
      wrap_at    = where the session is told to write its handoff and end (URGENT signal)
      end_at     = where the session is ended between two model steps; the next session continues from
                   .swarms/HANDOFF.md, so a step never runs past the budget
                   (both shown for a session that starts empty: 70% / 85%; a real session counts from its own first
                   step: session_marks)
      compact_at = 95% of budget: where OpenCode would compact on its own (a fallback only; the end comes first)
  step_context(obj)        -> tokens in the model's context after one model step, from one JSON line of a session
                              log (OpenCode step_finish, Claude Code assistant usage), else None
CLI: context_budget.py <organism-root> <pipe> [--json]
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_probe  # noqa: E402

LOCAL = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+(/|$)")
# the harnesses' own context windows (what the agent CLI itself works with); not a per-model table
PIPE_WINDOW = {"claude": 200_000, "codex": 272_000, "gemini": 1_000_000, "antigravity": 1_000_000}
BUFFER_DEFAULT = 0.10
WRAP, END, COMPACT = 0.70, 0.85, 0.95     # wrap/end shown for a session that starts empty; see session_marks
END_MAX, TOO_SMALL = 0.93, 0.70
HOPELESS = 0.90         # 0.1.8-test.4: the start alone takes this much of the budget: the session cannot do one step
                        # of work (owner 2026-12-23 at ~14K: "it just keeps looping, running out of context before it
                        # can start on anything"); it is ended at once and not continued (run_session)


def _envs(root: Path, env: dict | None) -> dict:
    out = model_probe.env_file(root)
    out.update({k: v for k, v in (env if env is not None else os.environ).items() if v})
    return out


def _endpoint(root: Path, pipe: str, e: dict) -> tuple[str, dict]:
    reg = model_probe._endpoints(root) or {}
    name = pipe.split(":", 1)[1] if ":" in pipe else (e.get("OPEN_PIPE_ENDPOINT") or reg.get("default", "local"))
    return name, (reg.get("endpoints") or {}).get(name, {}) or {}


def engine_context(base: str, key: str | None, timeout: float = 1.0) -> tuple[int | None, str]:
    """The context a running model server loaded, as it reports it (None when it does not say). A server that does
    not answer the first probe is not asked again (a busy or stopped engine costs at most one timeout)."""
    b = base.rstrip("/")
    srv = re.sub(r"/v1$", "", b)
    st, _, j = model_probe.get(srv + "/props", key, timeout)
    if st == 0:
        return None, ""
    if st == 200 and isinstance(j, dict):
        n = (j.get("default_generation_settings") or {}).get("n_ctx") or j.get("n_ctx")
        if isinstance(n, int) and n > 0:
            return n, "llama.cpp /props n_ctx"
    st, _, j = model_probe.get(srv + "/api/v0/models", key, timeout)
    if st == 200 and isinstance(j, dict):
        for m in j.get("data") or []:
            if isinstance(m, dict) and m.get("state") == "loaded" and isinstance(m.get("loaded_context_length"), int):
                return m["loaded_context_length"], "LM Studio loaded_context_length"
    st, _, j = model_probe.get(b + "/models", key, timeout)
    if st == 200 and isinstance(j, dict):
        for m in j.get("data") or []:
            if isinstance(m, dict) and isinstance(m.get("max_model_len"), int):
                return m["max_model_len"], "vLLM max_model_len"
    return None, ""


def tokens_value(v) -> int | None:
    """'131072', '131,072', '128K', '1M' -> tokens; anything else None."""
    m = re.fullmatch(r"\s*([\d,_]+(?:\.\d+)?)\s*([kKmM]?)\s*", str(v or ""))
    if not m:
        return None
    try:
        n = float(m[1].replace(",", "").replace("_", ""))
    except ValueError:
        return None
    n *= {"k": 1024, "m": 1_000_000}.get(m[2].lower(), 1)
    return int(n) if n >= 2048 else None


def window(root: Path, pipe: str | None, env: dict | None = None, model: str | None = None) -> dict:
    root = Path(root)
    e = _envs(root, env)
    raw = str(e.get("ORGANISM_CONTEXT_WINDOW") or "").strip()
    hand = tokens_value(raw)
    if raw and not hand:
        hand_note = f"ORGANISM_CONTEXT_WINDOW={raw!r} is not a number of tokens (e.g. 131072 or 128K); ignored. "
    else:
        hand_note = ""
    base_pipe = str(pipe or "claude").split(":", 1)[0]
    if base_pipe != "open":
        if hand:
            return {"tokens": hand, "source": "set by hand", "detail": "ORGANISM_CONTEXT_WINDOW"}
        mdl = str(model or e.get("ANTHROPIC_MODEL") or "") if base_pipe == "claude" else str(model or "")
        if base_pipe == "claude" and "[1m]" in mdl.lower():
            return {"tokens": 1_000_000, "source": "model name", "detail": f"{mdl}: a 1M-context model"}
        return {"tokens": PIPE_WINDOW.get(base_pipe, 200_000), "source": "pipe default",
                "detail": hand_note + f"the {base_pipe} harness's usual context window"}
    name, ep = _endpoint(root, pipe or "open", e)
    url = ep.get("base_url") or e.get(ep.get("base_url_env") or "", "")
    conf = int(ep.get("context") or 32768)
    w = _open_window(e, name, url, conf, ep, hand, hand_note)
    w["endpoint"] = name
    return w


def _open_window(e: dict, name: str, url: str, conf: int, ep: dict, hand, hand_note: str) -> dict:
    if url and LOCAL.match(url) and "@" not in url:
        n, how = engine_context(url, model_probe.endpoint_key(ep, e) or None)
        if n:
            if hand and hand < n:        # by hand smaller than what the engine holds: taken; never larger
                return {"tokens": hand, "source": "set by hand",
                        "detail": f"ORGANISM_CONTEXT_WINDOW (the engine holds {n:,})"}
            return {"tokens": n, "source": "engine", "detail": hand_note + f"{how} at {url} (endpoint {name})"
                    + (f"; ORGANISM_CONTEXT_WINDOW={hand:,} is more than the engine holds, not used" if hand else "")}
        if hand:
            return {"tokens": hand, "source": "set by hand", "detail": "ORGANISM_CONTEXT_WINDOW"}
        return {"tokens": conf, "source": "launch settings",
                "detail": hand_note + f"the engine at {url} did not report its context; using the context it is "
                                      f"started with (endpoint {name})"}
    if hand:
        return {"tokens": hand, "source": "set by hand", "detail": "ORGANISM_CONTEXT_WINDOW"}
    return {"tokens": conf, "source": "endpoint setting", "detail": hand_note + f"endpoint {name}'s context setting"}


def buffer(root: Path, env: dict | None = None) -> float:
    """ORGANISM_CONTEXT_BUFFER: 0.10, 10% or 10 (a number of 1 or more is read as a percentage); at most half."""
    v = str(_envs(Path(root), env).get("ORGANISM_CONTEXT_BUFFER") or "").strip()
    try:
        f = float(v.rstrip("%")) if v else BUFFER_DEFAULT
        if v.endswith("%") or f >= 1:      # 10 or 10% = 10%; 1 = 1%
            f /= 100
    except ValueError:
        f = BUFFER_DEFAULT
    return min(0.5, max(0.0, f))


def budget(root: Path, pipe: str | None, env: dict | None = None, model: str | None = None) -> dict:
    """The budget. Within one dispatch it is read once (organism water exports ORGANISM_CONTEXT_BUDGET for its pipe),
    so the prompt, the OpenCode config and the session runner use the same numbers."""
    try:
        cached = json.loads((env if env is not None else os.environ).get("ORGANISM_CONTEXT_BUDGET") or "null")
        if isinstance(cached, dict) and cached.get("budget"):
            same = cached.get("pipe") == (pipe or "claude")
            if not same and str(pipe or "").startswith("open") and str(cached.get("pipe", "")).startswith("open"):
                same = cached.get("endpoint") == _endpoint(Path(root), pipe, _envs(Path(root), env))[0]
            if same:
                return cached
    except ValueError:
        pass
    w = window(root, pipe, env, model)
    buf = buffer(root, env)
    b = int(w["tokens"] * (1 - buf))
    return dict(w, window=w["tokens"], buffer=buf, budget=b, wrap_at=int(b * WRAP), end_at=int(b * END),
                compact_at=int(b * COMPACT), pipe=pipe or "claude", metered=metered(pipe))


LEAN_WINDOW = 32768      # the prompt's small_context rule (core/water/prompt.py): 32K or less


def lean_start(b: dict) -> bool:
    """A window this small gets the lean OpenCode start (lib/pipes/opencode/lean.js). Keyed on the model's window
    only, never on the run mode (parity, owner 2026-12-14)."""
    return 0 < int(b.get("window") or 0) <= LEAN_WINDOW


def metered(pipe: str | None) -> bool:
    """Pipes whose session logs carry the context in use after each step (the watcher can act on them)."""
    return str(pipe or "claude").split(":", 1)[0] in ("claude", "open")


def measured_start(root: Path, pipe: str | None) -> int | None:
    """How much context the harness itself takes before a session's first step, measured on this organism: the median
    of the last sessions' first step on this pipe (logs/usage.jsonl context.first). None before the first session."""
    base = str(pipe or "claude").split(":", 1)[0]
    vals = []
    try:
        with open(Path(root) / "logs" / "usage.jsonl", "rb") as fh:
            fh.seek(max(0, (Path(root) / "logs" / "usage.jsonl").stat().st_size - 400_000))
            for raw in fh.read().splitlines():
                try:
                    u = json.loads(raw)
                except ValueError:
                    continue
                c = u.get("context") if isinstance(u, dict) else None
                if isinstance(c, dict) and isinstance(c.get("first"), int) and \
                        str(u.get("pipe") or "").split(":", 1)[0] == base:
                    vals.append(c["first"])
    except OSError:
        return None
    vals = sorted(vals[-9:])
    return vals[len(vals) // 2] if vals else None


def session_marks(b: dict, first: int) -> dict:
    """Where one session wraps up and ends, counted from its own first step (the harness's prompt, tools and charters
    are already in context then: ~10K tokens for OpenCode, ~35K for Claude Code, measured 2026-12-14). The room left
    is the budget minus that start: wrap at 60% of the room, end at 80% of it, never past END_MAX of the budget (so
    the next request still fits). too_small: the start alone takes TOO_SMALL of the budget or more; such a session is
    not split by budget (it would end at once and loop), and the reason is recorded."""
    room = max(0, b["budget"] - first)
    if first >= b["budget"] * TOO_SMALL:
        return {"too_small": True, "hopeless": first >= b["budget"] * HOPELESS, "first": first, "wrap_at": None,
                "end_at": None}
    return {"too_small": False, "first": first, "wrap_at": int(first + room * 0.60),
            "end_at": int(min(first + room * 0.80, b["budget"] * END_MAX))}


def step_context(o, input_only: bool = False) -> int | None:
    """Tokens in the model's context after one model step (prompt incl. cached part + that step's answer); with
    input_only, the prompt side only (a session's start must not include its first answer). Lines of a Claude
    subagent (parent_tool_use_id set) are not the session's own context and give None."""
    if not isinstance(o, dict) or o.get("parent_tool_use_id"):
        return None
    typ = str(o.get("type") or "")
    part = o.get("part") if isinstance(o.get("part"), dict) else o
    if "step_finish" in typ or "step-finish" in str(part.get("type", "")):
        tk = part.get("tokens") or {}
        if not isinstance(tk, dict):
            return None
        c = tk.get("cache") if isinstance(tk.get("cache"), dict) else {}
        parts = (tk.get("input"), c.get("read"), c.get("write")) + (() if input_only else
                                                                       (tk.get("output"), tk.get("reasoning")))
        n = sum(int(x or 0) for x in parts)
        return n or None
    msg = o.get("message") if isinstance(o.get("message"), dict) else None
    if typ == "assistant" and msg and isinstance(msg.get("usage"), dict):
        u = msg["usage"]
        keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens") + \
            (() if input_only else ("output_tokens",))
        n = sum(int(u.get(k) or 0) for k in keys)
        return n or None
    return None


def line(b: dict) -> str:
    """One plain sentence for prompts and the feed."""
    return (f"{b['budget']:,} tokens ({b['window']:,} the model holds, {b['source']}, minus "
            f"{round(b['buffer'] * 100)}% buffer)")


def _member_pipe(root: Path, member: str | None) -> str:
    if os.environ.get("ORGANISM_PIPE_USED") and (not member or member == os.environ.get("ORGANISM_MEMBER")):
        return os.environ["ORGANISM_PIPE_USED"]            # inside a session: the pipe it runs on
    sys.path.insert(0, str(HERE.parent / "core" / "registry"))
    import reg
    r = reg.load(root)
    m = reg.get(r, member or os.environ.get("ORGANISM_MEMBER") or "root") or {}
    return os.environ.get("ORGANISM_PIPE_OVERRIDE") or (reg.effective_pipe(r, m) if m else reg.default_pipe(r))


def main(a: list[str]) -> int:
    """organism context [member] [--pipe P] [--json]: the context budget of that member's sessions (default: this
    session's member, else root). Also: context_budget.py <organism-root> <pipe> [--json]."""
    if a and a[0] in ("-h", "--help"):
        print(__doc__ + "\n" + main.__doc__)
        return 0
    if a and a[0] == "--dispatch":        # organism water: the budget as one JSON line, read once per dispatch
        try:
            print(json.dumps(budget(Path(a[1]), a[2], dict(os.environ, ORGANISM_CONTEXT_BUDGET=""), a[3] or None)))
        except Exception:                # noqa: BLE001  no budget is better than a failed dispatch
            pass
        return 0
    js = "--json" in a
    a = [x for x in a if x != "--json"]
    if len(a) >= 2 and (Path(a[0]) / ".organism").is_dir():
        root, pipe = Path(a[0]), a[1]
    else:
        import organism_common as oc
        root = oc.org_root()
        pipe = a[a.index("--pipe") + 1] if "--pipe" in a and a.index("--pipe") + 1 < len(a) else None
        pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--pipe")]
        pipe = pipe or _member_pipe(root, pos[0] if pos else None)
    b = budget(root, pipe)
    st = measured_start(root, pipe)
    mk = session_marks(b, st) if st else None
    b.update(measured_start=st, marks=mk)
    if js:
        print(json.dumps(b))
        return 0
    if not b["metered"]:
        how = "this pipe's logs do not report context use, so its sessions are not ended by budget"
    elif mk and mk["too_small"]:
        how = (f"the harness's own start (about {st:,}) takes most of it: sessions on this model are not split by "
               "budget; choose a model with more context")
    elif mk:
        how = (f"the harness's own start takes about {st:,} (measured); wrap up at {mk['wrap_at']:,}, ended between "
               f"steps at {mk['end_at']:,}")
    else:
        how = "wrap-up and end points are counted from each session's first step"
    print(f"context budget ({pipe}): " + line(b) + f"\n  {how}\n  {b['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
