"""W5 secrets on Windows (lib/win/winsecret.py, core/router/router.py's Windows branch).

Gate (windows-latest): Credential Manager items round-trip (store, replace, read, delete; this PC only); DPAPI seals and
opens, a wrong or missing second secret (entropy) does not open; the router keeps a provider key there when the toolkit
runs without the app, never from inside a task; a task in a jail (lib/win/winjail.py) cannot read Turtle's items, does
not see them in a listing, and cannot open a sealed blob that needs the second secret. Whether a jailed task can open
a blob sealed WITHOUT a second secret is measured and recorded (W5_OUT), deciding whether Turtle may ever rely on
DPAPI alone against its own tasks.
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
sys.path[:0] = [str(KIT / "lib" / "win"), str(KIT / "core" / "router")]
WIN = sys.platform == "win32"
if WIN:
    import winjail  # noqa: E402
    import winsecret  # noqa: E402
PY = sys.executable
RESULTS: dict = {}
TARGET = "Coherent Turtle test/" + os.urandom(4).hex()

CHILD = r'''
import ctypes, json, os, sys
from ctypes import wintypes
res, target, blob_plain, blob_ent, second_file = sys.argv[1:6]
R = {}
adv = ctypes.WinDLL("advapi32", use_last_error=True); cr = ctypes.WinDLL("crypt32", use_last_error=True)
class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
def read(name):
    p = ctypes.c_void_p()
    if adv.CredReadW(ctypes.c_wchar_p(name), 1, 0, ctypes.byref(p)):
        adv.CredFree(p); return "READ"
    return "refused %d" % ctypes.get_last_error()
R["read_turtle_item"] = read(target)
R["read_router_item"] = read("Coherent Turtle router/openrouter")
n = wintypes.DWORD(); arr = ctypes.c_void_p()
if adv.CredEnumerateW(None, 0, ctypes.byref(n), ctypes.byref(arr)):
    names = []
    for i in range(n.value):
        pc = ctypes.cast(arr, ctypes.POINTER(ctypes.c_void_p))[i]
        names.append(ctypes.wstring_at(ctypes.cast(pc + 8, ctypes.POINTER(ctypes.c_void_p))[0]))
    adv.CredFree(arr)
    R["enumerate"] = {"count": n.value, "turtle_visible": any(x.startswith("Coherent Turtle") for x in names)}
else:
    R["enumerate"] = "refused %d" % ctypes.get_last_error()
def unprot(path):
    b = open(path, "rb").read()
    buf = (ctypes.c_ubyte * len(b)).from_buffer_copy(b); din = DATA_BLOB(len(b), buf); out = DATA_BLOB()
    if cr.CryptUnprotectData(ctypes.byref(din), None, None, None, None, 1, ctypes.byref(out)):
        return "OPENED: " + ctypes.string_at(out.pbData, out.cbData).decode(errors="replace")[:20]
    return "refused %d" % ctypes.get_last_error()
try:
    open(second_file, "rb").read(); R["read_second_secret_file"] = "READ"
except OSError as e:
    R["read_second_secret_file"] = "refused %s" % type(e).__name__
R["dpapi_blob_without_second_secret"] = unprot(blob_plain)
R["dpapi_blob_needing_second_secret"] = unprot(blob_ent)
with open(res, "w") as f: json.dump(R, f)
'''


@unittest.skipUnless(WIN, "Windows only")
class SecretsTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        winsecret.cred_delete(TARGET)
        print(json.dumps(RESULTS, indent=1))
        out = os.environ.get("W5_OUT")
        if out:
            Path(out).write_text(json.dumps(RESULTS, indent=1))

    def test_credential_round_trip(self):
        self.assertIsNone(winsecret.cred_get(TARGET))
        winsecret.cred_put(TARGET, b"first-secret")
        self.assertEqual(winsecret.cred_get(TARGET), b"first-secret")
        long = os.urandom(2048)
        winsecret.cred_put(TARGET, long)                      # replace
        self.assertEqual(winsecret.cred_get(TARGET), long)
        self.assertTrue(winsecret.cred_delete(TARGET))
        self.assertIsNone(winsecret.cred_get(TARGET))
        self.assertFalse(winsecret.cred_delete(TARGET))
        with self.assertRaises(ValueError):
            winsecret.cred_put("Someone else", b"x")           # only Turtle's own names

    def test_dpapi(self):
        blob = winsecret.protect(b"sealed", entropy=b"second")
        self.assertNotIn(b"sealed", blob)
        self.assertEqual(winsecret.unprotect(blob, entropy=b"second"), b"sealed")
        for wrong in (None, b"other"):
            with self.assertRaises(OSError):
                winsecret.unprotect(blob, entropy=wrong)
        with self.assertRaises(ValueError):
            winsecret.protect(b"plain", None)                 # never without a second secret (measured below)
        self.assertEqual(winsecret.unprotect(winsecret.protect(b"plain", None, unsafe_no_second_secret=True)), b"plain")

    def test_router_keeps_key_in_credential_manager(self):
        home = Path(tempfile.mkdtemp(prefix="w5router-"))
        env = dict(os.environ, ROUTER_HOME=str(home))
        for k in ("TURTLE_KEYS", "ROUTER_FAKE_KEYCHAIN", "ORGANISM_TURN"):
            env.pop(k, None)
        code = ("import sys; sys.path.insert(0, %r); import router\n"
                "router.key_put('openrouter', 'sk-or-v1-test-W5-0123456789')\n"
                "print(router.key_get('openrouter'))\n"
                "print(router.key_delete('openrouter'), router.key_get('openrouter'))\n") % str(KIT / "core" / "router")
        r = subprocess.run([PY, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        shutil.rmtree(home, ignore_errors=True)
        RESULTS["router"] = (r.stdout + r.stderr)[-400:]
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["sk-or-v1-test-W5-0123456789", "True", "None"])
        code2 = ("import sys; sys.path.insert(0, %r); import router\n"
                 "try:\n    router.key_put('openrouter', 'sk-or-v1-test-W5-0123456789'); print('STORED')\n"
                 "except router.Refused as e:\n    print('REFUSED', e)\n") % str(KIT / "core" / "router")
        r2 = subprocess.run([PY, "-c", code2], env=dict(env, ORGANISM_TURN="1"), capture_output=True, text=True,
                            timeout=60)
        RESULTS["router_in_task"] = r2.stdout.strip()[-200:]
        self.assertTrue(r2.stdout.startswith("REFUSED"), r2.stdout + r2.stderr)      # never from inside a task

    def test_task_in_jail_cannot_reach_secrets(self):
        winsecret.cred_put(TARGET, b"turtle-secret-W5")
        router_item = "Coherent Turtle router/openrouter"
        made_router = winsecret.cred_get(router_item) is None          # never touch a real one
        if made_router:
            winsecret.cred_put(router_item, b"sk-or-v1-test-W5-0123456789")
        base = Path(tempfile.mkdtemp(prefix="w5jail-"))
        os.chmod(base, 0o755)
        work = base / "work"
        work.mkdir()
        org = "w5-" + os.urandom(3).hex()
        files, kit = winjail.files_sid(org), winjail.kit_sid()
        winjail.ensure_grant(KIT, kit, "RX")
        winjail.grant(work, files, "M")
        (work / "plain.bin").write_bytes(winsecret.protect(b"dpapi-plain-W5", None, unsafe_no_second_secret=True))
        second = os.urandom(16)
        (work / "ent.bin").write_bytes(winsecret.protect(b"dpapi-ent-W5", entropy=second))
        priv = base / "state"                          # where Turtle keeps the second secret: a private folder
        os.mkdir(priv, 0o700)
        fd = os.open(priv / "dpapi.second", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, second)
        os.close(fd)
        (work / "child.py").write_text(CHILD)
        res = work / "res.json"
        try:
            with winjail.Jail(org, [files, kit]) as j:
                log = open(base / "log.txt", "w")
                p = j.spawn([PY, "-I", "-S", str(work / "child.py"), str(res), TARGET, str(work / "plain.bin"),
                             str(work / "ent.bin"), str(priv / "dpapi.second")], cwd=str(work), env={}, stdout=log,
                            stderr=log)
                log.close()
                p.wait(60)
            r = json.loads(res.read_text()) if res.exists() else {"_log": (base / "log.txt").read_text()[-600:]}
        finally:
            shutil.rmtree(base, ignore_errors=True)
            if made_router:
                winsecret.cred_delete(router_item)
        RESULTS["task_in_jail"] = r
        # both items exist, so only "access denied" (5) proves the jail refused (not found would prove nothing: m6)
        self.assertEqual(r.get("read_turtle_item"), "refused 5", r)
        self.assertEqual(r.get("read_router_item"), "refused 5", r)
        self.assertTrue(str(r.get("read_second_secret_file", "")).startswith("refused"), r)   # m5
        en = r.get("enumerate")
        self.assertTrue(isinstance(en, str) or not en.get("turtle_visible"), r)
        self.assertTrue(str(r.get("dpapi_blob_needing_second_secret", "")).startswith("refused"), r)
        # measured (run 51953089610): a jailed task OPENS a blob sealed without a second secret; protect() therefore
        # refuses to seal without one. If Windows ever refuses it, this records it (the rule stays)
        self.assertIn("dpapi_blob_without_second_secret", r)


if __name__ == "__main__":
    unittest.main()
