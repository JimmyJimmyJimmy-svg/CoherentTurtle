"""Measurement (not a gate): can ONE Windows Firewall rule, made once with admin at install, cut a task turn's network
while the person's own programs keep theirs? (owner 2026-12-26: "next working build gets admin prompt" so safe mode and
the own browser work on Windows as on the Mac: a network-locked turn reaches only this PC.)

For each variant an outbound BLOCK rule is added (New-NetFirewallRule, -LocalUser = an SDDL naming a SID that only
turn tokens carry), a probe runs confined exactly as a turn (winturn.probe_in_turn_jail, test_win_turn's setup) and
tries the internet by address and by name and a listener on 127.0.0.1; the test process (the person) tries the same.
Variants: no rule (control), TURNS_SID (every turn: a RESTRICTING SID in the turn token), the organism's turn SID.
The rule is removed afterwards. Results: printed and written to $NETLOCK_OUT (json). Needs an elevated runner.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_win_turn as T  # noqa: E402

RULE = "Coherent Turtle net-lock measurement"
TARGETS = [["1.1.1.1", 443], ["github.com", 443]]


def ps(cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                          text=True, timeout=120)


def person_connect(host, port) -> str:
    try:
        socket.create_connection((host, port), timeout=6).close()
        return "CONNECTED"
    except OSError as e:
        return "refused %s" % (getattr(e, "winerror", None) or e.errno or e)


@unittest.skipUnless(T.WIN, "Windows only")
class NetLock(T.KeysOutOfReach):
    def test_measure(self):
        import winjail
        self.oid = "nl-" + os.urandom(3).hex()
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        lport = srv.getsockname()[1]
        threading.Thread(target=lambda: [srv.accept()[0].close() for _ in range(64)], daemon=True).start()
        spec = {"net_connect": TARGETS + [["127.0.0.1", lport]], "dns": ["github.com"]}
        variants = [("no rule", None), ("TURNS_SID", winjail.turns_sid()),
                    ("organism turn SID", winjail.turn_sid(self.oid))]
        out = {"profiles": ps("Get-NetFirewallProfile | Select Name,Enabled,DefaultOutboundAction | ConvertTo-Json").stdout,
               "variants": {}}
        for name, sid in variants:
            ps(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue")
            made = None
            if sid:
                r = ps(f"New-NetFirewallRule -DisplayName '{RULE}' -Direction Outbound -Action Block "
                       f"-LocalUser 'D:(A;;CC;;;{sid})' | Out-Null; 'ok'")
                made = (r.stdout + r.stderr).strip()[-400:]
            try:
                res = self.probe(dict(spec), [])
                out["variants"][name] = {"rule": made, "turn": {"net": res.get("net_connect"), "dns": res.get("dns")},
                                         "person": {f"{h}:{p}": person_connect(h, p) for h, p in TARGETS}}
            except AssertionError as e:
                out["variants"][name] = {"rule": made, "error": str(e)[-600:]}
            finally:
                ps(f"Remove-NetFirewallRule -DisplayName '{RULE}' -ErrorAction SilentlyContinue")
        srv.close()
        text = json.dumps(out, indent=1)
        print("\nNET-LOCK MEASUREMENT\n" + text, file=sys.stderr)
        if os.environ.get("NETLOCK_OUT"):
            Path(os.environ["NETLOCK_OUT"]).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "NetLock.test_measure", "-v"])   # not the inherited gate tests
