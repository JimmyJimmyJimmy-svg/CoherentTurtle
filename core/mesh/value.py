"""value.py — what a connection gave you (Turtle 0.2 M6, plans/MESH_IMMUNE_PLAN.md "M6 Mesh value").

Counts only, worked out on this Mac when the person looks, from records Turtle already keeps:
  - the mesh's own record (<mesh home>/ledger.jsonl, append-only): items you shared that arrived, items that arrived
    from them or were refused, messages both ways;
  - the record of received items (<private state>/turtle/artifact_ledger.jsonl): which of their items you opened,
    saved out or gave to a task;
  - your internet projects: parts that turtle delivered and you accepted.
Nothing is written and nothing is sent: there is no new data on the wire and no second store that could drift from the
records it counts (F-CT-14). No titles, notes, message text, file names or hashes are read into the result: numbers
and dates only. A task cannot change these numbers: the mesh home is denied to every turn and the private state is
write-denied (core/turtle/access.py).

CLI: organism mesh value [ID] [--json]
  -> {"v": 1, "links": {ID: VALUE}}          (every link; one link with ID)
VALUE = {"name", "shared_with_them", "received", "opened", "saved", "used_in_task", "refused", "bytes_received",
         "bytes_sent", "messages_sent", "messages_received", "parts_accepted", "days", "first", "last", "summary"}
  days  = different days with an exchange (an item either way, a message either way, an accepted part)
  first/last = first and last such day (YYYY-MM-DD, UTC), or null
  summary = one plain sentence for the person ("Nothing yet." when there is nothing)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core" / "turtle"))

FIELDS = ("shared_with_them", "received", "opened", "saved", "used_in_task", "refused", "bytes_received", "bytes_sent",
          "messages_sent", "messages_received", "parts_accepted")
WANT = ('"share"', '"msg"', '"got"', '"offer"')      # ledger lines worth parsing (rows are written with sort_keys)


def _blank() -> dict:
    return {**{k: 0 for k in FIELDS}, "_days": set()}


def _int(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1 << 40 else 0


def _day(at) -> str | None:
    return at[:10] if isinstance(at, str) and len(at) >= 10 and at[4:5] == "-" and at[7:8] == "-" else None


def _mesh_rows(root: Path):
    try:
        f = open(root / "ledger.jsonl", errors="replace")
    except OSError:
        return
    with f:
        for line in f:
            if not any(w in line for w in WANT):
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and isinstance(r.get("link"), str):
                yield r


def _from_mesh(root: Path, tally: dict) -> None:
    sent_bytes: dict[str, int] = {}     # our offer id -> bytes (from the "queued" row)
    in_bytes: dict[tuple, int] = {}     # (link, their offer id) -> bytes (from the "ask"/"fetching" row)
    for r in _mesh_rows(root):
        lid, d, k, res, day = r["link"], r.get("dir"), r.get("kind"), r.get("result"), _day(r.get("at"))
        offer = r.get("offer") if isinstance(r.get("offer"), str) else None
        if d == "out" and k == "offer" and res == "queued" and offer:
            sent_bytes[offer] = _int(r.get("bytes"))
            continue
        if d == "in" and k == "offer" and res in ("ask", "fetching") and offer:
            in_bytes[(lid, offer)] = _int(r.get("bytes"))
            continue
        t = tally.setdefault(lid, _blank())
        hit = False
        if d == "in" and k == "got" and res == "delivered":
            t["shared_with_them"] += 1
            t["bytes_sent"] += sent_bytes.get(offer or "", 0)
            hit = True
        elif d == "in" and k == "share" and res == "received":
            t["received"] += 1
            t["bytes_received"] += in_bytes.get((lid, offer or ""), 0)
            hit = True
        elif d == "in" and ((k == "share" and res == "refused") or (k == "offer" and res == "refused")):
            t["refused"] += 1                   # a cost of the connection, shown as one
        elif d == "out" and k == "msg" and res == "sent":
            t["messages_sent"] += 1
            hit = True
        elif d == "in" and k == "msg" and res == "accepted":
            t["messages_received"] += 1
            hit = True
        if hit and day:
            t["_days"].add(day)


def _from_items(state_dir: Path, tally: dict) -> None:
    try:
        import artifact_ledger as al
        rows = al._events(state_dir)
    except Exception:      # noqa: BLE001  (no record yet, or unreadable: nothing to count)
        return
    owner: dict[str, str] = {}
    for r in rows:
        if r.get("op") == "add" and r.get("origin") == "shared" and isinstance(r.get("link"), str) \
                and isinstance(r.get("id"), str):
            owner.setdefault(r["id"], r["link"])
    seen: dict[str, set] = {"opened": set(), "saved": set(), "used": set()}
    for r in rows:
        op = r.get("op")
        if op in seen and r.get("id") in owner:
            seen[op].add(r["id"])
    for op, field in (("opened", "opened"), ("saved", "saved"), ("used", "used_in_task")):
        for ident in seen[op]:
            tally.setdefault(owner[ident], _blank())[field] += 1


def _from_projects(st, tally: dict) -> None:
    """Parts a linked internet turtle delivered and you accepted (matched by its turtle-net address, as `mesh shared`
    matches project members)."""
    proot = st.root / "projects"
    by_ep = {(lk.get("net_peer") or {}).get("endpoint"): lid for lid, lk in st.links.items()
             if (lk.get("net_peer") or {}).get("endpoint")}
    if not by_ep or not proot.is_dir():
        return
    try:
        import mesh
        P = mesh._project()
        with P.Home(proot) as h:
            for p in P._projects(h):
                eps = {mb.get("fid"): (mb.get("net") or {}).get("endpoint") for mb in p.m.get("members", [])}
                for d in (p.s.get("deliverables") or {}).values():
                    if not isinstance(d, dict) or d.get("state") != "accepted":
                        continue
                    lid = by_ep.get(eps.get(d.get("from_fid")))
                    if lid:
                        t = tally.setdefault(lid, _blank())
                        t["parts_accepted"] += 1
                        if _day(d.get("accepted_at")):
                            t["_days"].add(_day(d.get("accepted_at")))
    except Exception:      # noqa: BLE001  (projects off or unreadable: nothing to count)
        return


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def summary(v: dict) -> str:
    bits = []
    if v["received"]:
        extra = [x for x in (f"{v['opened']} opened" if v["opened"] else "",
                             f"{v['saved']} saved" if v["saved"] else "",
                             f"{v['used_in_task']} given to a task" if v["used_in_task"] else "") if x]
        bits.append(_plural(v["received"], "item") + (f" ({', '.join(extra)})" if extra else ""))
    if v["parts_accepted"]:
        bits.append(_plural(v["parts_accepted"], "project part") + " you accepted")
    if v["messages_received"]:
        bits.append(_plural(v["messages_received"], "message"))
    if bits:
        s = "Gave you " + ", ".join(bits[:-1]) + (" and " if len(bits) > 1 else "") + bits[-1]
        s += f", on {v['days']} different days." if v["days"] > 1 else "."
    else:
        s = "Nothing from them yet." if v["shared_with_them"] or v["messages_sent"] else "Nothing yet."
    if v["shared_with_them"]:
        s += f" You shared {_plural(v['shared_with_them'], 'item')} with them."
    if v["refused"]:
        s += f" {_plural(v['refused'], 'item')} from them refused."
    return s


def tally(st) -> dict:
    """{link id: VALUE} for every link in st.links (links with nothing yet get zeros)."""
    import share
    raw: dict[str, dict] = {}
    _from_mesh(st.root, raw)
    _from_items(share.state_dir(st.root), raw)
    _from_projects(st, raw)
    out = {}
    for lid, link in st.links.items():
        t = raw.get(lid) or _blank()
        days = sorted(t.pop("_days"))
        v = {"name": share._known_name(link), **{k: t[k] for k in FIELDS}, "days": len(days),
             "first": days[0] if days else None, "last": days[-1] if days else None}
        v["summary"] = summary(v)
        out[lid] = v
    return out


def main(st, args: list[str]) -> dict:
    lid = next((a for a in args if not a.startswith("-")), None)
    if lid is not None:
        import mesh
        mesh.need_link(st, lid)
    allv = tally(st)
    return {"v": 1, "links": {lid: allv[lid]} if lid is not None else allv}
