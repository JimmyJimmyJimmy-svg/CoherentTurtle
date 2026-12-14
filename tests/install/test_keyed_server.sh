#!/usr/bin/env bash
# tests/install/test_keyed_server.sh — a local model server started with an access key (Unsloth Studio, llama-server
# --api-key, vLLM --api-key). First real Mac run, 2026-12-13: the installer dead-ended at "needs a key", left the
# organism in normal mode, and still installed the service. Covers: the key asked for hidden on a terminal, or taken
# from --api-key-env; checked against the server; stored only in the organism's .env (mode 600, byte for byte) and
# named by key_env; never printed; re-runs reuse it; the owner's state (normal-mode organism, service file present)
# finished by one re-run; no service offered without a working model; a stub turtle turn whose agent calls the server
# with the key; the service waiting quietly while not in turtle mode; doctor's model-server line; no session on a pipe
# that is not installed. Runs on Linux; ORGANISM_PROC_BACKEND=darwin-emu runs the turtle parts on the macOS backend.
# test-timeout: 400
set -uo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d /tmp/seedling-keyed-test.XXXXXX)"
trap 'for p in $(cat "$T/pids" 2>/dev/null); do kill "$p" 2>/dev/null; done; rm -rf "$T"' EXIT
P=0; F=0
pass() { P=$((P+1)); printf '  ok   %s\n' "$*"; }
failt() { F=$((F+1)); printf '  FAIL %s\n' "$*"; }
has() { grep -qF -- "$2" <<<"$1"; }
ck() { if has "$1" "$2"; then pass "$3"; else failt "$3"; printf '%s\n' "$1" | tail -20 | sed 's/^/      | /'; fi; }
ck_not() { if has "$1" "$2"; then failt "$3"; printf '%s\n' "$1" | grep -F -- "$2" | head -3 | sed 's/^/      | /'; else pass "$3"; fi; }
BASHX="${MAC_TEST_BASH:-$(command -v bash)}"     # MAC_TEST_BASH=<bash 3.2>: the installer runs on macOS's /bin/bash
freeport() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }

# a key with characters a careless .env writer or shell would mangle ($ # = / + : ~ ! \)
KEY='sk-T3st_#a$b=c/d+e:f~g!h\i'
BAD='sk-wrong-key-123'
keyed_server() {  # -> port of a tools-ok llama.cpp-like server that wants $KEY
  local port; port="$(freeport)"
  FAKE_MODEL_KEY="$KEY" FAKE_KEY_LOG="$T/keylog" python3 -B "$KIT/tests/install/fake_openai_server.py" "$port" keyed llama.cpp \
    >/dev/null 2>&1 &
  echo $! >> "$T/pids"
  for _ in $(seq 50); do curl -s "http://127.0.0.1:$port/v1/models" >/dev/null 2>&1 && break; sleep 0.1; done
  printf '%s' "$port"
}

# --- PATH with real tools + stub apt/sudo, fake OpenCode package (as in test_install.sh)
TB="$T/bin"; mkdir -p "$TB"
for c in bash sh env jq python3 git curl flock setsid tar gzip awk sed grep cat cmp mktemp dirname basename readlink \
         mv cp rm mkdir chmod ln ls head tail tr cut sort uniq seq sleep date stat install sha256sum touch wc find id \
         timeout tee xargs printf kill ps hostname nproc crontab gpg ldd uname getent df du nohup; do
  p="$(command -v "$c" 2>/dev/null)" && [[ "$p" == /* ]] && ln -sf "$p" "$TB/$c"
done
printf '#!/bin/bash\necho "sudo $*" >> "%s/sudo.log"\n' "$T" > "$TB/sudo"; printf '#!/bin/bash\nexit 0\n' > "$TB/apt-get"
chmod +x "$TB/sudo" "$TB/apt-get"
mkdir -p "$T/pkg/package/bin"
printf '#!/bin/sh\necho 1.19.6\n' > "$T/pkg/package/bin/opencode"; chmod +x "$T/pkg/package/bin/opencode"
tar -czf "$T/oc.tgz" -C "$T/pkg" package
SRI="sha512-$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha512(open(sys.argv[1],"rb").read()).digest()).decode())' "$T/oc.tgz")"
{ echo "version 1.19.6"; for p in linux-x64 linux-x64-baseline linux-arm64 linux-x64-musl linux-arm64-musl linux-x64-baseline-musl; do
  echo "$p $SRI file://$T/oc.tgz"; done; } > "$T/good.lock"

inst() {  # inst HOME-dir args...  (clean environment, no terminal); extra env through IENV=(NAME=value ...)
  local h="$1"; shift; mkdir -p "$h"
  env -i HOME="$h" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="$T/good.lock" \
    INSTALL_TOOLCHECK_TIMEOUT=20 ${IENV[@]+"${IENV[@]}"} "$BASHX" "$KIT/install.sh" "$@" </dev/null 2>&1
}
IENV=()
envkey() { python3 -B "$KIT/lib/install/local_model.py" getenv "$1" "$2"; }

PORT="$(keyed_server)"; URL="http://127.0.0.1:$PORT/v1"

echo "unattended, no key: says what to do, switches nothing, offers no service"
H="$T/h1"; ORG="$H/org"
out="$(inst "$H" --yes --org "$ORG" --name k1 --binder "Keyed test." --endpoint "$URL" --service)"
ck "$out" "wants an access key (the server was started with one)" "keyed server recognised"
ck "$out" "--api-key-env MODEL_KEY" "the unattended way is named"
ck_not "$out" "custom endpoint" "no dead end to the 'custom' endpoint"
ck "$out" "not offered: the organism is not in turtle mode" "service not offered, with the reason"
[[ ! -e "$H/.config/systemd/user" ]] && pass "no service file written" || failt "service written for a normal-mode organism"
[[ "$(jq -r .run_mode "$ORG/.organism/organism.json")" != turtle ]] && pass "organism left in normal mode" || failt "turtle mode without a model"

echo "a keyed server found by looking (not named): unattended, the key is not sent to it"
: > "$T/keylog"
out="$(IENV=(MODEL_KEY="$KEY" SEEDLING_SCAN_PORTS="$PORT"); inst "$T/h0" --yes --org "$T/h0/org" --name k0 --binder "Scan." --api-key-env MODEL_KEY)"
ck "$out" "found by looking, not named, so no key is sent to it" "auto-found keyed server: no key sent unasked"
ck "$out" "--endpoint $URL --api-key-env MODEL_KEY" "says how to name it"
[[ "$(grep -c ' good ' "$T/keylog")" == 0 ]] && pass "the server never received the key" || failt "key sent: $(cat "$T/keylog")"

echo "interactive, --api-key-env, a keyed server found by looking: asks before sending; Enter = no"
: > "$T/keylog"
out="$(python3 - "$T" "$KIT" "$TB" "$PORT" "$KEY" "$BASHX" <<'PY'
import os, pty, sys, time, select
T, KIT, TB, port, key, bashx = sys.argv[1:7]
os.makedirs(f"{T}/h0b", exist_ok=True)
env = {"HOME": f"{T}/h0b", "SHELL": "/bin/bash", "PATH": TB, "LANG": "C.UTF-8", "TERM": "dumb", "MODEL_KEY": key,
       "SEEDLING_SCAN_PORTS": port, "SEEDLING_OPENCODE_LOCK": f"{T}/good.lock", "INSTALL_TOOLCHECK_TIMEOUT": "20"}
pid, fd = pty.fork()
if pid == 0:
    os.chdir(f"{T}/h0b")
    os.execve(bashx, ["bash", f"{KIT}/install.sh", "--org", f"{T}/h0b/org", "--name", "k0b", "--binder", "Ask.",
                      "--api-key-env", "MODEL_KEY", "--no-service", "--no-rc"], env)
out, buf, end = b"", b"", time.time() + 180
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.3)
    if not r:
        if buf.rstrip(b" ").endswith((b"]", b":")):
            os.write(fd, b"\n" if b"Send the key" in buf else b"y\n"); buf = b""
        continue
    try:
        d = os.read(fd, 4096)
    except OSError:
        break
    if not d:
        break
    out += d; buf += d
os.waitpid(pid, 0)
sys.stdout.write(out.decode("utf-8", "replace"))
PY
)"
ck "$out" "Send the key in \$MODEL_KEY to $URL" "asks before sending an exported key to a server found by looking"
[[ "$(grep -c ' good ' "$T/keylog")" == 0 ]] && pass "answered no: the server never received the key" || failt "key sent: $(cat "$T/keylog")"
ck_not "$out" "$KEY" "the key is not shown"

echo "--api-key-env with the wrong key: refused, nothing stored"
out="$(IENV=(MODEL_KEY="$BAD"); inst "$H" --yes --org "$ORG" --endpoint "$URL" --api-key-env MODEL_KEY)"
ck "$out" "refused the key from \$MODEL_KEY" "wrong key: the server refused it, said so"
[[ -z "$(envkey "$ORG" MODEL_KEY)" ]] && pass "wrong key not stored" || failt "wrong key stored"

echo "--api-key-env with the right key: the owner's state finished by one re-run"
# the owner's Mac: the service was installed while the organism was in normal mode
oid="$(python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import slot; from pathlib import Path
print(slot.org_id(Path(sys.argv[2])))' "$KIT/core/turtle" "$ORG")"; U="$H/.config/systemd/user/organism-turtle-$oid.service"
mkdir -p "$(dirname "$U")"; python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import service; from pathlib import Path
print(service.unit_text(Path(sys.argv[2])))' "$KIT/core/turtle" "$ORG" > "$U"
out="$(IENV=(MODEL_KEY="$KEY"); inst "$H" --yes --org "$ORG" --endpoint "$URL" --api-key-env MODEL_KEY)"
[[ "$(jq -r .id "$ORG/.organism/organism.json")" == "$oid" ]] && pass "turtle mode keeps the organism's id (the installed service's name)" \
  || failt "id changed: $(jq -r .id "$ORG/.organism/organism.json") vs $oid"
[[ "$(ls "$(dirname "$U")")" == "$(basename "$U")" ]] && pass "no second service written" || failt "service files: $(ls "$(dirname "$U")")"
ck "$out" "the model server accepted the key from \$MODEL_KEY" "key accepted"
ck "$out" "tool calling works" "tool-call check ran with the key"
ck "$out" "key stored in $ORG/.env as MODEL_KEY (mode 600)" "key stored"
ck "$out" "turtle: on" "turtle mode switched on"
ck "$out" "the turtle service is installed (organism-turtle-$oid.service) but not loaded: installing it again" \
   "service already installed: re-installed now that the organism is ready"
ck_not "$out" "$KEY" "the key never appears in the installer's output"
[[ "$(envkey "$ORG" MODEL_KEY)" == "$KEY" ]] && pass ".env holds the key byte for byte" || failt ".env value differs"
[[ "$(stat -c %a "$ORG/.env")" == 600 ]] && pass ".env mode 600" || failt ".env mode $(stat -c %a "$ORG/.env")"
e="$ORG/.organism/open_endpoints.json"
[[ "$(jq -r .default "$e")" == llamacpp && "$(jq -r .endpoints.llamacpp.key_env "$e")" == MODEL_KEY \
   && "$(jq -r .endpoints.llamacpp.base_url "$e")" == "$URL" ]] && pass "endpoint written with key_env MODEL_KEY" || failt "endpoint: $(cat "$e")"
! grep -qF "$KEY" "$e" && pass "the key is not in the endpoints file" || failt "key in open_endpoints.json"
! grep -rqF "$KEY" "$ORG/logs" "$ORG/.organism" 2>/dev/null && pass "the key is in no log and no .organism file" || failt "key leaked into logs/.organism"
for loader in "bash -c 'source $KIT/lib/common.sh; ORGANISM_ROOT=$ORG load_env; printf %s \"\$MODEL_KEY\"'" \
              "python3 -B -c 'import sys,os; sys.path.insert(0,\"$KIT/lib\"); os.environ[\"ORGANISM_ROOT\"]=\"$ORG\"; import organism_common as oc; oc.load_env(); print(os.environ[\"MODEL_KEY\"], end=\"\")'"; do
  v="$(env -i PATH="$TB" ORGANISM_ROOT="$ORG" bash -c "$loader" 2>/dev/null)"
  [[ "$v" == "$KEY" ]] && pass "loader reads the key back unchanged: ${loader%% *}" || failt "loader ${loader%% *} read a different value"
done
r="$(python3 -B "$KIT/lib/pipes/open_config.py" "" "" "$ORG")"
[[ "$(sed -n 1p <<<"$r")" == MODEL_KEY ]] && has "$r" '"apiKey":"{env:MODEL_KEY}"' && ! has "$r" "$KEY" \
  && pass "OpenCode config names the key by variable, not value" || failt "open_config: $(head -c 300 <<<"$r")"
d="$(cd "$ORG" && env -i HOME="$H" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG" "$KIT/bin/organism" doctor 2>&1)"
ck "$d" "model server 'llamacpp' answers at $URL (with its key, MODEL_KEY)" "doctor: the model server answers with its key"

echo "running it again: the stored key is reused, nothing asked, nothing changed"
cp "$ORG/.env" "$T/env.before"
out="$(inst "$H" --yes --org "$ORG" --endpoint "$URL")"
ck "$out" "using the key already in $ORG/.env (MODEL_KEY)" "stored key reused"
ck "$out" "nothing to change" "nothing changed"
cmp -s "$T/env.before" "$ORG/.env" && pass ".env unchanged" || failt ".env changed on re-run"

echo "a keyed server on a usual port is found without --endpoint (API-style 401), the key goes to no other port"
python3 -B - "$KIT" "$PORT" <<'PY' && pass "API-style 401 on a usual port is listed; key sent only to the named server" || failt "scan of keyed servers"
import json, os, sys
sys.path.insert(0, sys.argv[1] + "/lib/install")
import local_model as lm
port = int(sys.argv[2])
lm.COMMON_PORTS = [port]
os.environ.pop("SEEDLING_MODEL_KEY", None)
found = [s for s in lm.scan([]) if s["base_url"].endswith(f":{port}/v1")]
assert found and found[0]["needs_key"], found
os.environ["SEEDLING_MODEL_KEY"] = "x" * 12
seen = []
lm.listening_ports = lambda: seen.append("ports looked at") or []
lm.scan([])            # with a key and no --url: no port is probed at all
assert not seen
PY

echo "interactive: the key typed hidden on a terminal"
H2="$T/h2"; ORG2="$H2/org"
out="$(python3 - "$T" "$KIT" "$TB" "$URL" "$KEY" "$BAD" "$BASHX" <<'PY'
import os, pty, sys, time, select
T, KIT, TB, url, key, bad, bashx = sys.argv[1:8]
os.makedirs(f"{T}/h2", exist_ok=True)
answers = {b"Key for": [bad, key]}
env = {"HOME": f"{T}/h2", "SHELL": "/bin/bash", "PATH": TB, "LANG": "C.UTF-8", "TERM": "dumb",
       "SEEDLING_OPENCODE_LOCK": f"{T}/good.lock", "INSTALL_TOOLCHECK_TIMEOUT": "20"}
pid, fd = pty.fork()
if pid == 0:
    os.chdir(f"{T}/h2")
    os.execve(bashx, ["bash", f"{KIT}/install.sh", "--org", f"{T}/h2/org", "--name", "k2", "--binder", "Keyed.",
                            "--endpoint", url, "--no-service", "--no-rc"], env)
out, buf, end = b"", b"", time.time() + 180
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.3)
    if not r:
        if buf.rstrip(b" ").endswith((b"]", b":")):
            if b"Key for" in buf and answers[b"Key for"]:
                os.write(fd, (answers[b"Key for"].pop(0) + "\n").encode())
            else:
                os.write(fd, b"y\n")
            buf = b""
        continue
    try:
        d = os.read(fd, 4096)
    except OSError:
        break
    if not d:
        break
    out += d; buf += d
os.waitpid(pid, 0)
sys.stdout.write(out.decode("utf-8", "replace"))
PY
)"
ck "$out" "typing is hidden" "asked for the key, hidden"
ck "$out" "the model server refused that key" "a wrong key typed: refused, asked again"
ck "$out" "the model server accepted the key" "the right key accepted"
ck_not "$out" "$KEY" "the typed key is not echoed or printed"
ck_not "$out" "$BAD" "the wrong key is not echoed either"
[[ "$(envkey "$ORG2" LLAMACPP_API_KEY)" == "$KEY" ]] && pass "stored as LLAMACPP_API_KEY (named after the endpoint)" || failt "interactive key not stored"
[[ "$(jq -r .endpoints.llamacpp.key_env "$ORG2/.organism/open_endpoints.json")" == LLAMACPP_API_KEY ]] && pass "key_env set" || failt "key_env"
ck "$out" "FIRST: this terminal does not know the organism command yet" "PATH: the first next step says how this terminal finds organism"

echo "the turtle asks the server with the key; a stub turn whose agent calls the server"
S="$KIT/tests/runtime/stub_bin"
tenv=(env -i HOME="$H" PATH="$S:$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$ORG" OPENCODE_BIN="$S/opencode" STUB_CALL_SERVER=1
  ORGANISM_TURTLE_HARNESS_NAMES==stub_agent ORGANISM_TURTLE_TEST=1 ORGANISM_MIN_FREE_MB=1 ORGANISM_MACHINE_DIR="$H/machine"
  ORGANISM_TURTLE_SCOPE=0 ${ORGANISM_PROC_BACKEND:+ORGANISM_PROC_BACKEND=$ORGANISM_PROC_BACKEND})
em() { (cd "$KIT/core/turtle" && "${tenv[@]}" python3 -B -c 'import sys, turtle; from pathlib import Path
r = Path(sys.argv[1]); print(turtle.ensure_model(r, "open", turtle.env_values(r), {"model_start_timeout": 5}))' "$ORG"); }
r="$(em)"; [[ "$r" == None ]] && pass "ensure_model: the keyed server answers (key sent)" || failt "ensure_model: $r"
python3 -B "$KIT/lib/install/local_model.py" setenv "$ORG" MODEL_KEY "$BAD"
r="$(em)"; has "$r" "refused the key in .env (MODEL_KEY)" && pass "wrong key: 'refused the key', not 'not answering'" || failt "ensure_model wrong key: $r"
ck_not "$r" "$BAD" "the message does not show the key"
python3 -B "$KIT/lib/install/local_model.py" setenv "$ORG" MODEL_KEY ""
r="$(em)"; has "$r" "MODEL_KEY is not set in .env" && pass "missing key: says which variable" || failt "ensure_model no key: $r"
d="$(cd "$ORG" && env -i HOME="$H" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG" "$KIT/bin/organism" doctor 2>&1)"
ck "$d" "FAIL  model server 'llamacpp' needs its key in .env (MODEL_KEY)" "doctor: missing key is a FAIL with the fix"
SEEDLING_MODEL_KEY="$KEY" python3 -B "$KIT/lib/install/local_model.py" setkey "$ORG" MODEL_KEY
(cd "$ORG" && "${tenv[@]}" organism turtle set idle_max_sec 1 >/dev/null && "${tenv[@]}" organism turtle urgent "Write hello." >/dev/null)
: > "$T/keylog"
(cd "$ORG" && timeout 90 "${tenv[@]}" organism turtle run > "$T/loop.log" 2>&1)
if grep -q '"outcome": *"ok"' "$ORG/logs/turns.jsonl" 2>/dev/null; then pass "stub turn on the keyed server: ok"
else failt "no ok turn"; tail -15 "$T/loop.log" | sed 's/^/      | /'; tail -2 "$ORG/logs/turns.jsonl" 2>/dev/null | cut -c1-400 | sed 's/^/      | /'; fi
# only the toolkit's own clients count (another installer scanning ports on this box sends key-less requests too)
[[ "$(grep -c 'GET /v1/models good organism-model-probe$' "$T/keylog")" -ge 1 ]] && pass "the turtle's probe sent the key" \
  || failt "probe: $(sort "$T/keylog" | uniq -c | tr '\n' ';')"
[[ "$(grep -c 'GET /v1/models good stub-agent$' "$T/keylog")" -ge 1 ]] && pass "the agent in the turn called the server with the key" \
  || failt "agent never called the server: $(sort "$T/keylog" | uniq -c | tr '\n' ';')"
[[ "$(grep -cE 'bad (organism-model-probe|stub-agent)$' "$T/keylog")" == 0 ]] && pass "no request from the toolkit without the key" \
  || failt "server log: $(sort "$T/keylog" | uniq -c | tr '\n' ';')"
! grep -rqF "$KEY" "$ORG/logs" "$ORG/.organism" 2>/dev/null && pass "the key is in no log after a turn" || failt "key in logs after turn"

echo "service started for a normal-mode organism: waits, starts nothing, becomes the loop once turtle mode is on"
H3="$T/h3"; ORG3="$H3/org"; mkdir -p "$H3"
(cd "$H3" && env -i HOME="$H3" PATH="$KIT/bin:$TB" LANG=C.UTF-8 "$KIT/bin/organism" init "$ORG3" --name k3 --binder "Idle." >/dev/null 2>&1)
python3 -B "$KIT/lib/install/local_model.py" write "$ORG3" llamacpp "$URL" qwen-test-4b 32768 MODEL_KEY >/dev/null
SEEDLING_MODEL_KEY="$KEY" python3 -B "$KIT/lib/install/local_model.py" setkey "$ORG3" MODEL_KEY
senv=(env -i HOME="$H3" PATH="$S:$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$ORG3" OPENCODE_BIN="$S/opencode"
  ORGANISM_TURTLE_SERVICE=1 ORGANISM_TURTLE_IDLE_SEC=0.5 ORGANISM_TURTLE_HARNESS_NAMES==stub_agent ORGANISM_TURTLE_TEST=1
  ORGANISM_MIN_FREE_MB=1 ORGANISM_MACHINE_DIR="$H3/machine" ORGANISM_TURTLE_SCOPE=0
  ${ORGANISM_PROC_BACKEND:+ORGANISM_PROC_BACKEND=$ORGANISM_PROC_BACKEND})
(cd "$ORG3" && exec "${senv[@]}" organism turtle run > "$T/idle.log" 2>&1) & IP=$!; echo $IP >> "$T/pids"
sleep 3
if kill -0 "$IP" 2>/dev/null; then pass "service loop on a normal-mode organism keeps running (no restart storm)"; else failt "it exited: $(cat "$T/idle.log")"; fi
ck "$(cat "$T/idle.log")" "not in turtle mode, so the service starts nothing and waits" "it says why it waits and how to finish"
[[ "$(grep -c 'not in turtle mode' "$T/idle.log")" == 1 ]] && pass "one log line, not one per check" || failt "log lines: $(grep -c 'not in turtle mode' "$T/idle.log")"
[[ ! -s "$ORG3/logs/turns.jsonl" ]] && pass "no turn started while waiting" || failt "a turn ran in normal mode"
(cd "$ORG3" && env -i HOME="$H3" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG3" "$KIT/bin/organism" turtle on --local >/dev/null 2>&1)
for _ in $(seq 40); do [[ -f "$ORG3/.organism/turtle/status.json" ]] && break; sleep 0.25; done
ck "$(cat "$T/idle.log")" "turtle mode is on: starting the loop" "turtle mode switched on: the waiting service becomes the loop"
[[ -f "$ORG3/.organism/turtle/status.json" ]] && pass "the loop is running (status written)" || failt "no loop status"
kill -TERM "$IP" 2>/dev/null; wait "$IP" 2>/dev/null
grep -q '"pid"' "$ORG3/.organism/turtle/status.json" && [[ "$(jq -r .pid "$ORG3/.organism/turtle/status.json")" == "$IP" ]] \
  && pass "the loop kept the service's process (re-exec, not a second process)" || failt "loop pid $(jq -r .pid "$ORG3/.organism/turtle/status.json") vs $IP"
out="$(cd "$ORG3" && env -i HOME="$H3" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG3" "$KIT/bin/organism" turtle off >/dev/null 2>&1;
       cd "$ORG3" && env -i HOME="$H3" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG3" "$KIT/bin/organism" turtle run 2>&1)"; rc=$?
[[ $rc == 2 ]] && has "$out" "not in turtle mode (organism turtle on)" && pass "in a terminal (not a service) it still refuses at once" || failt "terminal run: rc=$rc $out"

echo "no session on a pipe that is not installed"
r="$(cd "$KIT/core/turtle" && env -i PATH="$TB" python3 -B -c 'import turtle
print(turtle.pipe_missing("claude", {}), turtle.pipe_missing("open", {"OPENCODE_BIN": "/bin/sh"}), turtle.pipe_missing("codex", {"CODEX_BIN": "/nope/codex"}))')"
[[ "$r" == "claude None /nope/codex" ]] && pass "pipe_missing: claude absent, OPENCODE_BIN found, CODEX_BIN path missing" || failt "pipe_missing: $r"
H4="$T/h4"; ORG4="$H4/org"; mkdir -p "$H4"
(cd "$H4" && env -i HOME="$H4" PATH="$KIT/bin:$TB" LANG=C.UTF-8 "$KIT/bin/organism" init "$ORG4" --name k4 --binder "Claude." >/dev/null 2>&1)
(cd "$ORG4" && env -i HOME="$H4" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG4" "$KIT/bin/organism" turtle on >/dev/null 2>&1)
penv=(env -i HOME="$H4" PATH="$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$ORG4" ORGANISM_TURTLE_TEST=1 ORGANISM_MIN_FREE_MB=1
  ORGANISM_MACHINE_DIR="$H4/machine" ORGANISM_TURTLE_SCOPE=0 ${ORGANISM_PROC_BACKEND:+ORGANISM_PROC_BACKEND=$ORGANISM_PROC_BACKEND})
(cd "$ORG4" && "${penv[@]}" organism turtle set idle_max_sec 1 >/dev/null && "${penv[@]}" organism turtle urgent "Hello." >/dev/null)
(cd "$ORG4" && timeout 20 "${penv[@]}" organism turtle run > "$T/claude.log" 2>&1)
[[ ! -s "$ORG4/logs/turns.jsonl" ]] && pass "turtle mode on the claude pipe without claude installed: no turn started" || failt "a turn started: $(tail -1 "$ORG4/logs/turns.jsonl" | cut -c1-300)"
ck "$(cat "$H4"/.local/state/organism/*/turtle/notices.jsonl 2>/dev/null)" "is not installed on this machine: no session started" "notice says the program is missing"

echo "the failover switch counts: ORGANISM_PIPE_OVERRIDE=open on a claude organism is not 'claude missing'"
r="$(cd "$KIT/core/turtle" && env -i HOME="$H4" PATH="$TB" ORGANISM_PIPE_OVERRIDE=open python3 -B -c 'import sys, turtle
from pathlib import Path; print(turtle.member_facts(Path(sys.argv[1]), "root")["pipe"])' "$ORG4")"
[[ "$r" == open ]] && pass "member_facts resolves the override as water.sh does" || failt "pipe with override: $r"

echo "the waiting service never fights a loop started outside it (no exit, no restart storm)"
H5="$T/h5"; ORG5="$H5/org"; mkdir -p "$H5"
(cd "$H5" && env -i HOME="$H5" PATH="$KIT/bin:$TB" LANG=C.UTF-8 "$KIT/bin/organism" init "$ORG5" --name k5 --binder "Race." >/dev/null 2>&1)
python3 -B "$KIT/lib/install/local_model.py" write "$ORG5" llamacpp "$URL" qwen-test-4b 32768 MODEL_KEY >/dev/null
SEEDLING_MODEL_KEY="$KEY" python3 -B "$KIT/lib/install/local_model.py" setkey "$ORG5" MODEL_KEY
(cd "$ORG5" && env -i HOME="$H5" PATH="$KIT/bin:$TB" ORGANISM_ROOT="$ORG5" "$KIT/bin/organism" turtle on --local >/dev/null 2>&1)
b5=(env -i HOME="$H5" PATH="$S:$KIT/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$ORG5" OPENCODE_BIN="$S/opencode"
  ORGANISM_TURTLE_HARNESS_NAMES==stub_agent ORGANISM_TURTLE_TEST=1 ORGANISM_MIN_FREE_MB=1 ORGANISM_MACHINE_DIR="$H5/machine"
  ORGANISM_TURTLE_SCOPE=0 ${ORGANISM_PROC_BACKEND:+ORGANISM_PROC_BACKEND=$ORGANISM_PROC_BACKEND})
(cd "$ORG5" && exec "${b5[@]}" organism turtle run > "$T/outside.log" 2>&1) & OP=$!; echo $OP >> "$T/pids"
for _ in $(seq 40); do [[ -f "$ORG5/.organism/turtle/status.json" ]] && break; sleep 0.25; done
(cd "$ORG5" && exec "${b5[@]}" ORGANISM_TURTLE_SERVICE=1 ORGANISM_TURTLE_IDLE_SEC=0.5 organism turtle run > "$T/svc.log" 2>&1) & SP=$!
echo $SP >> "$T/pids"; sleep 3
kill -0 "$SP" 2>/dev/null && pass "service with the lock taken keeps waiting (does not exit 3)" || failt "service exited: $(cat "$T/svc.log")"
ck "$(cat "$T/svc.log")" "a loop started outside the service is running" "it says what it waits for"
kill -TERM "$OP" 2>/dev/null; wait "$OP" 2>/dev/null
for _ in $(seq 40); do grep -q "starting the loop" "$T/svc.log" && break; sleep 0.25; done
ck "$(cat "$T/svc.log")" "turtle mode is on: starting the loop" "the service takes over when the outside loop stops"
kill -TERM "$SP" 2>/dev/null; wait "$SP" 2>/dev/null

echo "organism ids: new organisms get their own id, even at the path of a moved one"
H6="$T/h6"; mkdir -p "$H6"; i6=(env -i HOME="$H6" PATH="$KIT/bin:$TB" LANG=C.UTF-8)
(cd "$H6" && "${i6[@]}" "$KIT/bin/organism" init "$H6/org" --name a --binder "A." >/dev/null 2>&1)
id1="$(jq -r .id "$H6/org/.organism/organism.json")"; mv "$H6/org" "$H6/org-old"
(cd "$H6" && "${i6[@]}" "$KIT/bin/organism" init "$H6/org" --name b --binder "B." >/dev/null 2>&1)
id2="$(jq -r .id "$H6/org/.organism/organism.json")"
[[ -n "$id1" && "$id1" != null && "$id1" != "$id2" ]] && pass "init records a random id; a new organism at the old path differs" || failt "ids $id1 / $id2"
jq 'del(.id)' "$H6/org/.organism/organism.json" > "$H6/o.json" && mv "$H6/o.json" "$H6/org/.organism/organism.json"
(cd "$H6/org" && "${i6[@]}" ORGANISM_ROOT="$H6/org" "$KIT/bin/organism" turtle on >/dev/null 2>&1)
id3="$(jq -r .id "$H6/org/.organism/organism.json")"
hash="$(python3 -c 'import hashlib,sys,os; print(hashlib.sha256(os.path.realpath(sys.argv[1]).encode()).hexdigest()[:12])' "$H6/org")"
[[ -n "$id3" && "$id3" != null && "$id3" != "$hash" ]] && pass "an id-less organism with no service gets a random id, not its path hash" || failt "id3 $id3 (hash $hash)"

echo "test_keyed_server: $P passed, $F failed"
((F == 0))
