#!/usr/bin/env python3
"""host.py — Coherent Turtle's Native Messaging host (0.2 milestone B). Stdlib only.

Chrome starts this program itself when the Turtle extension connects (no network port; Chrome passes the caller's
origin as the first argument and only the extension id in the host manifest's allowed_origins can start it). It relays
messages between the extension (stdio, 4-byte length + JSON) and the turtle's broker (unix socket
<machine dir>/browser_own/host.sock, JSON lines), and nothing else: it never reads pages, cookies or files.

  host.py install [--browser chrome|chrome-for-testing|chromium] [--dir DIR]   write the host manifest (person's shell
                                                                              or the app; never from a task)
"""
from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "to.organism.turtle.browser"
EXT_ID = (HERE / "extension" / "ID").read_text().strip()
MAX_MSG = 1024 * 1024 - 1           # Chrome's limit for host -> extension messages
DIRS = {"chrome": "Google/Chrome", "chrome-for-testing": "Google/Chrome for Testing", "chromium": "Chromium"}


def sock_path() -> Path:
    return Path(os.environ.get("ORGANISM_MACHINE_DIR") or Path.home() / ".local" / "state" / "organism") / \
        "browser_own" / "host.sock"


def read_msg(stream) -> dict | None:
    h = stream.read(4)
    if len(h) < 4:
        return None
    n = struct.unpack("<I", h)[0]
    if n > 64 * 1024 * 1024:
        return None
    try:
        m = json.loads(stream.read(n))
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


def write_msg(stream, obj: dict, lock: threading.Lock) -> None:
    b = json.dumps(obj).encode()
    n = MAX_MSG // 2
    while len(b) > MAX_MSG and n > 0:                       # a huge page text: cut the text, keep valid JSON
        obj = {**obj, "text": str(obj.get("text", ""))[:n], "cut": True}
        b = json.dumps(obj).encode()
        n //= 2
    if len(b) > MAX_MSG:
        b = json.dumps({"id": obj.get("id"), "ok": False, "error": "answer too large"}).encode()
    with lock:
        stream.write(struct.pack("<I", len(b)) + b)
        stream.flush()


def relay() -> int:
    origin = sys.argv[1] if len(sys.argv) > 1 else ""
    if origin != f"chrome-extension://{EXT_ID}/":
        return 2                                            # only Turtle's own extension (Chrome checks this too)
    if sys.platform == "win32":                             # bytes on stdio: the C runtime would turn \n into \r\n
        import msvcrt
        msvcrt.setmode(0, os.O_BINARY)
        msvcrt.setmode(1, os.O_BINARY)
    out = sys.stdout.buffer
    lock = threading.Lock()
    conn: list[socket.socket | None] = [None]

    def connect():
        if sys.platform == "win32":                         # the broker's private pipe (own.py HostLink.serve)
            import winpipe
            d = sock_path().parent
            return winpipe.connect((d / "host.pipe").read_text().strip(), int((d / "broker.pid").read_text().strip()))
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(str(sock_path()))
        except OSError:
            s.close()
            raise
        return s

    def broker_reader():
        while True:
            try:
                s = connect()
            except (OSError, ValueError):
                time.sleep(2)                               # the turtle is not running yet: try again
                continue
            try:                                            # prove this is Turtle's host (the broker's secret)
                s.sendall((json.dumps({"hello_secret": (sock_path().parent / "secret").read_text().strip()}) +
                           "\n").encode())
            except OSError:
                s.close()
                time.sleep(2)
                continue
            conn[0] = s
            buf = b""
            while True:
                try:
                    d = s.recv(65536)
                except OSError:
                    d = b""
                if not d:
                    break
                buf += d
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(m, dict) and m.get("cmd"):
                        write_msg(out, m, lock)
            conn[0] = None
            try:
                write_msg(out, {"cmd": "stop", "id": "broker-gone"}, lock)   # the turtle went away: let go
            except OSError:
                return
            time.sleep(1)
    threading.Thread(target=broker_reader, daemon=True).start()
    inp = sys.stdin.buffer
    while True:
        m = read_msg(inp)
        if m is None:
            return 0                                        # Chrome closed the port
        if "id" in m and conn[0] is not None:               # an answer to a broker command
            try:
                conn[0].sendall((json.dumps(m) + "\n").encode())
            except OSError:
                pass


def extension_home() -> Path:
    """Where the person loads the extension from: outside the app bundle (Chrome's folder picker cannot open an .app),
    in a folder tasks cannot write (~/Library is private to tasks; Linux: the data folder)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Coherent Turtle" / "Chrome extension"
    if sys.platform == "win32":                             # AppData\Local: closed to task turns (core/turtle/winturn.py)
        return local_appdata() / "Coherent Turtle" / "Chrome extension"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "coherent-turtle" / \
        "chrome-extension"


def local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


# Windows: Chrome and Edge find a host through these keys (default value = the manifest's path), per user (HKCU)
REG_KEYS = {"chrome": r"Software\Google\Chrome\NativeMessagingHosts", "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
            "chromium": r"Software\Chromium\NativeMessagingHosts"}


def install_windows(browsers: list[str]) -> dict:
    """The manifest in AppData\\Local (closed to task turns), the launcher host.cmd (Chrome and Edge start hosts through
    cmd.exe), and one registry key per browser under HKCU (no admin)."""
    import winreg
    d = local_appdata() / "Coherent Turtle" / "NativeMessagingHosts"
    d.mkdir(parents=True, exist_ok=True)
    man = {"name": NAME, "description": "Coherent Turtle: use your own browser", "path": str(HERE / "host.cmd"),
           "type": "stdio", "allowed_origins": [f"chrome-extension://{EXT_ID}/"]}
    p = d / f"{NAME}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(man, indent=1) + "\n")
    os.replace(tmp, p)
    keys = []
    for b in browsers:
        k = REG_KEYS[b] + "\\" + NAME
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, k, 0, winreg.KEY_SET_VALUE) as h:
            winreg.SetValueEx(h, "", 0, winreg.REG_SZ, str(p))
        keys.append("HKCU\\" + k)
    return {"manifest": str(p), "registry": keys}


def install_extension_copy() -> Path:
    """Copy the extension next to the app's support files (again after an update: same id, new code)."""
    import shutil
    dst = extension_home()
    tmp = dst.with_name(dst.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(HERE / "extension", tmp, symlinks=False)
    if dst.exists():
        shutil.rmtree(dst)
    os.replace(tmp, dst)
    return dst


def install(argv: list[str]) -> int:
    sys.path[:0] = [str(HERE.parents[1] / "core" / "turtle"), str(HERE.parents[1] / "lib")]
    import owner_seal
    if owner_seal.in_session():
        print("host install: the person's own shell or the app, never a task", file=sys.stderr)
        return 2
    browser = argv[argv.index("--browser") + 1] if "--browser" in argv else "chrome"
    if sys.platform == "win32" and "--dir" not in argv:
        ext = install_extension_copy()
        if browser not in REG_KEYS:
            print(f"host install: on Windows --browser is one of {', '.join(REG_KEYS)}", file=sys.stderr)
            return 2
        # Chrome is the person's usual choice; Edge is on every Windows PC: both keys unless one is named
        out = install_windows([browser] if "--browser" in argv else ["chrome", "edge"])
        print(json.dumps({"ok": True, **out, "extension_id": EXT_ID, "extension_folder": str(ext)}))
        return 0
    if "--dir" in argv:
        d = Path(argv[argv.index("--dir") + 1])
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / DIRS[browser] / "NativeMessagingHosts"
    else:
        d = Path.home() / ".config" / DIRS[browser].lower().replace("google/", "google-").replace(" ", "-") / \
            "NativeMessagingHosts"
    d.mkdir(parents=True, exist_ok=True)
    ext = install_extension_copy()
    launcher = HERE / "host"
    man = {"name": NAME, "description": "Coherent Turtle: use your own browser", "path": str(launcher),
           "type": "stdio", "allowed_origins": [f"chrome-extension://{EXT_ID}/"]}
    p = d / f"{NAME}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(man, indent=1) + "\n")
    os.replace(tmp, p)
    print(json.dumps({"ok": True, "manifest": str(p), "extension_id": EXT_ID, "extension_folder": str(ext)}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "install":
        sys.exit(install(sys.argv[2:]))
    sys.exit(relay())
