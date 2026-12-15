#!/usr/bin/env python3
"""Stand-in for the GitHub CLI used by tests/mac/test_release_from_ci.sh. State lives in the JSON file named by
STUB_GH_STATE: runs [{id, number, sha, polls (listings before it completes), app (the 'app' job's conclusion), steps,
artifact}], dispatch (what each started run will do, in order), released, dispatched, calls. --jq filters are applied
with the real jq, as gh applies them (raw output)."""
import json, os, subprocess, sys

P = os.environ["STUB_GH_STATE"]
S = json.load(open(P))
S.setdefault("calls", []); S.setdefault("dispatched", []); S.setdefault("released", None)
a = sys.argv[1:]
S["calls"].append(a)


def opt(name):
    return a[a.index(name) + 1] if name in a else None


def out(obj):
    q = opt("--jq")
    if q is None:
        print(json.dumps(obj))
        return
    r = subprocess.run(["jq", "-r", q], input=json.dumps(obj), text=True, capture_output=True)
    sys.stdout.write(r.stdout)
    if r.returncode:
        sys.stderr.write(r.stderr)
        sys.exit(r.returncode)


def save():
    json.dump(S, open(P, "w"), indent=1)


def run_status(r):
    return "completed" if r["polls"] <= 0 else "in_progress"


rc = 0
if a[:2] == ["release", "view"]:
    rc = 0 if S["released"] and S["released"].get("tag") == a[2] else 1
elif a[:2] == ["run", "list"]:
    rows = []
    for r in S["runs"]:
        st = run_status(r)
        concl = None if st != "completed" else ("success" if r["app"] == "success" else "failure")
        rows.append({"databaseId": r["id"], "number": r["number"], "status": st, "conclusion": concl, "headSha": r["sha"]})
        if r["polls"] > 0:
            r["polls"] -= 1
    rows.reverse()  # newest first, as gh lists them
    out(rows)
elif a[:2] == ["run", "view"]:
    r = next(x for x in S["runs"] if str(x["id"]) == a[2])
    done = run_status(r) == "completed"
    out({"jobs": [{"name": "app", "conclusion": r["app"] if done else None, "steps": [{}] * (r["steps"] if done else 0),
                   "labels": [r.get("label", "macos-15")]},
                  {"name": "release", "conclusion": "skipped", "steps": []}]})
elif a[:2] == ["run", "download"]:
    r = next(x for x in S["runs"] if str(x["id"]) == a[2])
    if not r.get("artifact"):
        sys.stderr.write("no artifact\n"); rc = 1
    else:
        d = opt("--dir"); os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "CoherentTurtle-x-%d.dmg" % r["number"]), "wb").write(b"dmg %d" % r["number"])
elif a[:2] == ["release", "create"]:
    files = []
    for x in a[3:]:
        if x.startswith("--"):
            break
        files.append(x)
    names = [os.path.basename(f) for f in files]
    d = os.path.dirname(files[0])
    sums = dict(reversed(l.split()) for l in open(os.path.join(d, "SHA256SUMS.txt")).read().splitlines())
    import hashlib
    ok = all(hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest() == sums.get(n) for n in names[:2])
    S["released"] = {"tag": a[2], "files": names, "sums_ok": ok, "title": opt("--title"),
                     "release_json": json.load(open(os.path.join(d, "release.json"))),
                     "notes": open(opt("--notes-file")).read()}
elif a[:2] == ["workflow", "run"]:
    ref = opt("--ref")
    sha = subprocess.run(["git", "rev-list", "-n", "1", ref], capture_output=True, text=True).stdout.strip()
    k = len(S["dispatched"]) + 1
    spec = S["dispatch"].pop(0) if S["dispatch"] else {"polls": 0, "app": "cancelled", "steps": 0}
    S["runs"].append(dict(spec, id=1000 + k, number=1000 + k, sha=sha))
    S["dispatched"].append({"ref": ref, "workflow": a[2]})
else:
    sys.stderr.write("stub gh: unhandled %r\n" % a); rc = 2
save()
sys.exit(rc)
