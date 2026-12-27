"""W8 own browser on Windows (the link part): the broker's private pipe and the Native Messaging host.

  Link      own.HostLink serves a private named pipe (lib/win/winpipe.private_sddl) named in host.pipe; the real
            launcher core/browser_own/host.cmd, started the way Chrome starts a host (cmd.exe, the extension's origin
            as the first argument, 4-byte length + JSON on stdio), connects with the secret and relays a broker
            command to the "extension" and its answer back. A connection without the secret is dropped and never
            replaces the host; a wrong origin is refused at start.
  Install   host.py install writes the manifest in AppData\\Local (pointing at host.cmd) and one HKCU key per browser
            (Chrome and Edge), no admin; removed again by the test.
A turn cannot open the pipe: test_win_turn (same private_sddl as turtle-net's control pipe, measured there).
Run with the toolkit's pinned Windows Python; skips on other systems.
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "browser_own"), str(KIT / "lib" / "win")]


def read_msg(f) -> dict | None:
    h = f.read(4)
    if len(h) < 4:
        return None
    return json.loads(f.read(struct.unpack("<I", h)[0]))


def write_msg(f, obj: dict) -> None:
    b = json.dumps(obj).encode()
    f.write(struct.pack("<I", len(b)) + b)
    f.flush()


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Link(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.gettempdir()) / f"w8-own-{os.urandom(4).hex()}"
        (self.d / "browser_own").mkdir(parents=True)
        self.env = {**os.environ, "ORGANISM_MACHINE_DIR": str(self.d), "PYTHONUTF8": "1"}
        os.environ["ORGANISM_MACHINE_DIR"] = str(self.d)
        import own
        self.own = own
        import host
        self.sock = host.sock_path()
        self.link = own.HostLink(self.sock)
        self.link.serve()
        self.ext_id = host.EXT_ID

    def tearDown(self):
        srv = getattr(self.link, "_server", None)
        if srv:
            srv.close()
        shutil.rmtree(self.d, ignore_errors=True)

    def start_host(self, origin: str) -> subprocess.Popen:
        # as Chrome does on Windows: cmd.exe /d /c "<path from the manifest>" <origin> --parent-window=0
        return subprocess.Popen(["cmd.exe", "/d", "/c", str(KIT / "core" / "browser_own" / "host.cmd"), origin,
                                 "--parent-window=0"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self.env)

    def test_pipe_named_and_private(self):
        name = self.own.pipe_path(self.sock).read_text().strip()
        self.assertTrue(name.startswith("\\\\.\\pipe\\turtle-browser-"), name)
        self.assertEqual(int(self.own.pid_path(self.sock).read_text()), os.getpid())
        import winpipe
        with self.assertRaises(OSError):                      # a wrong server pid is refused by the client
            winpipe.connect(name, os.getpid() + 4, timeout=2)

    def test_host_relays_a_command_and_its_answer(self):
        h = self.start_host(f"chrome-extension://{self.ext_id}/")
        try:
            deadline = time.time() + 60
            while not self.link.connected() and time.time() < deadline and h.poll() is None:
                time.sleep(0.2)
            self.assertTrue(self.link.connected(), h.stderr.read().decode(errors="replace") if h.poll() is not None else "")
            got: dict = {}

            def call():
                got["r"] = self.link.call({"cmd": "status"}, timeout=30)
            t = threading.Thread(target=call)
            t.start()
            m = read_msg(h.stdout)                            # what the extension receives
            self.assertEqual(m.get("cmd"), "status", m)
            write_msg(h.stdin, {"id": m["id"], "ok": True, "tabs": 0})
            t.join(30)
            self.assertEqual(got.get("r", {}).get("ok"), True, got)
            self.assertEqual(got["r"].get("tabs"), 0)
        finally:
            h.stdin.close()
            h.wait(timeout=20)

    def test_without_the_secret_nothing_replaces_the_host(self):
        import winpipe
        name = self.own.pipe_path(self.sock).read_text().strip()
        c = winpipe.connect(name, os.getpid())
        c.sendall(b'{"hello_secret": "not it"}\n')
        time.sleep(1)
        self.assertFalse(self.link.connected())
        self.assertEqual(c.recv(10), b"")                    # dropped
        c.close()

    def test_wrong_origin_is_refused(self):
        h = self.start_host("chrome-extension://abcdefghijklmnopabcdefghijklmnop/")
        h.stdin.close()
        self.assertEqual(h.wait(timeout=30), 2)
        self.assertFalse(self.link.connected())


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Install(unittest.TestCase):
    def test_install_writes_manifest_and_keys(self):
        import winreg
        la = Path(tempfile.gettempdir()) / f"w8-la-{os.urandom(4).hex()}"
        la.mkdir()
        env = {**os.environ, "LOCALAPPDATA": str(la), "PYTHONUTF8": "1"}
        env.pop("ORGANISM_TURN", None)
        import host
        keys = [host.REG_KEYS[b] + "\\" + host.NAME for b in ("chrome", "edge")]
        try:
            r = subprocess.run([sys.executable, "-B", str(KIT / "core" / "browser_own" / "host.py"), "install"],
                               capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            man = json.loads(Path(out["manifest"]).read_text())
            self.assertTrue(Path(out["manifest"]).is_relative_to(la))
            self.assertEqual(Path(man["path"]).name, "host.cmd")
            self.assertTrue(Path(man["path"]).is_file())
            self.assertEqual(man["allowed_origins"], [f"chrome-extension://{host.EXT_ID}/"])
            self.assertTrue(Path(out["extension_folder"]).is_relative_to(la))
            for k in keys:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k) as h:
                    self.assertEqual(winreg.QueryValueEx(h, "")[0], out["manifest"])
        finally:
            for k in keys:
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
                except OSError:
                    pass
            shutil.rmtree(la, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
