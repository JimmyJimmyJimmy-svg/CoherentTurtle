#!/usr/bin/env python3
"""make_fixtures.py — regenerate docs/console/fixtures/*.json: real gateway responses for a sample organism, so
console UI work can mock against them. Builds a throwaway organism under /tmp with the test stub agents (no network,
no keys), starts `organism serve`, records the responses, and replaces the temp path with <organism-root>.

  python3 docs/console/make_fixtures.py          (writes docs/console/fixtures/)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "fixtures"
TMP = Path(tempfile.mkdtemp(prefix="seedling-fixtures."))
ROOT = TMP / "bakery"
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("ORGANISM_", "STUB_")) and k != "WATERING_DOMAIN"}
ENV.update(PATH=f"{KIT}/tests/runtime/stub_bin:{KIT}/bin:{os.environ.get('PATH', '')}", ORGANISM_MIN_FREE_MB="1",
           ORGANISM_ROOT=str(ROOT), GIT_CONFIG_NOSYSTEM="1", ORGANISM_SERVE_POLL_SEC="0.3")
AB = ["--anti-binder", "do it without asking", "--why-rejected", "not mine to decide",
      "--resurrection", "the owner delegates this kind of decision"]


def org(*a, env=None, check=True):
    r = subprocess.run(["organism", *a], capture_output=True, text=True, env=dict(ENV, **(env or {})), cwd=str(ROOT))
    if check and r.returncode != 0:
        sys.exit(f"organism {' '.join(a)} failed: {r.stderr}")
    return r.stdout.strip()


def wall(src, dst, typ, msg, cite="F-CT-12: checked the files", **kw):
    args = ["wall", "write", "--from", src, "--to", dst, "--type", typ, "--cite", cite, *AB]
    if "payload" in kw:
        args += ["--payload-json", json.dumps(kw["payload"])]
    if msg:
        args += ["--message", msg]
    return org(*args)


def build():
    subprocess.run(["organism", "init", str(ROOT), "--name", "bakery", "--binder",
                    "Keep the bakery's orders, invoices and customer mail running without the owner chasing them."],
                   check=True, capture_output=True, env=ENV)
    org("speciate", "steward", "ops", "--binder", "Orders and invoices go out correct and on time.")
    org("speciate", "steward", "growth", "--binder", "New customers find us and come back.")
    org("speciate", "subroot", "sub-billing", "--parent", "steward-ops", "--binder", "Every invoice is right and sent within a day.")
    org("speciate", "subroot", "sub-support", "--parent", "steward-ops", "--binder", "Customer mail answered within a day.")
    org("speciate", "subroot", "sub-content", "--parent", "steward-growth", "--binder", "One useful post a week.")
    org("water", "sub-billing", "--task", "Send the March invoices.", "--wait")
    org("water", "sub-content", "--task", "Draft the spring menu post.", "--wait")
    wall("steward-ops", "sub-support", "REQUEST", "Answer the three open wholesale enquiries.")
    f = wall("sub-support", "steward-ops", "REQUEST", "Need the wholesale price list to answer enquiries.")
    org("wall", "ack", f, "--status", "ACCEPTED", "--by", "steward-ops")
    org("wall", "ack", f, "--status", "FAILED", "--by", "steward-ops", "--result", "price list file is missing")
    adj = {
        "question": "Which supplier should we use for flour from April?",
        "context": {"background": "Two quotes came in. Mill A is cheaper; Mill B delivered on time all of last year.",
                    "wall_references": [{"path": "walls/sub-billing-to-steward-ops", "label": "quote comparison"}],
                    "canon_citations": ["F-CT-6: the owner decides suppliers"]},
        "options": [
            {"id": "mill-a", "label": "Mill A", "description": "cheaper, two late deliveries last year",
             "custom_element": {"kind": "markdown", "content": "**cheaper**, lead time three days"}},
            {"id": "mill-b", "label": "Mill B", "description": "on time all year", "recommended": True,
             "custom_element": {"kind": "markdown", "content": "**on time all year**, lead time two days"}},
            {"id": "split", "label": "Split between both", "description": "keeps a fallback"}],
        "input_type": "single-select", "urgency": "elevated",
        "recommendation": "Mill B: a late flour delivery costs more than the saving.",
        "blocked_dispatches": ["sub-billing: April purchase order"]}
    wall("sub-billing", "owner", "OWNER_ADJUDICATION", None, "F-CT-6: supplier choice is the owner's", payload=adj)
    adj2 = {"question": "Publish the spring menu post this Friday?",
            "context": {"background": "Draft is in stewards/growth/sub-roots/sub-content/outputs/spring-menu.md"},
            "options": [], "input_type": "approve-with-notes", "urgency": "routine"}
    wall("sub-content", "owner", "OWNER_ADJUDICATION", None, "F-CT-6: brand voice is the owner's", payload=adj2)
    adj3 = {"question": "Rank next month's priorities", "context": {"background": "Pick the order we work in."},
            "options": [{"id": "wholesale", "label": "Wholesale accounts"}, {"id": "website", "label": "New website"},
                        {"id": "loyalty", "label": "Loyalty cards"}],
            "input_type": "rank-order", "urgency": "critical"}
    wall("steward-ops", "owner", "OWNER_ADJUDICATION", None, "F-CT-6: priorities are the owner's", payload=adj3)
    wall("steward-growth", "owner", "REPORT", "Weekly: 2 posts published, 41 new newsletter sign-ups.")
    org("surprise", "file", "--originator", "sub-support", "--direction",
        "A wholesale customer asked for invoices in a format we do not produce (UBL XML).", "--urgency", "elevated",
        "--affects", "sub-billing", "--anti-binder", "answer by hand every time")
    (ROOT / "stewards/growth/sub-roots/sub-content/outputs/spring-menu.md").write_text(
        "# Spring menu\n\nRhubarb tarts are back from April 3.\n")
    (ROOT / "stewards/ops/sub-roots/sub-billing/outputs/march-invoices.csv").write_text(
        "invoice,customer,total\n2026-031,Cafe North,412.00\n2026-032,Corner Deli,188.50\n")
    subprocess.Popen(["organism", "water", "sub-support", "--task", "Answer the wholesale enquiries."],
                     env=dict(ENV, STUB_SLEEP="600", ORGANISM_PULSE_SEC="1"), cwd=str(ROOT),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).wait()
    time.sleep(1.5)


def main() -> int:
    try:
        build()
        owner = org("serve", "token", "create", "--name", "owner", "--scope", "owner")
        agent = org("serve", "token", "create", "--name", "concierge", "--scope", "agent")
        p = subprocess.Popen(["organism", "serve", "--port", "0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, env=ENV, cwd=str(ROOT))
        port = int(p.stdout.readline().split("127.0.0.1:")[1].split()[0])
        base = f"http://127.0.0.1:{port}"

        def call(method, path, tok=owner, body=None):
            rq = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None
                                        else None, headers={"Authorization": f"Bearer {tok}",
                                                            "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(rq, timeout=60) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                return json.loads(e.read())
        try:
            fx = {}
            fx["snapshot"] = call("GET", "/api/v1/snapshot")
            fx["members"] = {m["id"]: call("GET", f"/api/v1/members/{m['id']}") for m in fx["snapshot"]["members"]}
            fx["walls"] = call("GET", "/api/v1/walls?limit=100")
            fx["decisions"] = call("GET", "/api/v1/decisions")
            first = fx["decisions"]["decisions"][0]["path"]
            supplier = next(d["path"] for d in fx["decisions"]["decisions"] if "sub-billing" in d["path"])
            fx["adjudication_request"] = call("GET", f"/api/v1/wall?path={first}")
            fx["adjudication_request_single_select"] = call("GET", f"/api/v1/wall?path={supplier}")
            fx["surprises"] = call("GET", "/api/v1/surprises")
            fx["usage"] = call("GET", "/api/v1/usage")
            fx["log_summary"] = call("GET", "/api/v1/members/sub-billing/log")
            fx["artifacts"] = call("GET", "/api/v1/members/sub-content/artifacts")
            fx["artifact"] = call("GET", "/api/v1/members/sub-content/artifact?path="
                                         "stewards/growth/sub-roots/sub-content/outputs/spring-menu.md")
            fx["action_proposed"] = call("POST", "/api/v1/commands/wind_down", tok=agent,
                                         body={"member": "sub-support", "message": "Wrap up for today."})
            fx["actions"] = call("GET", "/api/v1/actions")
            fx["decide_request_body"] = {"path": supplier, "option": ["mill-b"], "notes": "Reliability first."}
            fx["decide_result"] = call("POST", "/api/v1/decisions/decide", body=fx["decide_request_body"])
            resp = sorted((ROOT / "walls/owner-to-sub-billing").glob("*_OWNER_ADJUDICATION_RESPONSE.json"))[-1]
            fx["adjudication_response"] = {"path": str(resp.relative_to(ROOT)), "wall": json.loads(resp.read_text())}
            time.sleep(1)
            fx["events"] = call("GET", "/api/v1/events?since=-1&limit=200")
            fx["commands"] = call("GET", "/api/v1/commands")
            # one SSE sample
            tk = call("POST", "/api/v1/stream-ticket")["ticket"]
            since = fx["events"]["events"][-4]["id"]
            lines = []
            with urllib.request.urlopen(f"{base}/api/v1/events/stream?ticket={tk}&since={since}", timeout=10) as r:
                for raw in r:
                    lines.append(raw.decode())
                    if sum(l.startswith("id: ") for l in lines) >= 3:
                        break
            fx["_sse_sample"] = "".join(lines)
        finally:
            p.terminate()
            org("stop", "sub-support", "--grace", "0", check=False)
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
        for k, v in fx.items():
            name = k.lstrip("_")
            if isinstance(v, str):
                text = v
                suffix = ".txt"
            else:
                text = json.dumps(v, indent=2, ensure_ascii=False) + "\n"
                suffix = ".json"
            text = text.replace(str(ROOT), "<organism-root>").replace(str(TMP), "<tmp>")
            (OUT / f"{name}{suffix}").write_text(text)
        leaked = [f.name for f in OUT.iterdir() if "/tmp/" in f.read_text() or owner in f.read_text()]
        if leaked:
            sys.exit(f"fixtures hold a temp path or token: {leaked}")
        print(f"fixtures: {len(fx)} files in {OUT}")
        return 0
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
