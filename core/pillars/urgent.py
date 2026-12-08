#!/usr/bin/env python3
"""organism urgent — signed URGENT signals (walls/URGENT_<member-id>.json, or URGENT_all.json for everyone).

  organism urgent send <member-id|all> --message "..." [--from ID] [--wind-down]
  organism urgent verify <file>        exit 0 if the HMAC is valid, 1 otherwise
  organism urgent whoami               the member whose directory holds $PWD (used by the hook)

The signature is HMAC-SHA256 over the JSON without its `_hmac` field (sorted keys, compact separators), keyed by
.organism/urgent_hmac.key (made by `organism init`, mode 600). The urgency hook delivers only valid signals.
--wind-down asks the member to move to WIND_DOWN (finish loops, write HANDOFF.md, close): the generic 'sleep'.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "core" / "registry")]
import pil  # noqa: E402
from pil import oc  # noqa: E402


def _key(root: Path) -> bytes:
    k = root / ".organism" / "urgent_hmac.key"
    try:
        key = k.read_text().strip().encode()
    except OSError:
        key = b""
    if len(key) < 32:
        oc.die(f"URGENT signing key at {k} is missing or too short (organism init makes one; or write 32+ random characters)")
    return key


def _body(d: dict) -> bytes:
    return json.dumps({k: v for k, v in d.items() if k != "_hmac"}, sort_keys=True, separators=(",", ":")).encode()


def sign(root: Path, d: dict) -> dict:
    d = dict(d)
    d["_hmac"] = hmac.new(_key(root), _body(d), hashlib.sha256).hexdigest()
    return d


def verify(root: Path, p: Path) -> bool:
    d = pil.read_json(p)
    if not isinstance(d, dict) or not isinstance(d.get("_hmac"), str):
        return False
    return hmac.compare_digest(d["_hmac"], hmac.new(_key(root), _body(d), hashlib.sha256).hexdigest())


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    root = oc.org_root()
    cmd, rest = argv[0], argv[1:]
    if cmd == "send":
        ap = argparse.ArgumentParser(prog="organism urgent send")
        ap.add_argument("target")
        ap.add_argument("--message", required=True)
        ap.add_argument("--from", dest="src", default="root")
        ap.add_argument("--wind-down", action="store_true")
        a = ap.parse_args(rest)
        if a.target not in pil.endpoints(root) - {"owner"}:
            oc.die(f"unknown member '{a.target}'")
        d = sign(root, {"type": "URGENT", "target": a.target, "source": a.src, "created_at": oc.utc_now(),
                        "action": "WIND_DOWN" if a.wind_down else "READ_AND_ACT", "message": a.message})
        p = root / "walls" / f"URGENT_{a.target}.json"
        pil.write_json(p, d)
        pil.events.emit(root, "urgent_sent", member=a.target, action=d["action"], by=a.src)
        print(p.relative_to(root))
        return 0
    if cmd == "verify":
        p = Path(rest[0]) if rest else None
        if p is None:
            oc.die("usage: organism urgent verify <file>")
        ok = verify(root, p)
        print(f"{'VALID' if ok else 'INVALID'}: {p}")
        return 0 if ok else 1
    if cmd == "whoami":
        import reg
        m = reg.member_for_path(reg.load(root), root, Path.cwd())
        if m:
            print(m["id"])
        return 0 if m else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
