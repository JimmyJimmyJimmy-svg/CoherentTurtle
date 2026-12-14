"""open_limits.py — how long one answer of an open-pipe model may be (owner 2026-12-14, the Snake game: an 8192-token
cap cut the model off in the middle of writing a file, and the request was dropped).

output_cap(ep, base): for a model server on this machine, as much as its context allows while leaving room for the
prompt and the work so far: half the context, at most 32,000 tokens (OpenCode's own ceiling for one answer), never
less than the endpoint's own 'output' setting. A hosted endpoint keeps its 'output' setting (its provider sets the
real limit). "output_limit" in the endpoint, when set, is used as it is. The same for every session on that model, whichever runs it (the turtle or the organism).
"""
from __future__ import annotations

import re

LOCAL = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+(/|$)")
CEILING = 32000


def output_cap(ep: dict, base: str | None = None, budget: int | None = None) -> int:
    """budget: the session's context budget (lib/context_budget.py, the engine's loaded context minus the buffer);
    when given, half of it replaces half of the endpoint's context setting."""
    if isinstance(ep.get("output_limit"), int) and ep["output_limit"] > 0:
        return int(ep["output_limit"])      # set by hand for this endpoint: used as it is
    own = int(ep.get("output") or 8192)
    url = base if base is not None else str(ep.get("base_url") or "")
    if not LOCAL.match(url or "") or "@" in (url or ""):
        return own
    ctx = int(budget or ep.get("context") or 32768)
    return max(min(own, ctx // 2), min(CEILING, ctx // 2))
