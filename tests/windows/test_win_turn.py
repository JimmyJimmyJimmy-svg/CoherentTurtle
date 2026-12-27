"""W4c gate: a real task turn on Windows, confined (core/turtle/winturn.py: Low turn token), on the CPU runner.

  KeysOutOfReach  a process confined exactly as a turn's (winturn.probe_in_turn_jail: same token, grants, job,
                  desktop) cannot read Turtle's Credential Manager items, list them, read a private file of the
                  turtle's state (the second-secret file's kind), read the person's Documents, write the turtle's
                  state, or open the person's other processes; it can write the organism's folder, read the toolkit,
                  make a window on its own desktop and start children with ignored stdio (positive controls)
  RealTurn        the person's request goes in with `organism turtle urgent`, the loop (`organism turtle run`) starts
                  the engine, runs ONE real turn of the catalog 4B model through OpenCode inside the jail, and the work
                  it was asked for is on disk; the turn is recorded as sandboxed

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
sys.path[:0] = [str(KIT / "lib"), str(KIT / "lib" / "win"), str(KIT / "core" / "turtle")]
import launch  # noqa: E402

WIN = os.name == "nt"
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


@unittest.skipUnless(WIN, "Windows only")
class RealTurn(unittest.TestCase):
    def setUp(self):
        data = os.environ.get("W4_DATA")
        if not data or not (Path(data) / "models").is_dir():
            if os.environ.get("W4_ALLOW_SKIP") == "1":
                self.skipTest("W4_DATA not set")
            self.fail("W4_DATA must name a data folder whose models/ holds qwen3.5-4b (windows.yml fetches it)")
        self.oc = KIT / ".tools" / "opencode" / "opencode.exe"
        self.assertTrue(self.oc.is_file(), "fetch_tools.py --opencode first")
        self.h = plain_home("w4c-turn-")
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
            dst = Path(out) / "w4c"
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

    def turns(self) -> list:
        p = self.root / "logs" / "turns.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    def test_one_real_turn_in_the_jail(self):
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
        self.run_org("turtle", "urgent", ASK)
        (self.root / "logs").mkdir(exist_ok=True)
        t0 = time.time()
        with open(self.root / "logs" / "turtle-loop.log", "ab") as lf:
            self.loop = subprocess.Popen([*launch.organism(KIT), "turtle", "run"], env=self.env, cwd=str(self.root),
                                         stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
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
        print(f"\nW4c real turn: {took / 60:.1f} min; record: " + json.dumps(done)[:1500], file=sys.stderr)
        hits = [p for p in self.root.rglob("hello.txt") if ".organism" not in p.parts]
        self.assertTrue(hits, f"the turn did not write hello.txt; turn record: {json.dumps(done)[:1500]}\n{tail}")
        self.assertIn("hello from windows", hits[0].read_text(errors="replace").lower())
        self.assertTrue(done.get("sandbox"), f"the turn was not recorded as jailed: {json.dumps(done)[:800]}")


if __name__ == "__main__":
    unittest.main()
