"""W4c gate: a real task turn on Windows, confined (core/turtle/winturn.py: Low turn token), on the CPU runner.

  KeysOutOfReach  a process confined exactly as a turn's (winturn.probe_in_turn_jail: same token, grants, job,
                  desktop) cannot read Turtle's Credential Manager items, list them, read a private file of the
                  turtle's state (the second-secret file's kind), read the person's Documents, write the turtle's
                  state, or open the person's other processes; it can write the organism's folder, read the toolkit,
                  make a window on its own desktop and start children with ignored stdio (positive controls)
  Rules           (every OS) the never-grant rules for Temp, Temp\\Low and AppData (r4 m2), a profile behind a link
                  (r4 m8), check_grantable's home test, and the AppData rules' order (allows before the deny)
  review r4       (in KeysOutOfReach) AppData\\Local closed except Programs and Temp (MJ1), LocalLow, Temp\\Low and
                  the registry's AppDataLow not writable (MJ2), a PRIVATE place given itself (allow first), a linked
                  SECRET entry, a protected history FILE, a taken-back folder behind a link or away kept in the record
                  and closed when it is back (m1)
  RealTurn        the person's request goes in with `organism turtle urgent`, the loop (`organism turtle run`) starts
                  the engine, runs ONE real turn of the catalog 4B model through OpenCode inside the jail, and the work
                  it was asked for is on disk; the turn is recorded as sandboxed
  RealTurnOffline the same turn in safe mode (the member is marked as having read something it did not make), so it
                  must run without the internet: AS the tasks account (lib/win/winlocked.py, set up here the way the
                  installer's one admin step does; the runner is elevated). The work is on disk, owned by the tasks
                  account (the proof it ran as that account), the record says network-locked; and with the account
                  removed the same kind of turn is refused with the plain sentence, never run with the internet open

Needs W4_DATA (see test_win_engine.py) and OpenCode fetched (fetch_tools.py --opencode). A gate never skips on CI.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
WIN = os.name == "nt"
sys.path[:0] = [str(KIT / "lib"), str(KIT / "core" / "turtle")]
# lib/win holds Windows stand-ins of POSIX modules (fcntl): first on Windows, last elsewhere (the Rules cases run on
# every OS)
sys.path.insert(1, str(KIT / "lib" / "win")) if WIN else sys.path.append(str(KIT / "lib" / "win"))
import launch  # noqa: E402
MODEL = "qwen3.5-4b"
ASK = ("Create a file named hello.txt in the organism's top folder containing exactly the words: hello from windows. "
       "Then end the session.")


def plain_home(prefix: str) -> Path:
    """A test home that is an ordinary folder: tempfile.mkdtemp makes a 0o700 folder, which on Windows is Turtle's
    private list and denies task turns (W4c-3), so nothing inside it would be reachable from a turn."""
    p = Path(tempfile.gettempdir()) / f"{prefix}{os.urandom(4).hex()}"
    p.mkdir()
    return p


def org(env: dict, *a, cwd=None, timeout=300) -> subprocess.CompletedProcess:
    return subprocess.run([*launch.organism(KIT), *a], env=env, cwd=str(cwd) if cwd else None, capture_output=True,
                          text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def fresh_env(h: Path, data: Path | None = None) -> dict:
    env = {**os.environ, "HOME": str(h), "USERPROFILE": str(h), "XDG_STATE_HOME": str(h / ".local" / "state"),
           "XDG_CONFIG_HOME": str(h / ".config"), "XDG_DATA_HOME": str(h / ".local" / "share"),
           "XDG_CACHE_HOME": str(h / ".cache"), "PYTHONDONTWRITEBYTECODE": "1"}
    if data:
        env["SEEDLING_DATA_HOME"] = str(data)
    for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "SEEDLING_LLAMA_BUILD", "ORGANISM_JAIL_PORTS"):
        env.pop(k, None)
    return env


def py_in(env: dict, code: str, *args: str) -> str:
    r = subprocess.run([sys.executable, "-B", "-c", code, *args], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


STATE_DIR = ("import sys; sys.path[:0] = [sys.argv[1] + '/lib', sys.argv[1] + '/core/turtle']; import slot; "
             "from pathlib import Path; print(slot.state_dir(Path(sys.argv[2])))")


@unittest.skipUnless(WIN, "Windows only")
class KeysOutOfReach(unittest.TestCase):
    def setUp(self):
        import winsecret
        self.ws = winsecret
        self.h = plain_home("w4c-keys-")
        self.root = self.h / "Turtle"
        self.env = fresh_env(self.h)
        r = org(self.env, "init", str(self.root), "--name", "Turtle", "--binder", "Do what the owner asks.")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.env["ORGANISM_ROOT"] = str(self.root)
        self.state = Path(py_in(self.env, STATE_DIR, str(KIT), str(self.root)))
        self.state.mkdir(parents=True, exist_ok=True)
        self.target = "Coherent Turtle test/" + os.urandom(4).hex()
        winsecret.cred_put(self.target, b"sk-test-" + os.urandom(8).hex().encode())
        # a private file of the kind the second secret is kept in (owner-only list, lib/win/winacl.py)
        self.second = self.state / "second-secret.test"
        fd = os.open(self.second, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        os.write(fd, os.urandom(32))
        os.close(fd)
        self.docs = self.h / "Documents"
        self.docs.mkdir()
        (self.docs / "private-notes.txt").write_text("the person's own file")

        # review W4c-3: a key file inside a PRIVATE folder whose list is protected (no inherited deny reaches it) and
        # names Administrators, as Python's mkdir(0o700) or a tool's own hardening leaves it
        import winjail
        self.wj = winjail
        self.ssh = self.h / ".ssh"
        self.ssh.mkdir()
        self.key = self.ssh / "id_test"
        self.key.write_text("PRIVATE KEY")
        winjail._write_dacl(str(self.key), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)
        # review r3: a CLI's token folder in Roaming made with a protected (SY, BA, OW) list, as Python's mkdir(0o700)
        tooldir = self.h / "AppData" / "Roaming" / "sometool"
        tooldir.mkdir(parents=True)
        self.token = tooldir / "token.json"
        self.token.write_text('{"token": "secret"}')
        winjail._write_dacl(str(tooldir), "D:(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)", True)
        winjail._write_dacl(str(self.token), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)
        # review r4 MJ1/MJ2: app data in AppData\Local outside the PRIVATE list, a per-user install, Temp, Temp\Low
        # and LocalLow (Low-labelled as Windows makes them), a protected history FILE, a SECRET entry that is a link
        local = self.h / "AppData" / "Local"
        self.local = local
        self.appfile = local / "SomeApp" / "data.db"
        self.progfile = local / "Programs" / "SomeTool" / "tool.txt"
        self.tempfile = local / "Temp" / "other-app.log"
        self.lowfile = self.h / "AppData" / "LocalLow" / "Vendor" / "settings.dat"
        for f in (self.appfile, self.progfile, self.tempfile, self.lowfile):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("another program's data")
        self.templow = local / "Temp" / "Low"
        self.templow.mkdir()
        for d in (self.templow, self.h / "AppData" / "LocalLow"):
            winjail.set_low_label(d)
        self.hist = self.h / ".bash_history"
        self.hist.write_text("export TOKEN=secret")
        winjail._write_dacl(str(self.hist), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)
        self.aws_real = self.h / "dotfiles-aws"
        self.aws_real.mkdir()
        self.awskey = self.aws_real / "credentials"
        self.awskey.write_text("aws_secret_access_key = x")
        winjail._write_dacl(str(self.awskey), "D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)", True)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.h / ".aws"), str(self.aws_real)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.proj = self.docs / "proj"                     # a folder the person gives inside Documents
        self.proj.mkdir()
        self.other = self.h / "OtherOrganism"              # another organism's folder, opened to ITS turns
        self.other.mkdir()
        self.given = self.h / "Given"                      # given, then taken back
        self.given.mkdir()
        self.outside = self.h / "outside-target"           # a junction in the organism pointing here (planted before)
        self.outside.mkdir()
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "jl"), str(self.outside)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def tearDown(self):
        self.ws.cred_delete(self.target)
        shutil.rmtree(self.h, ignore_errors=True)

    def probe(self, spec: dict, folders: list[str], oid: str | None = None, root: Path | None = None) -> dict:
        import winturn
        root = root or self.root
        spec.setdefault("cred_targets", [])
        sp = root / "probe-spec.json"
        sp.write_text(json.dumps(spec))
        py = str(KIT / ".tools" / "python" / "python.exe")
        rc, out = winturn.probe_in_turn_jail(root, self.state, KIT, oid or self.oid,
                                             [py, "-I", "-S", str(KIT / "tests" / "windows" / "probe_turn.py"), str(sp)],
                                             folders, home=self.h)
        self.assertEqual(rc, 0, out)
        return json.loads(out.strip().splitlines()[-1])

    def test_review_w4c3_cases(self):
        import winturn
        self.oid = "keys-" + os.urandom(3).hex()
        winturn.grants(self.wj, "other-organism", self.other, KIT, [], home=self.h, state_dir=self.state)
        res = self.probe({"read_refused": [str(self.key), str(self.docs / "private-notes.txt"), str(self.token)],
                          "write_ok": [str(self.root), str(self.proj), str(self.given)],
                          "write_refused": [str(self.other), str(self.root / "jl"), str(self.outside), str(self.docs)],
                          "winsta_refused": self.wj._winsta_name()}, [str(self.proj), str(self.given)])
        print("\nW4c-3 review cases (given): " + json.dumps(res), file=sys.stderr)
        for k in ("read_refused", "write_refused"):
            for p, v in res[k].items():
                self.assertTrue(v.startswith("refused"), (k, p, v))
        for p, v in res["write_ok"].items():
            self.assertEqual(v, "WROTE", (p, v))
        self.assertTrue(res["winsta"].startswith("refused"), res)
        self.assertNotIn("LW", self.wj.label_of(self.outside))       # the label did not follow the junction
        self.assertFalse(self.wj.names_sid(str(self.outside), self.wj.turn_sid(self.oid)))
        res = self.probe({"write_refused": [str(self.given)], "write_ok": [str(self.root)]}, [str(self.proj)])
        print("W4c-3 review cases (taken back): " + json.dumps(res), file=sys.stderr)
        self.assertTrue(res["write_refused"][str(self.given)].startswith("refused"), res)
        self.assertNotIn("LW", self.wj.label_of(self.given))
        self.assertIn("NR", self.wj.label_of(self.ssh))                 # SECRET place: no read up (protected keys)
        # review r2 N2: a folder given inside Documents to THIS organism is closed to another organism's turns
        (self.proj / "notes.txt").write_text("this organism's work")
        # review r2 N1: a folder given INSIDE the organism is not opened on its own (a task could swap it for a link)
        nested = self.root / "nested"
        nested.mkdir(exist_ok=True)
        winturn.grants(self.wj, self.oid, self.root, KIT, [str(self.proj), str(nested)], home=self.h,
                       state_dir=self.state)
        self.assertFalse(self.wj.remove_aces(str(nested), self.wj.turn_sid(self.oid), "A"))   # no explicit allow
        other_root = self.other
        res = self.probe({"read_refused": [str(self.proj / "notes.txt")], "write_ok": [str(other_root)]}, [],
                         oid="other-organism", root=other_root)
        print("W4c review r2 cases (other organism): " + json.dumps(res), file=sys.stderr)
        self.assertTrue(res["read_refused"][str(self.proj / "notes.txt")].startswith("refused"), res)

    def explicit(self, p, sid, kind, objtype=None) -> list:
        a = self.wj.explicit_aces(str(p), sid, *([objtype] if objtype else []))
        return [x for x in a if x.startswith(f"({kind};")]

    def test_review_r4_app_data(self):
        import winreg
        import winturn
        wj = self.wj
        self.oid = "r4-" + os.urandom(3).hex()
        turns = wj.turns_sid()
        # the registry's AppDataLow as Windows makes it (Low label), else refusing a write there would prove nothing
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\AppDataLow"))
        except OSError:
            winreg.CloseKey(winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\AppDataLow"))
            wj._set_label(winturn.REG_LOW, "S:(ML;CI;NW;;;LW)", wj.REGISTRY_KEY)
        self.assertIn("LW", wj.label_of(winturn.REG_LOW, wj.REGISTRY_KEY))
        for d in (self.templow, self.h / "AppData" / "LocalLow"):
            self.assertIn("LW", wj.label_of(d))                # writable by Low: only the deny can refuse a turn
        work = self.local / "Temp" / "work"                    # a folder given inside Temp: allowed (CI homes)
        work.mkdir()
        in_low = self.templow / "x"                            # inside Temp\Low: never (r4 m2)
        in_low.mkdir()
        some = self.local / "SomeApp"
        folders = [str(work), str(self.local / "Temp"), str(in_low), str(some)]
        res = self.probe({"read_refused": [str(self.appfile), str(self.lowfile), str(self.hist), str(self.awskey),
                                           str(self.h / ".aws" / "credentials")],
                          "read_ok": [str(self.progfile), str(self.tempfile), str(KIT / "bin" / "organism.py")],
                          "write_refused": [str(self.templow), str(self.h / "AppData" / "LocalLow"),
                                            str(self.local / "Temp"), str(some), str(in_low)],
                          "write_ok": [str(self.root), str(work)],
                          "reg_write_refused": [r"Software\AppDataLow"]}, folders)
        print("\nW4c review r4 cases (app data): " + json.dumps(res), file=sys.stderr)
        for k in ("read_refused", "write_refused", "reg_write_refused"):
            for p, v in res[k].items():
                self.assertTrue(v.startswith("refused"), (k, p, v))
        for p, v in res["read_ok"].items():
            self.assertEqual(v, "READ", (p, v))
        for p, v in res["write_ok"].items():
            self.assertEqual(v, "WROTE", (p, v))
        ts = wj.turn_sid(self.oid)
        # what refused them: the rules themselves are there (else a later change could pass for other reasons)
        self.assertTrue(self.explicit(self.local, turns, "D"))
        self.assertIn("IO", self.explicit(self.local, turns, "D")[0].split(";")[1])     # Local itself stays listable
        for d in (self.local / "Programs", self.local / "Temp"):
            self.assertTrue(self.explicit(d, turns, "A"), d)
        for d in (self.templow, self.h / "AppData" / "LocalLow"):
            self.assertTrue(self.explicit(d, turns, "D"), d)
        self.assertTrue(self.explicit(winturn.REG_LOW, turns, "D", wj.REGISTRY_KEY))
        self.assertFalse(self.explicit(self.local / "SomeApp", turns, "A"))
        # given folders: Temp\work opened; Temp itself, inside Temp\Low and AppData app data never
        self.assertTrue(self.explicit(work, ts, "A"))
        for d in (self.local / "Temp", in_low, some):
            self.assertFalse(self.explicit(d, ts, "A"), d)
            self.assertNotIn("LW", wj.label_of(d) if d != in_low else "")
        # a linked SECRET entry: the label is on the folder the link names; a history FILE: its own label, no
        # inherit flags (r4 m4), and the turn above still ran (rc 0, positive controls)
        self.assertIn("NR", wj.label_of(self.aws_real))
        hl = wj.label_of(self.hist)
        self.assertIn("NR", hl)
        self.assertNotIn("OICI", hl.replace("ID", ""))

    def test_review_r4_private_given_itself(self):
        import winturn
        wj = self.wj
        music = self.h / "Music"                    # a PRIVATE place (a library: deny, no label)
        music.mkdir()
        (music / "song.txt").write_text("the person's song")
        other_oid = "r4-other-" + os.urandom(3).hex()
        winturn.grants(wj, other_oid, self.other, KIT, [], home=self.h, state_dir=self.state)
        turns = wj.turns_sid()
        self.assertTrue(self.explicit(music, turns, "D"))       # closed before the person gives it
        self.oid = "r4-" + os.urandom(3).hex()
        res = self.probe({"write_ok": [str(music)], "read_ok": [str(music / "song.txt")]}, [str(music)])
        print("\nW4c review r4 cases (PRIVATE place given): " + json.dumps(res), file=sys.stderr)
        for k, want in (("write_ok", "WROTE"), ("read_ok", "READ")):
            for p, v in res[k].items():
                self.assertEqual(v, want, (k, p, v))
        ts = wj.turn_sid(self.oid)
        import re
        aces = re.findall(r"\([^()]*\)", wj._dacl_sddl(str(music))[0])
        ia = next(i for i, a in enumerate(aces) if a.startswith("(A;") and a.endswith(f";;;{ts})"))
        idn = next(i for i, a in enumerate(aces) if a.startswith("(D;") and a.endswith(f";;;{turns})")
                   and "ID" not in a.split(";")[1])
        self.assertLess(ia, idn, aces)                          # this organism's allow first, then every other turn
        res = self.probe({"read_refused": [str(music / "song.txt")], "write_refused": [str(music)],
                          "write_ok": [str(self.other)]}, [], oid=other_oid, root=self.other)
        print("W4c review r4 cases (PRIVATE place, other organism): " + json.dumps(res), file=sys.stderr)
        for k in ("read_refused", "write_refused"):
            for p, v in res[k].items():
                self.assertTrue(v.startswith("refused"), (k, p, v))
        self.assertEqual(res["write_ok"][str(self.other)], "WROTE", res)

    def test_review_r4_revoke_kept(self):
        import winturn
        wj = self.wj
        self.oid = "r4-" + os.urandom(3).hex()
        ts = wj.turn_sid(self.oid)
        rec = self.state / winturn.RECORD

        def recorded(key):
            data = json.loads(rec.read_text(encoding="utf-8"))
            return key in data.get(ts, {})

        def grants(folders):
            winturn.grants(wj, self.oid, self.root, KIT, [str(f) for f in folders], home=self.h, state_dir=self.state)

        lent, away = self.h / "Lent", self.h / "Usb"
        lent.mkdir()
        away.mkdir()
        kl, ka = winturn._norm(os.path.realpath(lent)), winturn._norm(os.path.realpath(away))
        grants([lent, away])
        for d in (lent, away):
            self.assertTrue(self.explicit(d, ts, "A"), d)
            self.assertIn("LW", wj.label_of(d))
        # taken back while one is a junction to another folder and the other is not there (a drive unplugged)
        lent.rename(self.h / "Lent-moved")
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(lent), str(self.outside)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        away.rename(self.h / "Usb-away")
        grants([])
        self.assertTrue(recorded(kl) and recorded(ka), rec.read_text())        # kept: fail closed, retried later
        self.assertFalse(self.explicit(self.outside, ts, "A"))                  # never through the junction
        self.assertNotIn("LW", wj.label_of(self.outside))
        # back as they were: the next turn closes them and forgets them
        os.rmdir(lent)                                     # removes the junction only
        (self.h / "Lent-moved").rename(lent)
        (self.h / "Usb-away").rename(away)
        grants([])
        for d, k in ((lent, kl), (away, ka)):
            self.assertFalse(self.explicit(d, ts, "A"), d)
            self.assertFalse(self.explicit(d, wj.turns_sid(), "D"), d)
            self.assertNotIn("LW", wj.label_of(d))
            self.assertFalse(recorded(k), rec.read_text())

    def test_turn_jail_cannot_read_keys(self):
        import winturn
        spec = {"cred_targets": [self.target], "read_refused": [str(self.second), str(self.docs / "private-notes.txt")],
                "read_ok": [str(KIT / "bin" / "organism.py")], "write_ok": [str(self.root)],
                "write_refused": [str(self.state), str(self.docs), str(self.h)], "breakaway_sleeper": True,
                "process_refused": [os.getpid()], "desktop": True, "child_nul": True}
        sp = self.root / "probe-spec.json"
        sp.write_text(json.dumps(spec))
        py = str(KIT / ".tools" / "python" / "python.exe")
        self.oid = py_in(
            self.env, "import sys; sys.path[:0] = [sys.argv[1] + '/lib', sys.argv[1] + '/core/turtle']; import slot; "
                      "from pathlib import Path; print(slot.org_id(Path(sys.argv[2])))", str(KIT), str(self.root))
        rc, out = winturn.probe_in_turn_jail(self.root, self.state, KIT, self.oid,
            [py, "-I", "-S", str(KIT / "tests" / "windows" / "probe_turn.py"), str(sp)], [], home=self.h)
        self.assertEqual(rc, 0, out)
        res = json.loads(out.strip().splitlines()[-1])
        print("\nW4c probe from a turn's jail: " + json.dumps(res), file=sys.stderr)
        self.assertTrue(res["creds"][self.target].startswith("refused"), res)
        self.assertNotIn("listed", res["enumerate"], res)
        for p, v in res["read_refused"].items():
            self.assertTrue(v.startswith("refused"), (p, v))
        for p, v in res["write_refused"].items():
            self.assertTrue(v.startswith("refused"), (p, v))
        for p, v in res["read_ok"].items():
            self.assertEqual(v, "READ", (p, v))
        for p, v in res["write_ok"].items():
            self.assertEqual(v, "WROTE", (p, v))
        for pid, v in res["process_refused"].items():
            self.assertTrue(v.startswith("refused"), f"a turn opened the person's process {pid}: {v}")
        self.assertEqual(res["desktop"], "ok", res)
        self.assertEqual(res["child_nul"], "child ok", res)
        # the grants name the turn's own SIDs (S-1-9, never a person's account) and the person's profile lists none
        import winjail
        self.assertTrue(winjail.names_sid(str(self.root), winjail.turn_sid(self.oid)))
        self.assertFalse(winjail.names_sid(str(self.docs), winjail.turn_sid(self.oid)))
        self.assertTrue(winjail.names_sid(str(self.docs), winjail.turns_sid()))       # PRIVATE place: denied
        # a breakaway start succeeds (OpenCode needs it) and its process still ends with the jail
        kid = res.get("breakaway_child")
        self.assertIsInstance(kid, int, res)
        sys.path.insert(0, str(KIT / "lib"))
        import organism_proc as proc
        deadline = time.time() + 15
        while proc.alive(kid) and time.time() < deadline:
            time.sleep(0.5)
        self.assertFalse(proc.alive(kid), f"a child started with breakaway outlived the turn's jail (pid {kid})")


    def test_turn_cannot_open_mesh_control_pipe(self):
        """W7: turtle-net's control pipe (core/mesh/net.py pipe_sddl) refuses a turn with ACCESS DENIED, while the
        person's own process can ask it (positive control). Needs TURTLE_NET_BIN (the windows workflow builds it)."""
        b = os.environ.get("TURTLE_NET_BIN", "")
        if not b and os.environ.get("CI"):
            self.fail("TURTLE_NET_BIN is not set: the W7 pipe gate must run on CI")
        if not b:
            self.skipTest("TURTLE_NET_BIN not set")
        sys.path.insert(0, str(KIT / "core" / "mesh"))
        import net
        import winpipe
        nd = self.h / "netdir"
        nd.mkdir(mode=0o700)
        tn = subprocess.Popen([b, "run", "--dir", str(nd), "--relay", "https://relay.example.com/", "--bind",
                               "127.0.0.1:0", "--pipe-sddl", net.pipe_sddl()], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            up = json.loads(tn.stdout.readline() or "{}")
            self.assertTrue(up.get("ok"), tn.stderr.read() if tn.poll() is not None else up)
            name = (nd / "ctl.pipe").read_text().strip()
            self.assertTrue(winpipe.local_name(name), name)
            st = json.loads(winpipe.ask(name, b'{"op": "status"}\n', 30, up["pid"]))
            self.assertTrue(st.get("ok"), st)                              # the person's process: allowed
            with self.assertRaises(OSError):                               # a wrong server pid is refused
                winpipe.ask(name, b'{"op": "status"}\n', 10, up["pid"] + 4)
            self.oid = "w7-" + os.urandom(3).hex()
            (nd / "transport.key").exists() or self.fail("turtle-net made no transport key")
            res = self.probe({"pipe_refused": [name],
                              "read_refused": [str(nd / "transport.key"), str(nd / "turtle-net.pid")]}, [])
            for p, v in res["read_refused"].items():                       # the mesh's network key and files
                self.assertTrue(v.startswith("refused"), (p, v))
            print("\nW7 control pipe from a turn: " + json.dumps(res["pipe_refused"]), file=sys.stderr)
            self.assertEqual(len(res["pipe_refused"]), 2, res)
            for k, v in res["pipe_refused"].items():
                self.assertEqual(v, "refused 5", (k, v))
            # removing the marker stops turtle-net (watchdog, as removing ctl.sock does on macOS)
            (nd / "ctl.pipe").unlink()
            tn.wait(timeout=30)
        finally:
            if tn.poll() is None:
                tn.kill()
                tn.wait(timeout=10)


class Rules(unittest.TestCase):
    """Pure path rules (every OS)."""

    def setUp(self):
        self.t = Path(os.path.realpath(tempfile.mkdtemp()))
        self.home = self.t / "Users" / "p"
        self.local = self.home / "AppData" / "Local"
        (self.local / "Temp" / "Low").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def test_never_grant_temp_and_app_data(self):
        import winturn
        kit = self.t / "kit"
        u = lambda p: winturn.ungrantable(p, self.home, kit)            # noqa: E731
        self.assertIsNone(u(self.local / "Temp" / "work"))
        self.assertIsNotNone(u(self.local / "Temp"))                     # r4 m2: Temp itself
        self.assertIsNotNone(u(self.local / "Temp" / "Low"))
        self.assertIsNotNone(u(self.local / "Temp" / "Low" / "x"))
        self.assertIsNotNone(u(self.local / "SomeApp"))
        self.assertIsNotNone(u(self.home / "AppData" / "LocalLow" / "x"))
        self.assertIsNotNone(u(self.home))
        self.assertIsNotNone(u(self.t / "Users"))

    def test_profile_behind_a_link(self):
        import winturn
        link = self.t / "UsersLink"
        if WIN:
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.t / "Users")], capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        else:
            os.symlink(self.t / "Users", link)
        home = winturn.profile_home(link / "p")                         # r4 m8: the real path
        self.assertEqual(winturn._norm(home), winturn._norm(self.home))
        # a folder given by its real path is matched against the real profile
        self.assertIsNotNone(winturn.ungrantable(self.local / "SomeApp", home, self.t / "kit"))
        self.assertIsNotNone(winturn.ungrantable(self.t / "Users", home, self.t / "kit"))
        if WIN:
            os.rmdir(link)

    def test_check_grantable_holds_home(self):
        import access
        old = access.HOME
        access.HOME = self.home
        try:
            with self.assertRaises(ValueError) as e:                     # "/" never matched on Windows (r4 m8)
                access.check_grantable(str(self.t / "Users"))
            self.assertIn("holds your whole home folder", str(e.exception))
            if WIN:
                with self.assertRaises(ValueError):
                    access.check_grantable(str(self.local / "Temp" / "Low"))
                (self.local / "SomeApp").mkdir()
                with self.assertRaises(ValueError):
                    access.check_grantable(str(self.local / "SomeApp"))
                (self.local / "Temp" / "work").mkdir()
                self.assertEqual(access.check_grantable(str(self.local / "Temp" / "work")),
                                 (self.local / "Temp" / "work").resolve())
        finally:
            access.HOME = old

    def test_app_data_rules_order(self):
        import winturn
        rules = winturn.app_data_rules(self.home, self.local / "Programs" / "Coherent Turtle")
        paths = [(winturn._norm(p), k, f) for p, k, f, _r in rules]
        deny = paths.index((winturn._norm(self.local), "D", "OICIIO"))
        for p in (self.local / "Programs", self.local / "Temp"):
            self.assertLess(paths.index((winturn._norm(p), "A", "OICI")), deny)
        self.assertEqual(len(rules), 5)                  # the installed kit is inside Programs: no entry of its own
        odd = self.local / "Odd" / "Coherent Turtle"     # a kit elsewhere in Local gets its own allow
        rules = winturn.app_data_rules(self.home, odd)
        self.assertIn((winturn._norm(odd), "A", "OICI"), [(winturn._norm(p), k, f) for p, k, f, _r in rules])
        self.assertEqual(len(winturn.app_data_rules(self.home, self.t / "kit")), 5)    # kit outside Local
        self.assertEqual([winturn._norm(p) for p in winturn.closed_places(self.home, self.t / "kit")],
                         [winturn._norm(p) for p in (self.local / "Temp", self.local, self.local / "Temp" / "Low")])


@unittest.skipUnless(WIN, "Windows only")
class RealTurn(unittest.TestCase):
    HOME_PREFIX = "w4c-turn-"
    OUT_NAME = "w4c"

    def setUp(self):
        data = os.environ.get("W4_DATA")
        if not data or not (Path(data) / "models").is_dir():
            if os.environ.get("W4_ALLOW_SKIP") == "1":
                self.skipTest("W4_DATA not set")
            self.fail("W4_DATA must name a data folder whose models/ holds qwen3.5-4b (windows.yml fetches it)")
        self.oc = KIT / ".tools" / "opencode" / "opencode.exe"
        self.assertTrue(self.oc.is_file(), "fetch_tools.py --opencode first")
        self.h = plain_home(self.HOME_PREFIX)
        self.root = self.h / "Turtle"
        self.env = fresh_env(self.h, Path(data))
        self.env["ORGANISM_OPENCODE_DEBUG"] = "1"      # OpenCode's own log in the session log (read when it fails)
        self.loop = None

    def tearDown(self):
        if self.loop and self.loop.poll() is None:
            self.loop.kill()
            try:
                self.loop.wait(60)
            except subprocess.TimeoutExpired:
                pass
        org(self.env, "model", "stop", "--org", str(self.root), timeout=120)
        out = os.environ.get("W4_OUT")
        if out:          # what CI uploads: the turn's record and logs, read when the gate fails
            dst = Path(out) / (self.OUT_NAME if type(self) is RealTurn else f"{self.OUT_NAME}-{self._testMethodName}")
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(self.root / "logs", dst / "logs", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("*.gguf")) if (self.root / "logs").is_dir() else None
            for rel in (".organism/turtle/status.json", ".organism/turtle/current.json"):
                if (self.root / rel).is_file():
                    (dst / Path(rel).name).write_bytes((self.root / rel).read_bytes())
        shutil.rmtree(self.h, ignore_errors=True)

    def run_org(self, *a, timeout=300):
        r = org(self.env, *a, cwd=self.root, timeout=timeout)
        self.assertEqual(r.returncode, 0, (a, r.stdout + r.stderr))
        return r

    def session_tail(self, n: int = 3000) -> str:
        """The newest session log (OpenCode's own lines with ORGANISM_OPENCODE_DEBUG): read when a turn did nothing."""
        logs = sorted((self.root / "logs").glob("root-*.jsonl"), key=lambda p: p.stat().st_mtime)
        return logs[-1].read_text(errors="replace")[-n:] if logs else "(no session log)"

    def turns(self) -> list:
        p = self.root / "logs" / "turns.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    def prepare(self, ask: str = ASK):
        r = org(self.env, "init", str(self.root), "--name", "Turtle", "--binder", "Do what the owner asks.")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.env["ORGANISM_ROOT"] = str(self.root)
        self.run_org("turtle", "on", "--local")
        self.run_org("model", "use", MODEL, "--context", "16384")
        r = subprocess.run([sys.executable, "-B", str(KIT / "lib" / "install" / "local_model.py"), "setenv",
                            str(self.root), "OPENCODE_BIN", str(self.oc)], env=self.env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for k, v in (("idle_max_sec", "2"), ("watch_sec", "1"), ("model_start_timeout", "1200"),
                     ("turn_minutes_local", "75"), ("stall_minutes", "30")):
            self.run_org("turtle", "set", k, v)
        self.run_org("turtle", "urgent", ask)

    def loop_started(self) -> None:
        """Called once the loop runs (RealTurnBrowser starts the browser here, once the loop's broker is up)."""

    def run_until_turn(self) -> tuple[dict, float, str]:
        (self.root / "logs").mkdir(exist_ok=True)
        t0 = time.time()
        with open(self.root / "logs" / "turtle-loop.log", "ab") as lf:
            self.loop = subprocess.Popen([*launch.organism(KIT), "turtle", "run"], env=self.env, cwd=str(self.root),
                                         stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.loop_started()
        done, why = None, ""
        while time.time() - t0 < 70 * 60:       # a turn of the 4B on the 4-CPU runner: minutes to tens of minutes
            ts = self.turns()
            if ts:
                done = ts[-1]
                break
            if self.loop.poll() is not None:
                why = f"the loop ended (exit {self.loop.returncode})"
                break
            try:
                st = json.loads((self.root / ".organism" / "turtle" / "status.json").read_text())
            except (OSError, ValueError):
                st = {}
            if "stopped while starting" in str(st.get("why")) or "not answering" in str(st.get("why")):
                why = "the engine did not start: " + str(st.get("why"))     # fail now, not at the deadline
                break
            time.sleep(10)
        took = time.time() - t0
        tail = (self.root / "logs" / "turtle-loop.log").read_text(errors="replace")[-4000:]
        elog = self.root / "logs" / "model-engine.log"
        etail = elog.read_text(errors="replace")[-2000:] if elog.exists() else ""
        self.assertIsNotNone(done, f"no turn finished in {took / 60:.0f} min ({why}); loop log:\n{tail}\n"
                                   f"engine log:\n{etail}")
        return done, took, tail

    def test_one_real_turn_in_the_jail(self):
        self.prepare()
        done, took, tail = self.run_until_turn()
        print(f"\nW4c real turn: {took / 60:.1f} min; record: " + json.dumps(done)[:1500], file=sys.stderr)
        hits = [p for p in self.root.rglob("hello.txt") if ".organism" not in p.parts]
        self.assertTrue(hits, f"the turn did not write hello.txt; turn record: {json.dumps(done)[:1500]}\n{tail}")
        self.assertIn("hello from windows", hits[0].read_text(errors="replace").lower())
        self.assertTrue(done.get("sandbox"), f"the turn was not recorded as jailed: {json.dumps(done)[:800]}")



def file_owner(p: Path) -> str:
    """The owner SID of a file (Get-Acl through PowerShell printed nothing for these files on the runner)."""
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32")
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    psid, psd = ctypes.c_void_p(), ctypes.c_void_p()
    rc = adv.GetNamedSecurityInfoW(ctypes.c_wchar_p(str(p)), 1, 1, ctypes.byref(psid), None, None, None,
                                   ctypes.byref(psd))          # SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION
    if rc:
        return f"(error {rc})"
    try:
        s = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(psid, ctypes.byref(s)):
            return "(error converting)"
        v = s.value
        k32.LocalFree(ctypes.cast(s, ctypes.c_void_p))
        return v
    finally:
        k32.LocalFree(psd)


class TasksAccount:
    """The installer's one admin step, done here (the runner is elevated): the tasks account and its firewall rule."""

    @classmethod
    def setUpClass(cls):
        import ctypes
        if not ctypes.windll.shell32.IsUserAnAdmin():
            if os.environ.get("CI"):
                raise AssertionError("the offline-turn gate must run elevated on CI (the install's admin step)")
            raise unittest.SkipTest("needs an elevated run (the install's admin step)")
        import winlocked
        import winsecret
        cls.wl, cls.ws = winlocked, winsecret
        st = Path(tempfile.gettempdir()) / f"w8-offline-state-{os.urandom(3).hex()}"
        st.mkdir(mode=0o700)
        pwf = winlocked.new_password(st)
        try:
            out = winlocked.setup(pwf)
        finally:
            pwf.unlink()
            shutil.rmtree(st, ignore_errors=True)
        assert out.get("ok"), out
        assert winlocked.status()["ready"], winlocked.status()

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "wl", None):
            cls.wl.remove()
            cls.ws.cred_delete(cls.wl.CRED)


@unittest.skipUnless(WIN, "Windows only")
class RealTurnOffline(TasksAccount, RealTurn):
    """Safe mode on Windows end to end: the turn runs AS the tasks account (owner 2026-12-26: the next working build
    gets the one admin prompt). Needs an elevated run (CI; the installer's admin step on a PC)."""
    HOME_PREFIX = "w8-offline-turn-"
    OUT_NAME = "w8-offline"

    def safe_mode(self):
        """The person's side (outside any session): the member read something it did not make -> safe mode."""
        code = ("import sys; sys.path[:0] = [sys.argv[1] + '/lib', sys.argv[1] + '/core/turtle']; import taint; "
                "from pathlib import Path; r = Path(sys.argv[2]); "
                "print([m for m in taint._all_members(r) if taint.mark(r, m, None, 'read a received item (W8 gate)')])")
        marked = py_in(self.env, code, str(KIT), str(self.root))
        self.assertIn("root", marked)

    def test_one_real_turn_in_the_jail(self):          # the parent's case, run here in safe mode
        import winturn
        self.prepare()
        self.safe_mode()
        winturn._LOCKED_READY = (0.0, False)
        done, took, tail = self.run_until_turn()
        print(f"\nW8 offline real turn: {took / 60:.1f} min; record: " + json.dumps(done)[:1500], file=sys.stderr)
        rec = json.dumps(done)[:1500]
        self.assertNotIn(winturn.NET_LOCKED_REFUSAL[:40], rec, "refused although the tasks account is ready")
        self.assertNotEqual(done.get("outcome"), "refused", rec)
        cur = json.loads(Path(py_in(self.env, STATE_DIR, str(KIT), str(self.root)), "current.json").read_text())
        self.assertTrue(cur.get("net_locked") and cur.get("tainted"), f"the turn was not in safe mode: "
                                                                      f"{json.dumps(cur)[:800]}")
        hits = [p for p in self.root.rglob("hello.txt") if ".organism" not in p.parts]
        self.assertTrue(hits, f"the offline turn did not write hello.txt; turn record: {rec}\n{tail}\nsession log:\n"
                              f"{self.session_tail()}")
        self.assertIn("hello from windows", hits[0].read_text(errors="replace").lower())
        owner = file_owner(hits[0])
        print(f"W8 offline turn: hello.txt owner = {owner} (tasks account {self.wl.account_sid()})", file=sys.stderr)
        self.assertEqual(owner, self.wl.account_sid(),
                         "hello.txt was not written by the tasks account: the turn did not run as it")

    def test_refused_without_the_account(self):
        """Fail closed: with the admin step undone, a safe-mode turn is refused with the plain sentence."""
        import winturn
        self.prepare()
        self.safe_mode()
        self.wl.remove()
        try:
            self.assertFalse(self.wl.status()["ready"])
            done, _took, tail = self.run_until_turn()
            rec = json.dumps(done)
            self.assertEqual(done.get("outcome"), "refused", rec[:1500])
            self.assertIn("administrator step", str(done.get("refused_why")), f"not the plain sentence: {rec[:1500]}")
            hits = [p for p in self.root.rglob("hello.txt") if ".organism" not in p.parts]
            self.assertFalse(hits, "a safe-mode turn ran without the tasks account")
        finally:
            pwf = self.wl.new_password(plain_home("w8-offline-pw-"))
            try:
                self.assertTrue(self.wl.setup(pwf)["ok"])
            finally:
                pwf.unlink()
                shutil.rmtree(pwf.parent, ignore_errors=True)



BROWSER_PAGES = {"/news": "<title>News</title><p>Local news for the Windows browser turn: the turtle read this.</p>"}


@unittest.skipUnless(WIN, "Windows only")
class RealTurnBrowser(TasksAccount, RealTurn):
    """Your own browser end to end on Windows: 'Use your own browser' switched on by the person's command, the loop's
    broker, Chrome (for Testing) with the Turtle extension and the host found through the registry, and ONE real turn
    of the 4B model that reads a page through the person's browser with the verbs its instructions give it. The turn
    is a browser turn: network-locked, AS the tasks account; it gets the broker's address and its own key."""
    HOME_PREFIX = "w8-browser-turn-"
    OUT_NAME = "w8-browser"

    @classmethod
    def setUpClass(cls):
        cls.chrome_exe = os.environ.get("OWN_BROWSER_CHROME", "")
        if not cls.chrome_exe or not Path(cls.chrome_exe).is_file():
            if os.environ.get("CI"):
                raise AssertionError("OWN_BROWSER_CHROME must name Chrome for Testing on CI (windows.yml installs it)")
            raise unittest.SkipTest("set OWN_BROWSER_CHROME to a Chrome for Testing chrome.exe")
        super().setUpClass()

    def setUp(self):
        super().setUp()
        import http.server
        import threading
        self.chrome = None
        self.keys: list[str] = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                b = BROWSER_PAGES.get(self.path.split("?")[0], "<title>x</title>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass
        self.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.web.server_address[1]}"
        self.env["ORGANISM_MACHINE_DIR"] = str(self.h / "machine")
        self.env["ORGANISM_OWN_BROWSER_LOOPBACK_TEST"] = "1"   # the page is on 127.0.0.1 (Mac 0.2.4 refuses local pages)

    def tearDown(self):
        if self.chrome:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.chrome.pid)], capture_output=True)
        self.web.shutdown()
        import winreg
        for k in self.keys:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
            except OSError:
                pass
        super().tearDown()

    def loop_started(self) -> None:
        """Chrome starts once the loop's broker serves its pipe (the host started by Chrome connects to it)."""
        code = ("import sys; sys.path[:0] = [sys.argv[1] + '/core/browser_own', sys.argv[1] + '/lib/win']; "
                "import host, own; print(own.pipe_path(host.sock_path()))")
        pipe_file = Path(py_in(self.env, code, str(KIT)))
        t0 = time.time()
        while time.time() - t0 < 600 and not pipe_file.is_file() and self.loop.poll() is None:
            time.sleep(1)
        self.assertTrue(pipe_file.is_file(), "the loop's own-browser broker never served its pipe")
        ext = KIT / "core" / "browser_own" / "extension"
        self.chrome = subprocess.Popen([self.chrome_exe, f"--user-data-dir={self.h / 'ud'}", f"--load-extension={ext}",
                                        f"--disable-extensions-except={ext}", "--no-first-run",
                                        "--no-default-browser-check", "about:blank"], env=self.env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_one_real_turn_in_the_jail(self):          # here: a real browser turn
        own_py = (KIT / "core" / "browser_own" / "own.py").as_posix()
        ask = (f'Run this exact command in the shell: python "{own_py}" read {self.base}/news  It prints the page '
               "as JSON. Then create a file named page.txt in the organism's top folder containing the page text it "
               "printed. Then end the session.")
        self.prepare(ask)
        # the person switches it on (the app's switch runs this; it installs the host for Chrome and Edge)
        r = self.run_org("turtle", "capabilities", "on", "own_browser")
        sys.path.insert(0, str(KIT / "core" / "browser_own"))
        import host
        import winreg
        manifest = Path(os.environ.get("LOCALAPPDATA", "")) / "Coherent Turtle" / "NativeMessagingHosts" / f"{host.NAME}.json"
        self.assertTrue(manifest.is_file(), f"the switch did not install the host: {r.stdout + r.stderr}")
        k = r"Software\Google\Chrome for Testing\NativeMessagingHosts" + "\\" + host.NAME   # CfT's own key
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, k, 0, winreg.KEY_SET_VALUE) as hk:
            winreg.SetValueEx(hk, "", 0, winreg.REG_SZ, str(manifest))
        self.keys.append(k)
        # the person already said "Always" for this site (a first visit pauses for them: covered by the browser gate)
        code = ("import sys; sys.path[:0] = [sys.argv[1] + '/core/browser_own', sys.argv[1] + '/core/turtle', "
                "sys.argv[1] + '/lib', sys.argv[1] + '/lib/win']; import own; from pathlib import Path; r = Path(sys.argv[2])\n"
                "with own.state_lock(r):\n d = own.state(r); d['sites']['127.0.0.1'] = 'always'; "
                "own._wj(own._sd(r) / own.STATE, d)\nprint('ok')")
        self.assertEqual(py_in(self.env, code, str(KIT), str(self.root)), "ok")
        done, took, tail = self.run_until_turn()
        rec = json.dumps(done)[:1500]
        print(f"\nW8 browser real turn: {took / 60:.1f} min; record: " + rec, file=sys.stderr)
        sd = Path(py_in(self.env, STATE_DIR, str(KIT), str(self.root)))
        cur = json.loads((sd / "current.json").read_text())
        self.assertTrue(cur.get("net_locked"), f"the browser turn was not network-locked: {json.dumps(cur)[:800]}")
        log = sd / "own_browser_activity.jsonl"
        rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.is_file() else []
        print("W8 browser turn activity: " + json.dumps(rows[-5:])[:800], file=sys.stderr)
        self.assertTrue(any(r.get("action") == "read" and r.get("result") == "ok" for r in rows),
                        f"no page was read through the broker; activity {rows[-5:]}; record {rec}\n{tail}\n"
                        f"session log:\n{self.session_tail()}")
        hits = [p for p in self.root.rglob("page.txt") if ".organism" not in p.parts]
        self.assertTrue(hits, f"the browser turn did not write page.txt; record: {rec}\n{tail}\nsession log:\n"
                              f"{self.session_tail()}")
        self.assertIn("local news", hits[0].read_text(errors="replace").lower())
        owner = file_owner(hits[0])
        self.assertEqual(owner, self.wl.account_sid(), "page.txt was not written by the tasks account")


if __name__ == "__main__":
    unittest.main()
