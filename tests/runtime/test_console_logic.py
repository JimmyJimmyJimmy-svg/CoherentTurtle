#!/usr/bin/env python3
"""Console logic without a browser or a gateway: the yes-no mapping in console.js (an owner's click must never be
recorded as the opposite answer; contradictory or unclear options are refused, not guessed) and wall attribution
(a member's message goes out under its own name, never as the owner)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
sys.path.insert(0, str(KIT / "core" / "serve"))
PASS = FAIL = 0


def check(desc, cond):
    global PASS, FAIL
    PASS, FAIL = (PASS + 1, FAIL) if cond else (PASS, FAIL + 1)
    print(f"  {'ok  ' if cond else 'FAIL'} {desc}")


def js_func(src, name):
    m = re.search(r"^function " + name + r"\(.*?^}\n", src, re.S | re.M)
    return m.group(0) if m else ""


def yes_no_cases():
    src = (KIT / "core" / "serve" / "console" / "console.js").read_text()
    code = js_func(src, "yesNo") + js_func(src, "yesNoMappable")
    cases = {
        "plain": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
        "id-only": [{"id": "yes", "label": "Ship it"}, {"id": "no", "label": "Hold for now"}],
        "label-only": [{"id": "a", "label": "Yes, ship"}, {"id": "b", "label": "No, hold"}],
        "loose-no-label": [{"id": "yes", "label": "No problem, ship it"}, {"id": "no", "label": "Hold for now"}],
        "swapped": [{"id": "yes", "label": "no thanks"}, {"id": "no", "label": "yes please"}],
        "short-ids-contradict": [{"id": "n", "label": "yes please"}, {"id": "y", "label": "no thanks"}],
        "unmappable": [{"id": "ship", "label": "ship it"}, {"id": "hold", "label": "hold off"}],
    }
    prog = code + "\nconst C=" + json.dumps(cases) + ";const out={};for(const k in C){out[k]={each:C[k].map(yesNo)," \
        "ok:yesNoMappable({options:C[k]})}};console.log(JSON.stringify(out));"
    r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
    return json.loads(r.stdout) if r.returncode == 0 else None


def main() -> int:
    if not shutil.which("node"):
        print("  skip yes-no mapping (no node)")
    else:
        o = yes_no_cases()
        check("console.js yesNo/yesNoMappable run in node", o is not None)
        if o:
            check("plain yes/no maps", o["plain"] == {"each": ["yes", "no"], "ok": True})
            check("ids say it, labels do not: ids win", o["id-only"] == {"each": ["yes", "no"], "ok": True})
            check("labels say it, ids do not: labels win", o["label-only"] == {"each": ["yes", "no"], "ok": True})
            check("'No problem, ship it' with id yes is refused, never recorded as no",
                  o["loose-no-label"]["each"][0] is None and o["loose-no-label"]["ok"] is False)
            check("swapped id/label refused", o["swapped"]["ok"] is False and o["swapped"]["each"] == [None, None])
            check("short ids contradicting labels refused", o["short-ids-contradict"]["ok"] is False)
            check("options saying neither are not answerable in the console", o["unmappable"]["ok"] is False)
    import commands as cm  # noqa: E402
    seen = {}
    cm.settings = lambda root: {}
    import pil  # noqa: E402
    pil.endpoints = lambda root: {"crawler", "steward-ops", "concierge"} | pil.ENDPOINTS_EXTRA
    cm.propose = lambda root, v, a, ctx: seen.update(a=dict(a)) or {"status": "confirmation_required"}
    base = {"to": "steward-ops", "type": "NOTE", "message": "m", "anti_binder": "x", "why_rejected": "y",
            "resurrection": "z"}
    cm.run(Path("/nonexistent"), "write_wall", dict(base), {"surface": "cli", "scope": "agent", "actor": "crawler"})
    check("a member's wall goes out from the member", seen.get("a", {}).get("from") == "crawler")
    try:
        cm.run(Path("/nonexistent"), "write_wall", dict(base, **{"from": "owner"}),
               {"surface": "cli", "scope": "agent", "actor": "crawler"})
        check("a member cannot write as the owner", False)
    except cm.CommandError as e:
        check("a member cannot write as the owner", e.args and "as itself" in str(e))
    seen.clear()
    cm.run(Path("/nonexistent"), "write_wall", dict(base), {"surface": "http", "scope": "agent",
                                                             "actor": "agent:concierge", "is_concierge": True})
    check("the owner's concierge still writes for the owner", seen.get("a", {}).get("from") in (None, "", "owner"))
    seen.clear()
    cm.run(Path("/nonexistent"), "write_wall", dict(base), {"surface": "http", "scope": "agent",
                                                             "actor": "agent:crawler"})
    check("an HTTP agent token writes as its own name", seen.get("a", {}).get("from") == "crawler")
    seen.clear()
    cm.run(Path("/nonexistent"), "write_wall", dict(base), {"surface": "http", "scope": "agent",
                                                             "actor": "agent:concierge"})
    check("a stored token named 'concierge' is not the concierge", seen.get("a", {}).get("from") == "concierge")
    seen.clear()
    cm.run(Path("/nonexistent"), "write_wall", dict(base), {"surface": "mcp", "scope": "agent", "actor": "owner:me",
                                                            "owner_token": True})
    check("the owner's own token over /mcp writes as owner", seen.get("a", {}).get("from") in (None, "", "owner"))
    for who, frm in (("agent:crawler", "steward-ops"), ("agent:crawler", "owner"), ("agent:owner", None),
                     ("agent:bot", None), ("agent:all", None),
                     ("owner:me", None)):
        try:
            cm.run(Path("/nonexistent"), "write_wall", dict(base, **({"from": frm} if frm else {})),
                   {"surface": "http", "scope": "agent", "actor": who})
            check(f"{who} cannot write as {frm or 'owner'}", False)
        except cm.CommandError:
            check(f"{who} cannot write as {frm or 'owner'}", True)
    print(f"test_console_logic.py: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
