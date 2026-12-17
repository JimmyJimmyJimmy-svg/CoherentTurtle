#!/usr/bin/env python3
"""organism mesh project, internet carrier glue (Turtle 0.1.6, PRELIMINARY).

`project.py` holds every check and opens no sockets. This module is the only part of the toolkit that starts
turtle-net (the network helper) and talks to it over its private control socket:

- it starts turtle-net only while projects are on AND an internet project or a waiting pairing code needs it, and
  stops it otherwise, so with the mesh off (or no internet project) no network socket exists;
- before and after each project command it hands turtle-net the allow-list computed by `project.net_config`;
- it runs pairing codes: `invite` opens a code (472-amber-falcon) carrying the signed invitation, `look`/`join` with
  such a code pair with the inviter and keep the invitation, `sync` collects finished pairings.

Settings (file <net folder>/settings.json, environment overrides): relay URL, rendezvous id, relay_only, bind.
Until the turtle relay is live (milestone N4) there is no default relay: internet projects need one set.
Spec: docs/mesh/NET.md.
"""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project as P  # noqa: E402

SOCK_TIMEOUT = 90


def settings() -> dict:
    s = P.read_json(P.net_folder() / "settings.json", {})
    env = os.environ
    if env.get("TURTLE_NET_RELAY"):
        s["relay"] = env["TURTLE_NET_RELAY"]
    if env.get("TURTLE_NET_RENDEZVOUS"):
        s["rendezvous"] = env["TURTLE_NET_RENDEZVOUS"]
    if env.get("TURTLE_NET_RELAY_ONLY"):
        s["relay_only"] = env["TURTLE_NET_RELAY_ONLY"] == "1"
    if env.get("TURTLE_NET_BIND"):                    # tests on one box: loopback only, never a public listener
        s["bind"] = env["TURTLE_NET_BIND"].split(",")
    return s


def binary() -> Path:
    if os.environ.get("TURTLE_NET_BIN"):
        return Path(os.environ["TURTLE_NET_BIN"])
    here = Path(__file__).resolve()
    for c in (here.parent / "turtle-net" / "turtle-net",                    # built next to the source
              here.parents[2] / "bin" / "turtle-net"):                     # the app bundle (N3)
        if c.is_file():
            return c
    raise P.Refused("turtle-net is not installed in this build")


def sock_path() -> Path:
    return P.home().parent / "net" / "ctl.sock"      # no mkdir here: folder-only users never get a net folder


def ask(req: dict, timeout=SOCK_TIMEOUT) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(sock_path()))
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
            if len(buf) > 8 << 20:
                raise P.Refused("turtle-net answered too much")
    except OSError:
        raise P.Refused("turtle-net is not answering")
    finally:
        s.close()
    try:
        return json.loads(buf)
    except ValueError:
        raise P.Refused("turtle-net gave a damaged answer")


def running() -> bool:
    if not sock_path().exists():
        return False
    try:
        return bool(ask({"op": "status"}, timeout=5).get("ok"))
    except P.Refused:
        return False


def start() -> dict:
    st = settings()
    if not st.get("relay"):
        raise P.Refused("no turtle relay is set yet (Settings > Turtle mesh > Relay); internet projects need one")
    cmd = [str(binary()), "run", "--dir", str(P.net_folder()), "--relay", st["relay"]]
    if st.get("rendezvous"):
        cmd += ["--rendezvous", st["rendezvous"]]
    if st.get("relay_only"):
        cmd += ["--relay-only"]
    for b in st.get("bind", []):
        cmd += ["--bind", b]
    log = os.open(P.net_folder() / "turtle-net.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                            start_new_session=True, close_fds=True)
    os.close(log)
    line = proc.stdout.readline()
    proc.stdout.close()
    try:
        up = json.loads(line)
    except ValueError:
        proc.wait(timeout=5)
        raise P.Refused("turtle-net did not start (see turtle-net.log in the mesh folder)")
    for _ in range(50):
        if running():
            return up
        time.sleep(0.1)
    raise P.Refused("turtle-net started but does not answer")


def stop():
    if running():
        try:
            ask({"op": "stop"}, timeout=5)
        except P.Refused:
            pass
        for _ in range(50):
            if not running():
                break
            time.sleep(0.1)
    try:
        sock_path().unlink()
    except OSError:
        pass


def status() -> dict:
    if not running():
        start()
    st = ask({"op": "status"})
    if not st.get("ok"):
        raise P.Refused("turtle-net is not answering")
    return st


def me(h) -> dict:
    P.need_net_consent(h)
    st = status()
    return {"endpoint": st["endpoint"], "relay": settings().get("relay")}


def upkeep(h, pull=False, tags=None) -> dict:
    """Collect finished pairings, hand turtle-net the current allow-list, optionally pull now; stop it if nothing
    needs it. Returns what the pull reported (or {})."""
    if not P.net_needed(h):
        stop()
        return {}
    status()
    for pid, iid, code in P.waiting_pairings(h):
        r = ask({"op": "pair_result", "code": code})
        if r.get("state") == "done":
            P.take_join_card(h, pid, iid, r.get("peer_card"))
        elif r.get("state") in ("failed", "unknown"):
            P.pair_failed(h, pid, iid, r.get("why", "the code was not used"))
    r = ask({"op": "config", **P.net_config(h)})
    if not r.get("ok"):
        raise P.Refused(f"turtle-net refused the list of peers ({r.get('error')})")
    if not P.net_needed(h):
        stop()
        return {}
    if pull:
        return ask({"op": "sync", **({"tags": tags} if tags else {})})
    return {}


def summary(pulled: dict) -> dict:
    got = sum(x["result"].get("got", 0) for x in pulled.get("pulled", []))
    errs = [x["result"]["error"] for x in pulled.get("pulled", []) if x["result"].get("error")]
    refused = sum(len(x["result"].get("refused", [])) for x in pulled.get("pulled", []))
    return {"files_received": got, "peers_unreachable": len(errs), "refused_by_transport": refused}


def run(cmd, args) -> object:
    """Commands that need turtle-net; None = not ours (project.main handles it, then upkeep runs)."""
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or not args[i - 1].startswith("--"))]
    code = P.arg(args, "--code", "")
    with P.Home(P.home()) as h:
        if cmd == "new" and "--internet" in args:
            P.need_on(h)
            pf = P.arg(args, "--plan-file")
            plan = Path(pf).read_text(errors="replace") if pf else P.arg(args, "--plan", "")
            out = P.cmd_new(h, "", P.arg(args, "--name", ""), P.arg(args, "--binder", ""), plan, net=me(h))
            upkeep(h)
            return out
        if cmd == "invite":
            p = P.Project(h, P.find_pid(h, pos[0] if pos else ""))
            if p.s.get("carrier") != "internet":
                return None
            card = P.invite_card(h, p.pid, P.arg(args, "--domain", ""))
            status()
            r = ask({"op": "pair_open", "card": {k: card[k] for k in ("kind", "v", "tag", "inv")}})
            if not r.get("ok"):
                P.pair_failed(h, p.pid, card["iid"], r.get("error", "no code"))
                raise P.Refused(r.get("error", "could not open a code"))
            P.set_invite_code(h, p.pid, card["iid"], r["code"])
            return {"code": r["code"], "domain": card["inv"]["body"]["domain"], "expires_in_minutes": 10,
                    "say": "Read this code to one person you know (or send it in a way you trust). It works once, "
                           "for 10 minutes. They see the invitation, and join after they agree and you then say yes "
                           "to their name and fingerprint. Compare fingerprints."}
        if cmd in ("look", "join") and P.pair_code(code):
            P.need_on(h)
            try:
                P.read_paired_invite(h, code)
            except P.Refused:
                card = P.join_card(h, **me(h))
                r = ask({"op": "pair_join", "code": code, "card": card})
                if not r.get("ok"):
                    raise P.Refused(r.get("error", "pairing failed"))
                P.take_invite_card(h, code, r.get("peer_card"))
            if cmd == "look" and "--json" in args:
                return P.look_data(h, "", code)
            if cmd == "look":
                return P.cmd_look(h, "", code).replace("--folder <folder> ", "")
            out = P.cmd_join(h, "", code, P.arg(args, "--agree", ""))
            upkeep(h)
            return out
        if cmd == "sync":
            P.need_on(h)
            pulled = upkeep(h, pull=True)
            out = P.cmd_sync(h, P.find_pid(h, pos[0]) if pos else None)
            if pulled:
                out["internet"] = summary(pulled)
            return out
        if cmd == "net":
            sub = pos[0] if pos else "status"
            if sub == "explain" and "--json" in args:
                return {"version": P.NET_EXPLAIN_VERSION, "title": "Internet connections",
                        "sections": [{"heading": hd, "text": x} for hd, x in P.NET_EXPLAIN]}
            if sub == "explain":
                return "\n".join([f"{hd}\n  {x}\n" for hd, x in P.NET_EXPLAIN] +
                                 [f"To turn them on: organism mesh project net on --agree {P.NET_EXPLAIN_VERSION}"])
            if sub == "on":
                return P.cmd_net_on(h, P.arg(args, "--agree", ""))
            if sub == "off":
                out = P.cmd_net_off(h)
                stop()
                return out
            if sub == "status":
                return {"running": running(), "needed": P.net_needed(h), "settings": settings(),
                        **({"status": ask({"op": "status"})} if running() else {})}
            if sub == "stop":
                stop()
                return {"running": running()}
            raise P.Refused("net explain | net on --agree V | net off | net status | net stop")
    return None


def main(argv) -> int:
    if not argv or argv[0] in ("-h", "--help", "help", "explain"):
        return P.main(argv)
    cmd, args = argv[0], argv[1:]
    try:
        out = run(cmd, args)
    except Exception as e:  # noqa: BLE001  (one sentence, never a traceback)
        if os.environ.get("MESH2_DEBUG") == "1":
            raise
        if not isinstance(e, P.Refused):
            e = P.Refused(f"something went wrong ({type(e).__name__}); nothing more was sent")
        print(f"project: {e.args[0] if e.args and isinstance(e.args[0], str) else e}", file=sys.stderr)
        return 2
    if out is not None:
        print(out if isinstance(out, str) else json.dumps(out, indent=1))
        return 0
    rc = P.main(argv)
    try:                                   # after any other command: the allow-list follows the new state
        if P.home().is_dir():
            with P.Home(P.home()) as h:
                if running() or P.net_needed(h):
                    upkeep(h)
    except P.Refused as e:
        print(f"project: {e}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
