"""pil.py — shared helpers for the four pillars (walls, patches, surprises, archive). Stdlib only."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "registry")]
import organism_common as oc  # noqa: E402
import organism_events as events  # noqa: E402,F401  (re-exported for the pillar scripts)

ENDPOINTS_EXTRA = {"owner", "all", "image"}  # valid wall endpoints that are not registry members ("image":
#                                              picture-ready walls from core/model/image.py's worker, normal run mode)
TYPE_RX = re.compile(r"^[A-Z][A-Z0-9_]{1,47}$")
DESC_RX = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
RULE_ID_RX = re.compile(r"\b(?:F-CT-\d+|F-DRIFT-\d+|SA-\d+b?|SW-\d+)\b")

WALL_FLOW = {
    "PENDING": {"ACCEPTED", "IN_PROGRESS", "COMPLETED", "FAILED", "ESCALATED", "DECIDED", "DEFERRED"},
    "ACCEPTED": {"IN_PROGRESS", "COMPLETED", "FAILED"},
    "IN_PROGRESS": {"COMPLETED", "FAILED"},
    "FAILED": {"RETRY", "ESCALATED"},
    "RETRY": {"ACCEPTED", "IN_PROGRESS", "COMPLETED", "FAILED"},
    "ESCALATED": {"COMPLETED"},
    "COMPLETED": set(),
    "DECIDED": set(),                 # owner adjudications only; set by `organism decide`, never by `wall ack`
    "DEFERRED": {"DECIDED", "COMPLETED"},
}
DECIDE_ONLY = {"DECIDED", "DEFERRED"}
MAX_RETRY = 3
SURPRISE_FLOW = {"REPORTED": {"ACKNOWLEDGED", "INTEGRATED", "DEFERRED"},
                 "ACKNOWLEDGED": {"INTEGRATED", "DEFERRED"},
                 "DEFERRED": {"ACKNOWLEDGED", "INTEGRATED"},
                 "INTEGRATED": set()}
URGENCY = ("routine", "elevated", "critical")


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H-%M-%SZ"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def age_hours(s: str | None) -> float | None:
    t = parse_ts(s)
    return None if t is None else round((datetime.now(timezone.utc) - t).total_seconds() / 3600, 1)


def read_json(p: Path):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def write_json(p: Path, obj) -> None:
    oc.atomic_write(Path(p), json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def unique_path(d: Path, stem: str, suffix: str = ".json") -> Path:
    import organism_events
    organism_events.unlink_dir_links(Path(d) / f"{stem}{suffix}")    # not into a link a task left (review M10)
    d.mkdir(parents=True, exist_ok=True)
    p, n = d / f"{stem}{suffix}", 2
    while p.exists():
        p, n = d / f"{stem}-{n}{suffix}", n + 1
    return p


def endpoints(root: Path) -> set[str]:
    reg = read_json(root / ".organism" / "registry.json") or {}
    return {m["id"] for m in reg.get("members", [])} | ENDPOINTS_EXTRA


def anti_binder_ok(ab) -> bool:
    return isinstance(ab, dict) and all(isinstance(ab.get(k), str) and ab.get(k).strip()
                                        for k in ("statement", "why_rejected", "resurrection_condition"))


def wall_problems(w) -> list[str]:
    if not isinstance(w, dict):
        return ["not a JSON object"]
    probs = [f"missing '{k}'" for k in ("id", "source", "target", "type", "status", "created_at", "payload") if k not in w]
    if not anti_binder_ok(w.get("anti_binder")):
        probs.append("anti_binder must have statement, why_rejected, resurrection_condition (F-DRIFT-5)")
    if not w.get("citations"):
        probs.append("citations empty (F-DRIFT-3)")
    if w.get("status") not in WALL_FLOW:
        probs.append(f"unknown status {w.get('status')!r}")
    if w.get("type") == "OWNER_ADJUDICATION":
        import adjudication
        probs += adjudication.request_problems(w)
    return probs


def iter_walls(root: Path):
    """(channel dir name, path, parsed or None) for every wall file in live channels."""
    for d in sorted((root / "walls").glob("*-to-*")):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            yield d.name, f, read_json(f)
