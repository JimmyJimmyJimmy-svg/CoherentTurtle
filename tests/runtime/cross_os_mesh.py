#!/usr/bin/env python3
"""W7 cross-OS mesh check: a Windows turtle and a Mac turtle link through the turtle relay in one CI run, then each
pings the other, sends a message, and shares an artifact; each side checks what arrived (windows.yml jobs
`mesh-windows` + `mesh-mac`). The pairing code crosses between the two runners as a run artifact (it is single-use
and only links two throwaway test turtles).

  cross_os_mesh.py setup    <work> <name>                 consent + a small picture as a finished artifact
  cross_os_mesh.py invite   <work> <code-file>            connect invite -> code
  cross_os_mesh.py join     <work> <code-file>            connect join with that code
  cross_os_mesh.py exchange <work> <result.json> [min]    sync until linked; ping, message, share; wait for the
                                                          other side's pong, message and item (default 25 min)
  cross_os_mesh.py wait-artifact <name> <dest> [min]      wait for another job of THIS run to upload <name>, unzip it
                                                          to <dest> (GITHUB_TOKEN with actions: read)

Exit 0 only when every check passed; the result file lists each.
"""
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
LINGER_S = 180
sys.path[:0] = [str(KIT / "core" / "mesh"), str(KIT / "core" / "turtle")]


def env(work: Path) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k not in ("ORGANISM_ROOT", "ORGANISM_TURN", "ORGANISM_MEMBER", "WATERING_DOMAIN", "ORGANISM_PIPE_USED")}
    e.update(MESH_HOME=str(work / "mesh"), HOME=str(work / "home"), TURTLE_TEST_AUTO_RECEIVE="1",
             TURTLE_APP_VERSION=os.environ.get("TURTLE_APP_VERSION", "0.2.2"))
    return e


def mesh(work: Path, *args, ok=True):
    if args[:2] == ("share", "send"):                         # as the app: prepare first, send what was seen
        pre = mesh(work, "share", "prepare", args[2])
        args = (*args, "--seen", pre.get("seen", ""))
    r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "mesh" / "mesh.py"), *args, "--json"],
                       capture_output=True, text=True, env=env(work), cwd=str(work), timeout=300,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        if ok:
            raise SystemExit(f"mesh {args[:2]}: {r.stderr.strip()[-600:]}")
        return {"error": r.stderr.strip()[-300:]}
    return json.loads(r.stdout)


def picture(tag: str) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * 2 for _ in range(2))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"teSt", tag.encode() * 64) + chunk(b"IEND", b""))


def setup(work: Path, name: str):
    import artifact_ledger as al
    (work / "home" / "work").mkdir(parents=True, exist_ok=True)
    c = mesh(work, "consent")
    mesh(work, "on", "--agree-all", c["version"], "--name", name)
    p = work / "home" / "work" / f"from-{name.lower()}.png"
    p.write_bytes(picture(name))
    sd = work / "turtle"
    sd.mkdir(parents=True, exist_ok=True)
    row = al.file_row(str(p), "promoted", promoted=True)
    al._append(sd, [row])
    (work / "artifact.json").write_text(json.dumps({"id": row["id"], "name": name}))
    print(json.dumps({"ok": True, "name": name, "artifact": row["id"]}))


def peer(work: Path):
    links = [l for l in mesh(work, "status").get("links", []) if not l.get("is_jimmy")]
    return links[0] if links else None


def exchange(work: Path, out: Path, minutes: float):
    import quarantine as Q
    me = json.loads((work / "artifact.json").read_text())
    res = {"os": sys.platform, "me": me["name"], "checks": {}, "log": []}
    t_end = time.time() + minutes * 60
    sent = False
    link = None
    done_at = 0.0

    def note(k, v):
        if k not in res["checks"]:
            res["checks"][k] = v
            res["log"].append(f"{time.strftime('%H:%M:%S')} {k}: {v}")
            print(res["log"][-1], flush=True)

    while time.time() < t_end:
        mesh(work, "sync", ok=False)
        link = peer(work)
        if link and link.get("state") == "live":
            note("linked", f"{link.get('name')} ({link.get('carrier')})")
            if not sent:
                mesh(work, "ping", link["id"])
                mesh(work, "message", link["id"], "--text", f"hello from {me['name']} on {sys.platform}")
                mesh(work, "share", "send", me["id"], "--to", link["id"], "--note", f"from {sys.platform}")
                sent = True
                note("sent", "ping, message, share")
            if link.get("last_pong"):
                note("pong", link["last_pong"])
            msgs = mesh(work, "messages", link["id"], ok=False).get("messages", [])
            got = [m for m in msgs if m.get("dir") == "in" and m.get("kind") == "msg"]
            if got:
                note("message_in", got[-1].get("text", "")[:120])
            items = Q.overview(work / "turtle").get("items", [])
            if items:
                p = Path(items[0]["path"])
                note("share_in", f"{p.name} {p.stat().st_size} B sha256 {hashlib.sha256(p.read_bytes()).hexdigest()[:16]}")
            outs = mesh(work, "share", "list", ok=False).get("out", [])
            if outs and outs[0].get("state") == "delivered":
                note("share_delivered", "the other turtle confirmed")
            if all(k in res["checks"] for k in ("pong", "message_in", "share_in", "share_delivered")):
                done_at = done_at or time.time()
                if time.time() - done_at > LINGER_S:     # keep answering: the other side may still be waiting
                    break
        time.sleep(10)
    if t_end <= time.time() and done_at:
        res["log"].append("time ran out while lingering for the other side (own checks passed)")
    need = ("linked", "sent", "pong", "message_in", "share_in", "share_delivered")
    res["missing"] = [k for k in need if k not in res["checks"]]
    res["ok"] = not res["missing"]
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({"ok": res["ok"], "missing": res["missing"]}))
    mesh(work, "project", "net", "stop", ok=False)
    sys.exit(0 if res["ok"] else 1)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def api(path: str, raw=False):
    """GitHub REST for this repository. Artifact zips answer with a redirect to storage: that URL is fetched without
    our token (urllib would forward the Authorization header, and the storage refuses it)."""
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                          "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=120) as r:
            b = r.read()
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise
        with urllib.request.urlopen(e.headers["Location"], timeout=300) as r:
            b = r.read()
    return b if raw else json.loads(b)


def wait_artifact(name: str, dest: Path, minutes: float):
    run = os.environ["GITHUB_RUN_ID"]
    t_end = time.time() + minutes * 60
    while time.time() < t_end:
        arts = api(f"actions/runs/{run}/artifacts?per_page=100").get("artifacts", [])
        hit = [a for a in arts if a["name"] == name and not a.get("expired")]
        if hit:
            data = api(f"actions/artifacts/{hit[0]['id']}/zip", raw=True)
            dest.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.namelist():             # plain relative names only (sub-folders allowed)
                    parts = m.replace("\\", "/").split("/")
                    if m.startswith(("/", "\\")) or ":" in m or any(p in ("", ".", "..") for p in parts[:-1]):
                        raise SystemExit(f"unexpected name in {name}: {m}")
                z.extractall(dest)
            print(f"{name}: arrived after waiting; files {sorted(os.listdir(dest))}")
            return
        time.sleep(20)
    raise SystemExit(f"{name} did not arrive within {minutes} min (the other runner may not have started)")


def main(a):
    cmd = a[0] if a else ""
    if cmd == "setup":
        setup(Path(a[1]), a[2])
    elif cmd == "invite":
        inv = mesh(Path(a[1]), "connect", "invite")
        Path(a[2]).write_text(inv["code"])
        print(json.dumps({"ok": True}))
    elif cmd == "join":
        mesh(Path(a[1]), "connect", "join", "--code", Path(a[2]).read_text().strip())
        print(json.dumps({"ok": True}))
    elif cmd == "exchange":
        exchange(Path(a[1]), Path(a[2]), float(a[3]) if len(a) > 3 else 25)
    elif cmd == "wait-artifact":
        wait_artifact(a[1], Path(a[2]), float(a[3]) if len(a) > 3 else 60)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
