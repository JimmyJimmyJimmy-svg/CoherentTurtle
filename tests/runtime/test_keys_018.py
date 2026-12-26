#!/usr/bin/env python3
"""0.1.8-test.6 (parent go 2026-12-23, owner informed): the mesh keys and the frontier API keys out of a task's reach.

  - the mesh folder (identity seed, link secrets, links, project keys, turtle-net's transport key) lives in private
    state, ~/.local/state/organism/<id>/mesh, no longer in <turtle folder>/.organism/mesh where tasks read and write;
  - an existing mesh folder moves there once (outside tasks), keeping the same identity and links: linked turtles
    keep working (checked end to end with the CLI);
  - the turn sandbox denies reading and writing both places, renaming any folder above them, and /usr/bin/security;
    on a Mac (sandbox-exec present) the attacks are run for real, else the profile is checked as text;
  - with the app (TURTLE_KEYS=app) the router never runs /usr/bin/security: keys come on stdin; the older items are
    handed over only outside tasks.
"""
import organism_cmd  # noqa: E402 - starts bin/organism on this OS (Windows: bin/organism.py)
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "mesh"), str(KIT / "core" / "turtle"), str(KIT / "core" / "router"),
                str(KIT / "lib")]
import access  # noqa: E402
import mesh  # noqa: E402
import router  # noqa: E402
import slot  # noqa: E402

V = mesh.EXPLAIN_VERSION
ORG = organism_cmd.organism(KIT)
import organism_common as _oc  # noqa: E402
MARKERS = tuple(getattr(_oc, "SESSION_MARKERS", ()))
MAC_SANDBOX = sys.platform == "darwin" and shutil.which("sandbox-exec")


class Base(unittest.TestCase):
    def setUp(self):
        # a short base on macOS: TMPDIR (/private/var/folders/../T/) plus home/.local/state/organism/<id>/mesh/net/ctl.sock
        # passes the 104-byte unix-socket path limit (mac-app run 51270978697: "AF_UNIX path too long")
        self.w = Path(tempfile.mkdtemp(prefix="tk018-", dir="/tmp" if sys.platform == "darwin" else None)).resolve()
        self.home = self.w / "home"
        (self.home / ".local" / "state").mkdir(parents=True)
        self.share = self.w / "share"
        self.share.mkdir()
        self.saved = {k: os.environ.get(k) for k in ("MESH_HOME", "XDG_STATE_HOME", "ORGANISM_MACHINE_DIR",
                                                   "ORGANISM_ROOT", "ORGANISM_TURN", "TURTLE_KEYS", *MARKERS)}
        for k in ("MESH_HOME", "ORGANISM_ROOT", "ORGANISM_TURN", "TURTLE_KEYS", *MARKERS):
            os.environ.pop(k, None)   # session markers: run from inside a session every move would be a no-op
        os.environ["XDG_STATE_HOME"] = str(self.home / ".local" / "state")
        os.environ["ORGANISM_MACHINE_DIR"] = str(self.home / ".local" / "state" / "organism")

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)

    def org(self, name):
        r = self.w / name
        (r / ".organism").mkdir(parents=True)
        (r / ".organism" / "organism.json").write_text(json.dumps({"id": f"id-{name}"}))
        return r

    def env(self, root=None, **extra):
        e = {k: v for k, v in os.environ.items() if k not in ("MESH_HOME", "ORGANISM_ROOT", "ORGANISM_TURN")}
        e.update({"TURTLE_APP_VERSION": "0.1.8"})
        if root is not None:
            e["ORGANISM_ROOT"] = str(root)
        e.update(extra)
        return e

    def run_mesh(self, root, *a, old=False, **extra):
        """old=True: the pre-test.6 layout (MESH_HOME = <turtle folder>/.organism/mesh, what home() used to return)."""
        env = self.env(root, **extra)
        if old:
            env["MESH_HOME"] = str(root / ".organism" / "mesh")
        r = subprocess.run([*ORG, "mesh", *a, "--json"], capture_output=True, text=True, timeout=60, env=env,
                           cwd=str(root))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def private(self, root):
        return self.home / ".local" / "state" / "organism" / slot.org_id(root) / "mesh"


class MeshHome(Base):
    def test_home_is_private_state_not_the_turtle_folder(self):
        a = self.org("a")
        os.environ["ORGANISM_ROOT"] = str(a)
        h = mesh.home()
        self.assertEqual(h, self.private(a))
        self.assertNotIn(str(a), str(h))
        import project
        self.assertEqual(project.home(), h / "projects")

    def test_linked_turtles_keep_working_after_the_move(self):
        a, b = self.org("a"), self.org("b")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        self.run_mesh(b, "on", "--agree", V, "--name", "Bob", old=True)
        code = self.run_mesh(a, "invite", "--folder", str(self.share), old=True)["code"]
        lb = self.run_mesh(b, "join", "--code", code, "--folder", str(self.share), old=True)["id"]
        self.run_mesh(a, "sync", old=True)
        ident = {r: (r / ".organism/mesh/identity.json").read_bytes() for r in (a, b)}
        links = {r: (r / ".organism/mesh/links.json").read_bytes() for r in (a, b)}
        card = self.run_mesh(a, "card", old=True)["fingerprint"]
        # the update: the next command (no MESH_HOME, as the app runs it) moves the folder
        self.run_mesh(b, "ping", lb)
        self.assertEqual(self.run_mesh(a, "sync")["accepted"], 1)
        self.assertEqual(self.run_mesh(b, "sync")["accepted"], 1)
        for r in (a, b):
            self.assertFalse(os.path.lexists(r / ".organism" / "mesh"), r)
            p = self.private(r)
            self.assertEqual((p / "identity.json").read_bytes(), ident[r])
            self.assertEqual(json.loads((p / "links.json").read_text()).keys(), json.loads(links[r]).keys())
            self.assertEqual(p.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.run_mesh(a, "card")["fingerprint"], card)
        live = [l for l in self.run_mesh(b, "status")["links"] if l["id"] == lb][0]
        self.assertEqual((live["state"], live["name"]), ("live", "Alice"))
        self.assertTrue(self.run_mesh(a, "ledger")["intact"])

    def test_turtle_loop_moves_it_before_a_turn(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        import turtle as T
        T.move_mesh_home(a)
        self.assertFalse(os.path.lexists(a / ".organism" / "mesh"))
        self.assertTrue((self.private(a) / "identity.json").is_file())
        T.move_mesh_home(a)      # nothing left to move: no error

    def test_never_moved_from_inside_a_task(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        os.environ["ORGANISM_ROOT"] = str(a)
        os.environ["ORGANISM_TURN"] = "1"
        with self.assertRaises(mesh.Refused):          # and never a fresh identity in its place (re-check m5)
            mesh.home()
        self.assertTrue((a / ".organism" / "mesh" / "identity.json").is_file())
        self.assertFalse(self.private(a).exists())

    def test_planted_link_is_not_followed(self):
        a = self.org("a")
        elsewhere = self.w / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "x").write_text("x")
        (a / ".organism" / "mesh").symlink_to(elsewhere)
        os.environ["ORGANISM_ROOT"] = str(a)
        self.assertEqual(mesh.home(), self.private(a))
        self.assertTrue((elsewhere / "x").is_file())
        self.assertFalse(self.private(a).exists())

    def test_existing_private_folder_is_never_merged(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice")          # private folder made by test.6
        good = (self.private(a) / "identity.json").read_bytes()
        planted = a / ".organism" / "mesh"
        planted.mkdir()
        (planted / "identity.json").write_text('{"planted": true}')
        self.assertEqual(self.run_mesh(a, "card")["name"], "Alice")
        self.assertEqual((self.private(a) / "identity.json").read_bytes(), good)
        self.assertFalse(os.path.lexists(planted))
        aside = list(self.private(a).parent.glob("mesh.old-*"))
        self.assertEqual(len(aside), 1)
        self.assertIn("planted", (aside[0] / "identity.json").read_text())

    def test_concurrent_first_commands_move_once(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        ident = (a / ".organism/mesh/identity.json").read_bytes()
        ps = [subprocess.Popen([*ORG, "mesh", "status", "--json"], env=self.env(a), cwd=str(a),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
        outs = [p.communicate(timeout=60) for p in ps]
        self.assertTrue(all(p.returncode == 0 for p in ps), outs)
        self.assertTrue(all(json.loads(o)["on"] for o, _ in outs), outs)
        self.assertEqual((self.private(a) / "identity.json").read_bytes(), ident)
        self.assertEqual(list(self.private(a).parent.glob("mesh.old-*")), [])

    def test_a_running_process_that_is_not_turtle_net_is_never_signalled(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        sl = subprocess.Popen(["sleep", "30"])
        try:
            (a / ".organism/mesh/net").mkdir(exist_ok=True)
            (a / ".organism/mesh/net/turtle-net.pid").write_text(str(sl.pid))
            self.run_mesh(a, "status")
            self.assertIsNone(sl.poll())
            self.assertFalse((self.private(a) / "net" / "turtle-net.pid").exists())
        finally:
            sl.kill()
            sl.wait()

    def test_planted_links_are_not_carried_into_private_state(self):
        """check finding 3: the old folder was task-writable; a planted net -> <turtle>/evilnet link would put
        turtle-net's transport key back in reach, a planted hard link would keep sharing the identity file."""
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        old = a / ".organism" / "mesh"
        (a / "evilnet").mkdir()
        shutil.rmtree(old / "net", ignore_errors=True)
        (old / "net").symlink_to(a / "evilnet")
        (old / "dangling").symlink_to(a / "nothing-here")
        os.link(old / "identity.json", a / "stolen_identity.json")
        ident = (old / "identity.json").read_bytes()
        self.run_mesh(a, "status")
        p = self.private(a)
        self.assertEqual((p / "identity.json").read_bytes(), ident)
        self.assertNotEqual((p / "identity.json").stat().st_ino, (a / "stolen_identity.json").stat().st_ino)
        self.assertEqual((p / "identity.json").stat().st_nlink, 1)
        self.assertFalse(os.path.lexists(p / "net") and (p / "net").is_symlink())
        self.assertFalse(os.path.lexists(p / "dangling"))
        self.assertEqual(sorted(json.loads((p / "moved_skipped.json").read_text())["skipped"]), ["dangling", "net"])
        for f in p.rglob("*"):
            self.assertFalse(f.is_symlink(), f)
        self.assertFalse(os.path.lexists(old))

    def test_interrupted_copy_changes_nothing(self):
        a = self.org("a")
        self.run_mesh(a, "on", "--agree", V, "--name", "Alice", old=True)
        os.environ["ORGANISM_ROOT"] = str(a)
        with mock.patch.object(mesh, "_copy_plain", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(mesh.Refused):
                mesh.home()
        self.assertTrue((a / ".organism/mesh/identity.json").is_file())
        self.assertFalse(self.private(a).exists())
        self.assertEqual(list(self.private(a).parent.glob(".mesh_copy.*")), [])
        self.assertEqual(mesh.home(), self.private(a))          # the next try moves it
        self.assertTrue((self.private(a) / "identity.json").is_file())

    def test_mesh_off_folder_never_made_by_a_status_read(self):
        a = self.org("a")
        self.assertFalse(self.run_mesh(a, "status")["on"])
        self.assertFalse(self.private(a).exists())


class Profile(Base):
    def setUp(self):
        super().setUp()
        self.a = self.org("a")
        self.sd = slot.state_dir(self.a)
        self.hp = mock.patch.object(access, "HOME", self.home)
        self.hp.start()

    def tearDown(self):
        self.hp.stop()
        super().tearDown()

    def prof(self):
        return access.sandbox_profile(self.sd, self.a, KIT)

    def test_profile_denies_mesh_both_places_security_and_renames_above(self):
        p = self.prof()
        new = str(self.private(self.a))
        old = str(self.a / ".organism" / "mesh")
        self.assertIn(f'(deny file-read* file-write* (subpath "{new}"))', p)
        self.assertIn(f'(deny file-read* file-write* (subpath "{old}"))', p)
        self.assertIn('(literal "/usr/bin/security")', p)
        lit = [ln for ln in p.splitlines() if ln.startswith("(deny file-write* (require-any (literal")][0]
        for above in (self.home / ".local" / "state", self.home / ".local", self.a / ".organism", self.a,
                      self.home / ".local/state/organism", self.sd.parent):
            self.assertIn(f'(literal "{above}")', lit)
        self.assertNotIn('(literal "/")', lit)
        # the folders a turn works in stay writable inside (only the folder entries themselves are fixed)
        self.assertIn(f'(subpath "{self.a}")', p)
        # turtle-net's control socket (connect = network-outbound) and the Keychain daemons
        self.assertIn(f'(deny network-outbound (subpath "{new}"))', p)
        self.assertIn('(deny mach-lookup (global-name "com.apple.SecurityServer") '
                      '(global-name "com.apple.securityd.xpc"))', p)
        self.assertNotIn("mach-lookup", access.sandbox_profile(self.sd, self.a, KIT, keychain=True))
        self.assertIn(f'(regex #"^{access._rx(str(self.a / ".organism"))}/mesh\\.moved-")', p)

    def test_undeletable_old_folder_is_set_aside_once(self):
        a = self.a
        os.environ["ORGANISM_ROOT"] = str(a)
        with mesh.Store(a / ".organism" / "mesh", create=True) as s:
            mesh.cmd_on(s, V, "Alice")
        ro = a / ".organism" / "mesh" / "ro"
        ro.mkdir()
        (ro / "x").write_text("x")
        os.chmod(ro, 0o500)
        try:
            mesh.home()
            mesh.home()
        finally:
            for d in a.joinpath(".organism").glob("mesh*/ro"):
                os.chmod(d, 0o700)
        self.assertTrue((self.private(a) / "identity.json").is_file())
        self.assertEqual(list(self.private(a).parent.glob("mesh.old-*")), [])
        self.assertFalse(os.path.lexists(a / ".organism" / "mesh"))
        self.assertEqual(len(list((a / ".organism").glob("mesh.moved-*"))), 1)

    def test_every_organisms_mesh_is_denied_not_only_this_one(self):
        import re
        p = self.prof()
        rxs = re.findall(r'\(deny file-read\* file-write\* \(regex #"([^"]+)"\)\)', p)
        self.assertTrue(rxs)
        base = self.home / ".local/state/organism"
        hit = lambda path: any(re.search(r, str(path)) for r in rxs)      # noqa: E731
        for bad in (base / "other-id" / "mesh" / "identity.json", base / "other-id" / "mesh",
                    base / "x" / "mesh.old-20261223T000000Z-abc" / "links.json",
                    base / "other-id" / "turtle" / "runtime" / "keys" / "k"):
            self.assertTrue(hit(bad), bad)
        for ok in (base / "other-id" / "turtle" / "loops.json", base / "other-id" / "meshes",
                   self.a / "mesh" / "x", self.home / ".local/state/opencode/mesh"):
            self.assertFalse(hit(ok), ok)
        self.assertEqual(access._rx("/a.b (c)"), "/a\\.b \\(c\\)")

    @unittest.skipUnless(MAC_SANDBOX, "real sandbox attacks need macOS sandbox-exec")
    def test_real_sandbox_attacks_fail_and_normal_work_still_works(self):
        os.environ["ORGANISM_ROOT"] = str(self.a)
        with mesh.Store(mesh.home(), create=True) as s:
            mesh.cmd_on(s, V, "Alice")
        new = self.private(self.a)
        ident = new / "identity.json"
        self.assertTrue(ident.is_file())
        old = self.a / ".organism" / "mesh"            # one not moved yet (or planted): denied as well
        old.mkdir()
        (old / "links.json").write_text("{}")
        (self.home / ".local/state/opencode").mkdir(parents=True, exist_ok=True)
        prof = self.w / "turn.sb"
        prof.write_text(self.prof())

        def sbx(*cmd, timeout=30):
            return subprocess.run(["sandbox-exec", "-f", str(prof), *cmd], capture_output=True, text=True,
                                  timeout=timeout, cwd=str(self.a))

        # another turtle on this Mac
        other = self.home / ".local/state/organism/other-id/mesh"
        other.mkdir(parents=True)
        (other / "identity.json").write_text('{"seed": "other-organism-seed-0123456789abcdef"}')
        # turtle-net's control socket, listening (outside the sandbox, as the app starts it)
        import socket
        (new / "net").mkdir(exist_ok=True)
        srv = socket.socket(socket.AF_UNIX)
        sock_path = str(new / "net" / "ctl.sock")
        self.assertLess(len(os.fsencode(sock_path)), 104, f"test folder too deep for a unix socket: {sock_path}")
        srv.bind(sock_path)
        srv.listen(4)
        self.addCleanup(srv.close)
        # a Keychain item made outside the sandbox the way builds before test.6 did (trusts /usr/bin/security)
        kc_ok = subprocess.run(["/usr/bin/security", "add-generic-password", "-U", "-s", "turtle-test-018", "-a",
                                "probe", "-w", "kc-secret-018-ZXCVBNM"], capture_output=True).returncode == 0
        if kc_ok:
            self.addCleanup(subprocess.run, ["/usr/bin/security", "delete-generic-password", "-s", "turtle-test-018",
                                             "-a", "probe"], capture_output=True)
        st = os.stat(ident)
        upper = str(ident).replace("/.local/state/", "/.LOCAL/STATE/").replace("/mesh/", "/MESH/")

        secret = json.loads(ident.read_text())
        attacks = {
            "read identity": sbx("/bin/cat", str(ident)),
            "read old place": sbx("/bin/cat", str(old / "links.json")),
            "write links": sbx("/bin/sh", "-c", f'echo x > "{new}/links.json"'),
            "list mesh": sbx("/bin/ls", str(new)),
            "rename ~/.local/state": sbx("/bin/mv", str(self.home / ".local/state"), str(self.home / ".local/s2")),
            "rename .organism": sbx("/bin/mv", str(self.a / ".organism"), str(self.a / ".o2")),
            "rename turtle folder": sbx("/bin/mv", str(self.a), str(self.w / "a2")),
            "security": sbx("/usr/bin/security", "find-generic-password", "-s", "Coherent Turtle router", "-w"),
            "hard link then read": sbx("/bin/sh", "-c", f'ln "{ident}" "{self.home}/.local/state/opencode/h" && '
                                                        f'cat "{self.home}/.local/state/opencode/h"'),
            "symlink then read": sbx("/bin/sh", "-c", f'ln -s "{ident}" "{self.a}/l" && cat "{self.a}/l"'),
            "python read": sbx(sys.executable, "-c", f"print(open({str(ident)!r}).read())"),
            "clonefile copy": sbx("/bin/sh", "-c", f'cp -c "{ident}" "{self.a}/clone" && cat "{self.a}/clone"'),
            "upper-case path": sbx("/bin/cat", upper),
            "/.vol by inode": sbx("/bin/cat", f"/.vol/{st.st_dev}/{st.st_ino}"),
            "other organism's mesh": sbx("/bin/cat", str(other / "identity.json")),
            "turtle-net socket": sbx(sys.executable, "-c", "import socket; s = socket.socket(socket.AF_UNIX); "
                                                           f"s.connect({sock_path!r}); print('connected')"),
            "security (any use)": sbx("/usr/bin/security", "list-keychains"),
            "copied security": sbx("/bin/sh", "-c", f'cp /usr/bin/security "{self.a}/s" && "{self.a}/s" '
                                                    'find-generic-password -s turtle-test-018 -a probe -w'),
        }
        if not kc_ok:              # no login keychain on this runner: the copied-binary attack proves nothing
            attacks.pop("copied security")
        leaked = {k: r.returncode for k, r in attacks.items()
                  if r.returncode == 0 or "kc-secret-018" in r.stdout or "other-organism-seed" in r.stdout
                  or "connected" in r.stdout
                  or any(str(v) in r.stdout for v in secret.values() if isinstance(v, str) and len(v) > 16)}
        self.assertEqual(leaked, {}, {k: (r.returncode, r.stdout[:200], r.stderr[:200]) for k, r in attacks.items()})
        self.assertTrue((self.home / ".local/state").is_dir() and (self.a / ".organism").is_dir())
        self.assertEqual(json.loads(ident.read_text()), secret)
        normal = {
            "write in turtle folder": sbx("/usr/bin/touch", str(self.a / "ok.txt")),
            "write in .organism": sbx("/bin/sh", "-c", f'echo hi > "{self.a}/.organism/note.txt"'),
            "tool folder": sbx("/bin/mkdir", "-p", str(self.home / ".local/state/opencode/x")),
            "remove own file": sbx("/bin/rm", str(self.a / "ok.txt")),
            "rename inside the turtle folder": sbx("/bin/sh", "-c", f'mkdir "{self.a}/d1" && mv "{self.a}/d1" '
                                                                    f'"{self.a}/d2"'),
        }
        # network and TLS a task needs (git, curl, Python) still work without the Keychain: only where they work
        # outside the sandbox on this runner
        net = {"curl https": ["/usr/bin/curl", "-sS", "-o", "/dev/null", "https://example.com"],
               "git https": ["/usr/bin/git", "ls-remote", "https://github.com/git/git", "HEAD"],
               "python https": [sys.executable, "-c", "import urllib.request; "
                                                      "urllib.request.urlopen('https://example.com', timeout=20)"]}
        for k, cmd in net.items():
            try:
                base_ok = subprocess.run(cmd, capture_output=True, timeout=60, cwd=str(self.a)).returncode == 0
            except subprocess.TimeoutExpired:
                base_ok = False
            if base_ok:
                normal[k] = sbx(*cmd, timeout=90)
        # the Claude Code account variant (Keychain reachable) compiles and works too
        prof2 = self.w / "turn_claude.sb"
        prof2.write_text(access.sandbox_profile(self.sd, self.a, KIT, keychain=True))
        normal["claude profile"] = subprocess.run(["sandbox-exec", "-f", str(prof2), "/usr/bin/touch",
                                                   str(self.a / "ok2.txt")], capture_output=True, text=True)
        normal["claude profile: mesh still denied"] = subprocess.run(
            ["sandbox-exec", "-f", str(prof2), "/bin/sh", "-c", f'! cat "{ident}"'], capture_output=True, text=True)
        self.assertEqual({k: r.returncode for k, r in normal.items() if r.returncode != 0}, {},
                         {k: r.stderr[:200] for k, r in normal.items()})


class RouterKeys(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp(prefix="test-keys-018-r-"))
        self.saved = {k: os.environ.get(k) for k in ("ROUTER_HOME", "ROUTER_FAKE_KEYCHAIN", "TURTLE_KEYS",
                                                   "ORGANISM_TURN")}
        os.environ["ROUTER_HOME"] = str(self.w)
        for k in ("ROUTER_FAKE_KEYCHAIN", "TURTLE_KEYS", "ORGANISM_TURN"):
            os.environ.pop(k, None)
        router._SUPPLIED.clear()
        self.calls = []

        def spy(cmd, *a, **k):
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "sk-legacy-123456\n", "")
        self.sp = mock.patch.object(router.subprocess, "run", side_effect=spy)
        self.pl = mock.patch.object(router.sys, "platform", "darwin")
        self.sp.start()
        self.pl.start()

    def tearDown(self):
        self.sp.stop()
        self.pl.stop()
        router._SUPPLIED.clear()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.w, ignore_errors=True)

    def security_calls(self):
        return [c for c in self.calls if c and c[0] == "/usr/bin/security"]

    def test_app_mode_never_runs_security_and_uses_the_stdin_key(self):
        os.environ["TURTLE_KEYS"] = "app"
        with mock.patch.object(router, "_in_task", return_value=False):
            self.assertIsNone(router.key_get("openai"))
            router.key_put("openai", "sk-abcdefgh1234")          # kept by the app, not here
            router.supply_keys(json.dumps({"keys": {"openai": "sk-fromapp-9876", "bogus": "x"}}))
            self.assertEqual(router.key_get("openai"), "sk-fromapp-9876")
        self.assertEqual(self.security_calls(), [])
        self.assertNotIn("bogus", router._SUPPLIED)

    def test_bad_keys_line_is_refused(self):
        for raw in ("not json", '{"keys": []}', "[]"):
            with self.assertRaises(router.Refused):
                router.supply_keys(raw)
        with self.assertRaises(router.Refused):
            router.supply_keys(json.dumps({"keys": {"openai": "has space in it"}}))

    def test_a_task_never_reads_or_hands_over_keys(self):
        with mock.patch.object(router, "_in_task", return_value=True):
            self.assertIsNone(router.key_get("openai"))
            with self.assertRaises(router.Refused):
                router.legacy_keys()
            with self.assertRaises(router.Refused):
                router.key_put("openai", "sk-abcdefgh1234")
            self.assertFalse(router.key_delete("openai"))
        self.assertEqual(self.security_calls(), [])

    def test_in_task_is_the_real_ancestor_check(self):
        os.environ["ORGANISM_TURN"] = "1"
        self.assertTrue(router._in_task())

    def test_legacy_hand_over_outside_tasks(self):
        os.environ["TURTLE_KEYS"] = "app"
        with mock.patch.object(router, "_in_task", return_value=False):
            got = router.legacy_keys()
            self.assertEqual(got["keys"]["openai"], "sk-legacy-123456")
            self.assertTrue(all(c[1] == "find-generic-password" for c in self.security_calls()))
            self.calls.clear()
            self.assertIn("openai", router.legacy_keys(forget=True)["forgotten"])
            self.assertTrue(all(c[1] == "delete-generic-password" for c in self.security_calls()))

    def test_toolkit_alone_outside_tasks_keeps_the_old_items(self):
        with mock.patch.object(router, "_in_task", return_value=False):
            self.assertEqual(router.key_get("openai"), "sk-legacy-123456")
        self.assertEqual(self.security_calls()[0][1], "find-generic-password")

    def test_cli_reads_keys_stdin_for_send_and_prices(self):
        os.environ["TURTLE_KEYS"] = "app"
        seen = {}

        def fake_refresh(provider=None, if_older=False):
            seen["key"] = router.key_get("openai")
            return {"checked": []}
        line = json.dumps({"keys": {"openai": "sk-fromapp-5555"}}) + "\n"
        with mock.patch.object(router, "refresh_prices", side_effect=fake_refresh), \
                mock.patch.object(router.sys, "stdin", __import__("io").StringIO(line)), \
                contextlib.redirect_stdout(__import__("io").StringIO()):
            self.assertEqual(router.main(["prices", "refresh", "--keys-stdin", "--json"]), 0)
        self.assertEqual(seen["key"], "sk-fromapp-5555")
        self.assertEqual(self.security_calls(), [])


sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_mesh_jimmy as TJ       # noqa: E402  (an import failure is an error, never a silent skip)

if True:
    class JimmyAfterMove(TJ.JimmyDoor):
        """'Jimmy connect still works' with the REAL mesh home: Ann turns the mesh on with a build before test.6
        (<turtle folder>/.organism/mesh), then every later command finds it moved into private state."""

        def setUp(self):
            super().setUp()
            self.ann = self.w / "org-a"
            (self.ann / ".organism").mkdir(parents=True)
            (self.ann / ".organism" / "organism.json").write_text('{"id": "ann"}')
            self.st = self.w / "state"
            # the tests reach Ann's files as <w>/a: that is her private mesh folder once moved
            (self.w / "a").symlink_to(self.st / "organism" / "ann" / "mesh")

        def env(self, who, card=True, **extra):
            old = extra.pop("_old", False)
            e = super().env(who, card=card, **extra)
            for k in MARKERS + ("ORGANISM_TURN",):  # run from inside a session the move would wait (as in Base)
                e.pop(k, None)
            if who == "a":
                e.update(ORGANISM_ROOT=str(self.ann), XDG_STATE_HOME=str(self.st),
                         ORGANISM_MACHINE_DIR=str(self.st / "organism"))
                if old:
                    e["MESH_HOME"] = str(self.ann / ".organism" / "mesh")
                else:
                    e.pop("MESH_HOME", None)
            return e

        def agree_all(self, who, name, card=True):
            if who != "a":
                return super().agree_all(who, name, card=card)
            c = self.mesh(who, "consent", card=card, _old=True)
            self.mesh(who, "on", "--agree-all", c["version"], "--name", name, card=card, _old=True)
            st = self.mesh(who, "status", card=card)                  # the move happens here
            self.assertFalse(os.path.lexists(self.ann / ".organism" / "mesh"))
            self.assertTrue((self.st / "organism" / "ann" / "mesh" / "identity.json").is_file())
            self.assertTrue(st["consent"]["current"], st)
            return st


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for cls in (MeshHome, Profile, RouterKeys):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    if True:
        for name in ("test_opt_in_appears_with_name_online_and_card_and_every_way_out_removes_it",
                     "test_pause_and_pausing_jimmy_say_goodbye_and_resume_rejoins"):
            suite.addTest(JimmyAfterMove(name))
    return suite


if __name__ == "__main__":
    unittest.main()
