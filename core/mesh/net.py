#!/usr/bin/env python3
"""organism mesh project, internet carrier glue (Turtle 0.1.6, PRELIMINARY).

`project.py` holds every check and opens no sockets. This module is the only part of the toolkit that starts
turtle-net (the network helper) and talks to it over its private control socket:

- it starts turtle-net only while projects are on AND an internet project or a waiting pairing code needs it, and
  stops it otherwise, so with the mesh off (or no internet project) no network socket exists;
- before and after each project command it hands turtle-net the allow-list computed by `project.net_config`;
- it runs pairing codes: `invite` opens a code (472-amber-falcon) carrying the signed invitation, `look`/`join` with
  such a code pair with the inviter and keep the invitation, `sync` collects finished pairings.

Since 0.1.6 N3 it also carries pings (turtle-mesh-1) for links made with a code (`organism mesh connect`): the
mesh store keeps the links and every check (mesh.py), this module only pairs, hands turtle-net the merged allow-list
and pulls. One code entry joins either kind: the joiner sends one card holding both its ping card and its project
card, and keeps whichever invitation comes back.

Settings (file <net folder>/settings.json over the bundled relay_default.json; environment overrides): relay URL,
rendezvous id, relay_only, bind. The bundled default is the turtle relay (milestone N4); anyone can set their own
(`organism mesh settings --relay URL#RENDEZVOUS`). Spec: docs/mesh/NET.md.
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
WIN = sys.platform == "win32"
EXE = "turtle-net.exe" if WIN else "turtle-net"
DEFAULT = Path(__file__).resolve().parent / "relay_default.json"     # the turtle relay (N4)
RV_HEX = 64


def settings() -> dict:
    d = P.read_json(DEFAULT, {})
    s = {"relay": d.get("relay", ""), "rendezvous": d.get("rendezvous", ""), "relay_only": False, "default": True}
    own = P.read_json(P.net_folder() / "settings.json", {})
    if own.get("relay") and P.relay_ok(own["relay"]):
        s.update(relay=own["relay"], rendezvous=own.get("rendezvous", ""), default=False)
    elif own.get("relay"):                            # set under 0.1.6 (http, an IP, a local name): no longer used
        s["relay_ignored"] = str(own["relay"])[:200]
    s["relay_only"] = bool(own.get("relay_only", False))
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


def parse_relay(spec: str):
    """'https://relay.example/#<rendezvous id>' -> (url, rendezvous); '' = back to the default."""
    spec = "".join((spec or "").split())
    if not spec:
        return "", ""
    url, _, rv = spec.partition("#")
    if not P.relay_ok(url) or (rv and not P._hex(rv.lower(), RV_HEX)):
        raise P.Refused("a relay looks like https://relay.example/#<64-character pairing id> (https and a public "
                        "name: no IP address, no local-network name)")
    return url, rv.lower()


def allowed_relays(st=None) -> list:
    """The only relays turtle-net will dial a PEER through (F1): the bundled turtle relay and our own setting. A relay
    a peer names in its binding but not on this list is ignored (turtle-net uses our relay instead); with Relay only,
    turtle-net always uses our own relay."""
    st = st or settings()
    d = P.read_json(DEFAULT, {}).get("relay", "")
    out = [r for r in (st.get("relay", ""), d if P.relay_ok(d) else "") if r]
    return list(dict.fromkeys(out))


def cmd_settings(args) -> dict:
    """Optional settings (Advanced in the app): the relay, and relay only (hide my address). A change restarts
    turtle-net on next use. Peers already linked keep the relay they were given until bindings are renewed (N5)."""
    path = P.net_folder() / "settings.json"
    own = P.read_json(path, {})
    changed = False
    if "--relay" in args:
        url, rv = parse_relay(P.arg(args, "--relay", ""))
        own.update(relay=url, rendezvous=rv)
        changed = True
    if "--relay-only" in args:
        v = P.arg(args, "--relay-only", "")
        if v not in ("on", "off"):
            raise P.Refused("--relay-only on|off")
        own["relay_only"] = v == "on"
        changed = True
    if changed:
        P.write_json(path, own)
        stop()                          # next use starts it with the new settings
    s = settings()
    return {"relay": s.get("relay", ""), "rendezvous": s.get("rendezvous", ""), "default": s.get("default", True),
            "relay_spec": (s.get("relay", "") + ("#" + s["rendezvous"] if s.get("rendezvous") else "")),
            "relay_only": bool(s.get("relay_only")), "running": running(),
            **({"relay_ignored": s["relay_ignored"]} if s.get("relay_ignored") else {})}


def binary() -> Path:
    if os.environ.get("TURTLE_NET_BIN"):
        return Path(os.environ["TURTLE_NET_BIN"])
    here = Path(__file__).resolve()
    for c in (here.parent / "turtle-net" / EXE,                            # built next to the source
              here.parents[2] / "bin" / EXE):                              # the app bundle (N3)
        if c.is_file():
            return c
    raise P.Refused("turtle-net is not installed in this build")


def sock_path() -> Path:
    """The control channel's marker: the Unix socket itself, or on Windows (W7) the file naming turtle-net's private pipe."""
    return P.home().parent / "net" / ("ctl.pipe" if WIN else "ctl.sock")   # no mkdir: folder-only users get no net folder


def pipe_sddl() -> str:
    """Windows: who may open turtle-net's control pipe. Turtle's task turns are refused first (their token carries
    TURNS_SID; they also run at Low integrity, below the pipe's default label), then SYSTEM and this account only."""
    import winacl                  # noqa: E402  (lib/win, Windows only)
    import winjail                 # noqa: E402
    # S: Medium no-write-up AND no-read-up: no Low-integrity process (a turn or anything else) opens it at all
    return f"D:P(D;;GA;;;{winacl.TURNS_SID})(A;;GA;;;SY)(A;;GA;;;{winjail.user_sid()})S:(ML;;NWNR;;;ME)"


def _ask_pipe(req: dict, timeout) -> bytes:
    import winpipe                 # noqa: E402  (lib/win, Windows only)
    try:
        name = sock_path().read_text().strip()
        pid = int(pid_path().read_text().strip())
    except (OSError, ValueError):
        raise P.Refused("turtle-net is not answering")
    try:
        return winpipe.ask(name, (json.dumps(req) + "\n").encode(), timeout, pid)
    except OSError:
        raise P.Refused("turtle-net is not answering")


def ask(req: dict, timeout=SOCK_TIMEOUT) -> dict:
    if WIN:
        buf = _ask_pipe(req, timeout)
        try:
            return json.loads(buf)
        except ValueError:
            raise P.Refused("turtle-net gave a damaged answer")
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


def pid_path() -> Path:
    return P.home().parent / "net" / "turtle-net.pid"


def stop_stale():
    """F7: a turtle-net that no longer answers (hung, or left from an earlier run) is stopped before a new one starts.
    Only a process whose program name is turtle-net is signalled."""
    stop_pidfile(pid_path())


def stop_pidfile(pf: Path):
    """Stop the turtle-net named by this pid file (also the one of the pre-test.6 mesh folder, mesh._move_old)."""
    try:
        pid = int(pf.read_text().strip())
    except (OSError, ValueError):
        return
    try:
        if WIN:
            import winproc         # noqa: E402  (lib/win: the program file Windows records for the process)
            name = winproc.exe(pid) or ""
            name = name.replace("\\", "/")
        else:
            name = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "comm="], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return
    if pid > 1 and pid != os.getpid() and os.path.basename(name).lower() == EXE:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
    try:
        pf.unlink()
    except OSError:
        pass


def start() -> dict:
    st = settings()
    stop_stale()
    if not st.get("relay"):
        raise P.Refused("no relay is set yet: add one under Turtle mesh > Advanced")
    cmd = [str(binary()), "run", "--dir", str(P.net_folder()), "--relay", st["relay"]]
    if st.get("rendezvous"):
        cmd += ["--rendezvous", st["rendezvous"]]
    if st.get("relay_only"):
        cmd += ["--relay-only"]
    for r in allowed_relays(st):
        cmd += ["--peer-relay", r]
    for b in st.get("bind", []):
        cmd += ["--bind", b]
    if WIN:
        cmd += ["--pipe-sddl", pipe_sddl()]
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
    stop_stale()                           # a helper that did not answer (hung) is stopped by its pid (F7)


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


def _mesh():
    import mesh as M               # noqa: E402  (pings: links and checks live there; read here without its lock)
    return M


def unwrap(card, part):
    """A joiner sends one card holding both its ping card and its project card (it can't know which kind of code it
    typed); the inviter keeps the part it asked for."""
    if isinstance(card, dict) and card.get("kind") == "turtle-join-card" and card.get("v") == 1:
        return card.get(part)
    return card


def needed(h) -> bool:
    if P.net_needed(h):
        return True
    if h.consent.get("net_agreed") != P.NET_EXPLAIN_VERSION:
        return False
    tags, waiting = _mesh().net_links()
    return bool(tags) or waiting or _mesh().jimmy_door()


def config(h) -> dict:
    cfg = P.net_config(h)
    if h.consent.get("net_agreed") == P.NET_EXPLAIN_VERSION:
        for tag, v in _mesh().net_links()[0].items():
            cfg["tags"].setdefault(tag, v)     # F4: a ping link never takes a project's place (and vice versa)
    ok = {_norm(r): r for r in allowed_relays()}   # F1: a peer's relay is handed over only if we allow it anyway
    for t in cfg["tags"].values():
        for peer in t["peers"].values():
            peer["relay"] = ok.get(_norm(peer.get("relay")))
    # Jimmy's door (0.1.8): open only on Jimmy's own turtle, with the mesh on and the internet yes given
    cfg["door"] = h.consent.get("net_agreed") == P.NET_EXPLAIN_VERSION and _mesh().jimmy_door()
    cfg["door_full"] = bool(cfg["door"]) and _mesh().jimmy_door_full()
    return cfg


def _norm(url):
    """Relay URLs compare without a trailing '/' and case-insensitively (as turtle-net's parsed URLs do)."""
    return url.rstrip("/").lower() if isinstance(url, str) and url else None


def upkeep(h, pull=False, tags=None) -> dict:
    """Collect finished project pairings, hand turtle-net the current allow-list (projects + ping links), optionally
    pull now; stop it if nothing needs it. Returns what the pull reported (or {})."""
    if not needed(h):
        stop()
        return {}
    status()
    for pid, iid, code in P.waiting_pairings(h):
        r = ask({"op": "pair_result", "code": code})
        if r.get("state") == "done":
            P.take_join_card(h, pid, iid, unwrap(r.get("peer_card"), "project"))
        elif r.get("state") in ("failed", "unknown"):
            P.pair_failed(h, pid, iid, r.get("why", "the code was not used"))
    r = ask({"op": "config", **config(h)})
    if not r.get("ok"):
        raise P.Refused(f"turtle-net refused the list of peers ({r.get('error')})")
    if not needed(h):
        stop()
        return {}
    if pull:
        return ask({"op": "sync", **({"tags": tags} if tags else {})})
    return {}


def settle():
    """After a cut, block, remove, pause, off or leave: turtle-net gets the new allow-list at once (a dropped peer is
    closed) or stops. Cheap when nothing internet is in use."""
    if not P.home().is_dir():
        return
    with P.Home(P.home()) as h:
        if running() or needed(h):
            upkeep(h)


def ping_upkeep(st, pull=False) -> dict:
    """Pings (caller holds the mesh lock): collect finished ping pairings, then the shared upkeep (and pull)."""
    M = _mesh()
    if not P.home().is_dir():
        return {}
    alive = running()
    for lid, link in list(st.links.items()):
        if link.get("state") != "pairing":
            continue
        r = ask({"op": "pair_result", "code": link.get("pair_code", "")}) if alive else {"state": "unknown"}
        if r.get("state") == "done":
            M.pairing_done(st, lid, unwrap(r.get("peer_card"), "ping"))
        elif r.get("state") == "failed" or link.get("pair_until", 0) < time.time() - 60 \
                or (r.get("state") == "unknown" and link.get("pair_until", 0) < time.time() + 590):
            M.pairing_failed(st, lid, r.get("why", "the code was not used"))
    if alive and M.is_me_jimmy(st):        # Jimmy: take the knocks that arrived, and who reached us when
        for k in (ask({"op": "knocks"}).get("knocks") or [])[:512]:
            if isinstance(k, dict):
                M.jimmy_take(st, k.get("from"), k.get("card"))
        M.jimmy_seen(st, ask({"op": "seen"}).get("seen") or {})
    st.save()
    jimmy_upkeep(st)                       # the user's side: queue a knock on Jimmy's door, or a goodbye
    with P.Home(P.home()) as h:
        upkeep(h)                          # the allow-list, under the project lock
    if not pull or not running():
        return {}
    tags = list(M.net_links()[0])          # pull ping links only, after the project lock is released (C1)
    return ask({"op": "sync", "tags": tags}) if tags else {}


def jimmy_upkeep(st, force=False):
    """The user's side of Connect to Jimmy (caller holds the mesh lock; nothing here waits on the network: knocks and
    goodbyes are queued in mesh.AFTER and sent by run_after once the lock is released).

    Wanted (mesh on, the Jimmy yes given): open the link and knock on Jimmy's door; while no hello came back (or the knock
    failed) knock again after 5, 15, then every 60 minutes; once connected, once a day. Not wanted any more (Disconnect,
    mesh off or paused, Remove Jimmy, Leave): a signed goodbye, and the link is cut here whatever happens to it. Paused
    by you (block jimmy): a goodbye, the link stays paused here; Resume joins again."""
    M = _mesh()
    link = st.links.get("jimmy") or {}
    joined = bool(link.get("jimmy_joined"))
    wanted = M.jimmy_wanted(st)
    if joined and (not wanted or link.get("state") == "blocked"):
        if not link.get("bye_sent"):
            bye = M.jimmy_bye_card(st)
            if bye:
                M.AFTER["jobs"].append({"op": "bye", "net": link["net_peer"], "card": bye})
            link["bye_sent"] = True
            st.save()
        if not wanted:
            M.jimmy_close(st, "disconnected from Jimmy")
        return
    if not wanted:
        return
    if not joined:
        M.jimmy_link_open(st)
        force = True
    link = st.links["jimmy"]
    if link.get("state") not in ("waiting", "live"):
        return                            # paused because a different key answered: shown, never knocked again
    if link.pop("bye_sent", None):
        force = True                      # resumed after you paused it: join again
    t = int(time.time())
    tries = int(link.get("knock_tries") or 0)
    if link["state"] == "live":
        tries = 0
    every = M.JIMMY_KNOCK_EVERY if link["state"] == "live" and not link.get("knock_error") \
        else M.KNOCK_BACKOFF[min(max(tries - 1, 0), len(M.KNOCK_BACKOFF) - 1)]
    if not (force or t - int(link.get("knocked_at") or 0) >= every):
        st.save()
        return
    try:
        me_ = status()
        card = M.jimmy_knock_card(st, me_["endpoint"], settings().get("relay"))
    except (P.Refused, M.Refused) as e:
        link.update(knocked_at=t, knock_tries=tries + 1)
        M.jimmy_knock_result(st, {"op": "knock", "tag": link["tag"]}, str(e.args[0] if e.args else e))
        st.save()
        return
    link.update(knocked_at=t, knock_tries=tries + 1)
    st.save()
    M.AFTER["jobs"].append({"op": "knock", "net": link["net_peer"], "card": card, "tag": link["tag"]})


def run_after():
    """Send the queued knocks and goodbyes (the mesh lock is not held), record what happened, then settle turtle-net.
    A goodbye is sent only if turtle-net is already running: it is not started just to say goodbye."""
    M = _mesh()
    jobs, settle_ = M.AFTER["jobs"], M.AFTER["settle"]
    M.AFTER.update(jobs=[], settle=False)
    done = []
    for j in jobs:
        err = None
        try:
            if j["op"] == "bye" and not running():
                err = "turtle-net was not running"
            else:
                r = ask({"op": "knock", "endpoint": j["net"]["endpoint"], "relay": j["net"].get("relay") or None,
                         "card": j["card"]}, timeout=45)
                err = None if r.get("ok") else str(r.get("error") or "no answer")
        except (P.Refused, KeyError, TypeError) as e:
            err = str(e.args[0] if e.args else e)
        if not j.get("quiet"):
            done.append((j, err))
    if done and M.home().is_dir():
        with M.Store(M.home()) as st:
            for j, err in done:
                M.jimmy_knock_result(st, j, err)
            st.save()
    if settle_:
        settle()


def jimmy_export(st) -> dict:
    """This turtle's public card with a transport binding signed by its mesh key: what jimmy.json holds for Jimmy
    (run on Jimmy's own turtle; the binding is good for a year and names this turtle's turtle-net key)."""
    M = _mesh()
    need_ready(st)
    with P.Home(P.home()) as h:
        P.need_net_consent(h)
        me_ = status()
    ident = st.identity()
    return {"note": "Jimmy, the Originator turtle: public contact card (public key, fingerprint and internet binding "
                    "only), exported from the originator turtle with `organism mesh jimmy export`.",
            "name": "Jimmy", "subtitle": "Originator turtle", "public_key": ident["pub"],
            "fingerprint": M.fingerprint(ident["pub"]), "net": M.make_binding(st, me_["endpoint"], settings().get("relay"))}


def need_ready(st):
    M = _mesh()
    M.need_current(st, internet=True)
    if not M.consent_current(st):
        raise P.Refused("turn the mesh on first (one Agree covers it)")


def ping_invite(st) -> dict:
    """A code for one person: when they use it, both turtles are linked and their keys checked by the code."""
    M = _mesh()
    need_ready(st)
    with P.Home(P.home()) as h:
        P.need_net_consent(h)
        me_ = status()
        secret = os.urandom(32).hex()
        card = M.ping_card(st, me_["endpoint"], settings().get("relay"), secret_hex=secret)
        r = ask({"op": "pair_open", "card": card})
        if not r.get("ok"):
            raise P.Refused(r.get("error", "could not make a code"))
        out = M.start_pairing(st, r["code"], secret)
        upkeep(h)
    return out


def connect_join(st, code) -> dict:
    """One Join for every code: a turtle code links at once; a project code returns the invitation to read."""
    M = _mesh()
    need_ready(st)
    code = "".join((code or "").split()).lower()
    if not P.pair_code(code):
        raise P.Refused("that is not a code (it looks like 472-amber-falcon)")
    with P.Home(P.home()) as h:
        P.need_net_consent(h)
        me_ = status()
        relay = settings().get("relay")
        card = {"kind": "turtle-join-card", "v": 1, "ping": M.ping_card(st, me_["endpoint"], relay),
                "project": P.join_card(h, me_["endpoint"], relay)}
        r = ask({"op": "pair_join", "code": code, "card": card})
        if not r.get("ok"):
            raise P.Refused(r.get("error", "that code did not work; ask for a new one"))
        peer = r.get("peer_card")
        kind = peer.get("kind") if isinstance(peer, dict) else None
        if kind == "turtle-ping-card":
            out = M.joined_by_code(st, peer)
        elif kind == "turtle-project-invite":
            P.take_invite_card(h, code, peer)
            out = {"kind": "project", "code": code, "invitation": P.look_data(h, "", code)}
        else:
            raise P.Refused("the other turtle sent something that is not an invitation")
        upkeep(h)
    return out


def _invite_code(h, p, domain) -> dict:
    P.need_net_consent(h)                         # F6: an internet invite needs the internet yes, like join
    card = P.invite_card(h, p.pid, domain)
    status()
    r = ask({"op": "pair_open", "card": {k: card[k] for k in ("kind", "v", "tag", "inv")}})
    if not r.get("ok"):
        P.pair_failed(h, p.pid, card["iid"], r.get("error", "no code"))
        raise P.Refused(r.get("error", "could not open a code"))
    P.set_invite_code(h, p.pid, card["iid"], r["code"])
    return {"code": r["code"], "domain": card["inv"]["body"]["domain"], "project": p.m.get("name"),
            "expires_in_minutes": 10}


def invite_code(pid, domain) -> dict:
    """mesh invite-to: the project code for one part, made exactly as `project invite` makes it (folder projects
    are invited from the project, with a folder code)."""
    with P.Home(P.home()) as h:
        P.need_on(h)
        p = P.Project(h, P.find_pid(h, pid or ""))
        if p.s.get("carrier") != "internet":
            raise P.Refused("this project uses a shared folder; invite from the project with a folder code")
        out = _invite_code(h, p, domain)
        upkeep(h)
    return out


def summary(pulled: dict) -> dict:
    got = sum(x["result"].get("got", 0) for x in pulled.get("pulled", []))
    errs = [x["result"]["error"] for x in pulled.get("pulled", []) if x["result"].get("error")]
    refused = sum(len(x["result"].get("refused", [])) for x in pulled.get("pulled", []))
    partial = sum(1 for x in pulled.get("pulled", []) if x["result"].get("partial"))
    return {"files_received": got, "peers_unreachable": len(errs), "refused_by_transport": refused,
            "peers_partial": partial}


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
            out = _invite_code(h, p, P.arg(args, "--domain", ""))
            return {"code": out["code"], "domain": out["domain"], "expires_in_minutes": 10,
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
            try:
                pulled, err = upkeep(h, pull=True), None
            except P.Refused as e:                    # F2: files already here are still read when a pull fails
                pulled, err = {}, str(e.args[0] if e.args else e)
            out = P.cmd_sync(h, P.find_pid(h, pos[0]) if pos else None)
            if pulled:
                out["internet"] = summary(pulled)
            if err:
                out["internet"] = {"error": err}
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
