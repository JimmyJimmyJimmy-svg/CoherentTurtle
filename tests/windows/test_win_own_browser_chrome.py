"""W8 gate: "Use your own browser" end to end on Windows, in a real browser.

  Chrome (Chrome for Testing: branded Chrome ignores --load-extension, b-measure 51508114839; same engine) with the
  Turtle extension unpacked, the native host found through the per-user registry key and started by Chrome through
  core/browser_own/host.cmd, the broker's private pipe, local test pages:
    connected      the extension reached the broker through host.cmd; a new site pauses for the person
    checkout       "Pay now" pauses; after the yes it is clicked once; a yes is used once
    batch          the 0.2.2 batch approval: one yes covers 2 sends, a third send pauses again
    locked read    a process running AS the tasks account (lib/win/winlocked.py; how a browser task runs on Windows)
                   reads a page through the broker (own.py read with the turn's key), while it cannot reach the
                   internet itself: the browser does the fetching, the task only reaches Turtle's local broker
    stop           Stop closes the tabs Turtle opened
  Edge (branded, preinstalled on the runner): the same extension and host through Edge's registry key; measured, not a
  gate (branded browsers may ignore --load-extension): prints MEASURED and skips when the extension never connects.

Needs OWN_BROWSER_CHROME (windows.yml installs Chrome for Testing) and an elevated run (the tasks account; the
installer's admin step). On CI it never skips the Chrome part.
"""
from __future__ import annotations

import ctypes
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "browser_own"), str(KIT / "core" / "turtle"), str(KIT / "lib"), str(KIT / "lib" / "win")]
EXT = KIT / "core" / "browser_own" / "extension"
WIN = sys.platform == "win32"
CFT_KEY = r"Software\Google\Chrome for Testing\NativeMessagingHosts"

PAGES = {
    "/news": "<title>News</title><p>Local news for the Windows browser gate.</p><a href='/shop'>Shop</a>",
    "/shop": "<title>Shop</title><button id=pay onclick=\"fetch('/paid',{method:'POST'});out.textContent='paid'\">"
             "Pay now</button><p id=out>not paid</p>",
    "/msg": "<title>Messages</title><label>To <input id=to></label><label>Message <textarea id=body></textarea>"
            "</label><button onclick=\"fetch('/sent',{method:'POST'});done.textContent='sent'\">Send</button>"
            "<p id=done></p>",
}

READ = r'''
import json, os, socket, subprocess, sys
out = {}
try:
    socket.create_connection(("1.1.1.1", 443), timeout=6).close(); out["internet"] = "CONNECTED"
except OSError as e:
    out["internet"] = "refused %s" % (getattr(e, "winerror", None) or e.errno)
r = subprocess.run([sys.executable, "-I", "-B", sys.argv[1], "read", sys.argv[2]], capture_output=True, text=True,
                   timeout=120, env=os.environ)
out["rc"], out["stdout"], out["stderr"] = r.returncode, r.stdout[-4000:], r.stderr[-2000:]
open(sys.argv[3], "w", encoding="utf-8").write(json.dumps(out))
'''


def elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:      # noqa: BLE001
        return False


class Pages:
    def __init__(self):
        self.posts: list[str] = []
        posts = self.posts

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                b = PAGES.get(self.path.split("?")[0], "<title>x</title>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                posts.append(self.path)
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"


class BrowserCase(unittest.TestCase):
    """One browser, the Turtle extension, the real host (registry key -> manifest -> host.cmd) and a broker."""
    BROWSER = ""

    @classmethod
    def browser_exe(cls) -> str:
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        cls.w = Path(tempfile.gettempdir()) / f"w8-ob-{cls.__name__}-{os.urandom(3).hex()}"   # not 0o700
        cls.w.mkdir()
        os.environ["XDG_STATE_HOME"] = str(cls.w / "state")
        os.environ["ORGANISM_MACHINE_DIR"] = str(cls.w / "machine")
        # Mac 0.2.4 (Turtle x One): the broker refuses local addresses; the fixture pages are on 127.0.0.1, as in the
        # Mac suite (tests/runtime/test_own_browser_chrome.py): the loop's own environment, a task cannot set it
        os.environ["ORGANISM_OWN_BROWSER_LOOPBACK_TEST"] = "1"
        for k in ("ORGANISM_TURN", "ORGANISM_ROOT"):
            os.environ.pop(k, None)
        import access
        import host
        import own
        import slot
        cls.own, cls.host = own, host
        cls.pages = Pages()
        cls.base = cls.pages.base
        cls.a = cls.w / "a"
        (cls.a / ".organism").mkdir(parents=True)
        (cls.a / ".organism" / "organism.json").write_text(json.dumps({"id": f"id-{cls.__name__.lower()}"}))
        cls.sd = slot.state_dir(cls.a)
        access.set_cap(cls.sd, "own_browser", True)
        cls.marked = []
        cls.b = own.Broker(cls.a, host.sock_path(), taint_mark=lambda m, t: cls.marked.append(m))
        cls.b.start()
        # the host as the person's install makes it (host.py install_windows: manifest in AppData\Local + HKCU keys),
        # here in a test AppData\Local; Chrome for Testing reads its own key (same manifest)
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(cls.w / "la")
        try:
            cls.inst = host.install_windows(["chrome", "edge", "chromium"])
        finally:
            if old is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = old
        import winreg
        cls.keys = [host.REG_KEYS[b] + "\\" + host.NAME for b in ("chrome", "edge", "chromium")]
        k = CFT_KEY + "\\" + host.NAME
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, k, 0, winreg.KEY_SET_VALUE) as h:
            winreg.SetValueEx(h, "", 0, winreg.REG_SZ, cls.inst["manifest"])
        cls.keys.append(k)
        ud = cls.w / "ud"
        cls.proc = subprocess.Popen([cls.browser_exe(), f"--user-data-dir={ud}", f"--load-extension={EXT}",
                                     f"--disable-extensions-except={EXT}", "--no-first-run", "--no-default-browser-check",
                                     *os.environ.get("OWN_BROWSER_CHROME_ARGS", "").split(), "about:blank"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < 90 and not cls.b.link.connected():
            time.sleep(0.5)
        cls.connect_s = time.time() - t0
        cls.tok = own.issue_token(cls.a, "t1", "helper")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "proc", None):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(cls.proc.pid)], capture_output=True)
        if getattr(cls, "b", None):
            cls.b.http.shutdown()
        import winreg
        for k in getattr(cls, "keys", []):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
            except OSError:
                pass
        shutil.rmtree(cls.w, ignore_errors=True)

    def call(self, **body):
        return self.b.handle(self.tok, body)

    def allow_site(self):
        r = self.call(verb="read", url=self.base + "/news")
        if r.get("paused"):
            self.own.answer(self.a, r["paused"]["ask_id"], "always")


@unittest.skipUnless(WIN, "Windows only")
class RealChromeWindows(BrowserCase):
    @classmethod
    def browser_exe(cls) -> str:
        return os.environ["OWN_BROWSER_CHROME"]

    @classmethod
    def setUpClass(cls):
        exe = os.environ.get("OWN_BROWSER_CHROME", "")
        if not exe or not Path(exe).is_file():
            if os.environ.get("CI"):
                raise AssertionError("OWN_BROWSER_CHROME must name Chrome for Testing on CI (windows.yml installs it)")
            raise unittest.SkipTest("set OWN_BROWSER_CHROME to a Chrome for Testing chrome.exe")
        super().setUpClass()

    def test_1_connected_through_host_cmd_and_site_ask(self):
        self.assertTrue(self.b.link.connected(), "the extension never reached the broker through host.cmd and the "
                                                 "registry key")
        print(f"\nW8 own browser: Chrome connected in {self.connect_s:.1f} s", file=sys.stderr)
        r = self.call(verb="read", url=self.base + "/news")
        self.assertIn("paused", r)
        self.own.answer(self.a, r["paused"]["ask_id"], "always")
        r = self.call(verb="read", url=self.base + "/news")
        self.assertTrue(r.get("ok"), r)
        self.assertIn("Local news", r.get("text", ""))

    def test_2_checkout_pauses_then_pays_once(self):
        self.allow_site()
        self.assertTrue(self.call(verb="read", url=self.base + "/shop")["ok"])
        pay = {"click": {"role": "button", "name": "Pay now"}}
        r = self.call(verb="step", step=pay)
        self.assertIn("paused", r)
        time.sleep(1)
        self.assertNotIn("/paid", self.pages.posts)
        self.own.answer(self.a, r["paused"]["ask_id"], "yes")
        self.assertTrue(self.call(verb="step", step=pay)["ok"])
        time.sleep(1)
        self.assertEqual(self.pages.posts.count("/paid"), 1)
        self.assertIn("paused", self.call(verb="step", step=pay), "a yes is used once")

    def test_3_an_approved_batch_sends_without_per_click_asks(self):     # 0.2.2 batch approval
        self.allow_site()
        self.assertTrue(self.call(verb="read", url=self.base + "/msg")["ok"])
        r = self.call(verb="batch", what="send 2 messages from list.csv", sites="127.0.0.1", count=2, source="list.csv")
        self.assertIn("paused", r)
        self.own.answer(self.a, r["paused"]["ask_id"], "yes")
        n0 = self.pages.posts.count("/sent")
        send = {"click": {"role": "button", "name": "Send"}}
        for _ in range(2):
            self.assertTrue(self.call(verb="step", step={"fill": {"label": "To", "value": "a@example.com"}})["ok"])
            self.assertTrue(self.call(verb="step", step=send)["ok"])
        self.assertIn("paused", self.call(verb="step", step=send), "a third send went through a batch of 2")
        time.sleep(1)
        self.assertEqual(self.pages.posts.count("/sent") - n0, 2)

    def test_4_a_task_as_the_tasks_account_reads_through_the_browser(self):
        if not elevated():
            if os.environ.get("CI"):
                self.fail("the locked read must run elevated on CI (the tasks account)")
            self.skipTest("needs an elevated run (the tasks account)")
        import winlocked
        import winsecret
        self.allow_site()
        st = self.w / "pw"
        st.mkdir(mode=0o700, exist_ok=True)
        pwf = winlocked.new_password(st)
        try:
            self.assertTrue(winlocked.setup(pwf)["ok"])
        finally:
            pwf.unlink()
        work = self.w / "task"
        work.mkdir()
        probe = work / "read.py"
        probe.write_text(READ, encoding="utf-8")
        out = work / "out.json"
        L = winlocked.Locked()
        try:
            L.grant(work, "M")
            L.grant(KIT, "RX")
            env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "PATH": os.environ.get("PATH", ""),
                   "TEMP": str(work), "TMP": str(work), "PYTHONUTF8": "1",
                   self.own.URL_ENV: self.b.url, self.own.TOKEN_ENV: self.tok}
            p = L.spawn([sys.executable, "-I", "-B", str(probe), str(KIT / "core" / "browser_own" / "own.py"),
                         self.base + "/news", str(out)], cwd=str(work), env=env)
            self.assertEqual(p.wait(180), 0)
        finally:
            L.close()
            winlocked.remove()
            winsecret.cred_delete(winlocked.CRED)
        r = json.loads(out.read_text(encoding="utf-8"))
        print("\nW8 locked read: " + json.dumps(r)[:1200], file=sys.stderr)
        self.assertTrue(r["internet"].startswith("refused"), r)
        self.assertEqual(r["rc"], 0, r)
        self.assertIn("Local news", r["stdout"], r)

    def test_5_stop_closes_turtle_tabs(self):
        self.allow_site()
        self.call(verb="read", url=self.base + "/news")
        self.assertTrue(self.call(verb="tabs").get("tabs"))
        self.assertTrue(self.b.link.call({"cmd": "stop"}).get("stopped"))
        self.assertEqual(self.call(verb="tabs").get("tabs"), [])

    def test_6_first_read_in_a_new_tab_is_the_page(self):
        """After Stop closed Turtle's tabs, the next read opens a new tab: it must return the page on the first try
        (run 52126915833: the old blank tab read 'complete' before the navigation began -> 'moved')."""
        self.allow_site()
        self.b.link.call({"cmd": "stop"})
        self.assertEqual(self.call(verb="tabs").get("tabs"), [])
        r = self.call(verb="read", url=self.base + "/shop")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r.get("title"), "Shop", r)


def edge_exe() -> str:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe").is_file():
            return str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    return ""


@unittest.skipUnless(WIN, "Windows only")
class EdgeMeasured(BrowserCase):
    """Edge as installed (branded): measured, not a gate."""

    @classmethod
    def browser_exe(cls) -> str:
        return edge_exe()

    @classmethod
    def setUpClass(cls):
        if not edge_exe():
            raise unittest.SkipTest("MEASURED: no Edge on this PC")
        super().setUpClass()

    def test_edge(self):
        if not self.b.link.connected():
            print(f"\nMEASURED Edge: the unpacked extension did not connect in {self.connect_s:.0f} s (branded Edge "
                  "may ignore --load-extension; a person loads it with Load unpacked)", file=sys.stderr)
            self.skipTest("MEASURED: branded Edge did not load the unpacked extension from the command line")
        print(f"\nMEASURED Edge: connected in {self.connect_s:.1f} s", file=sys.stderr)
        self.allow_site()
        r = self.call(verb="read", url=self.base + "/news")
        print("MEASURED Edge read: " + json.dumps(r)[:300], file=sys.stderr)
        self.assertTrue(r.get("ok"), r)
        self.assertIn("Local news", r.get("text", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
