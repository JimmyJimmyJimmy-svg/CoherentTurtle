#!/usr/bin/env bash
# tests/install/test_install.sh — install.sh without network or root: stub package manager and sudo, a fake OpenCode
# package with its own lock line, fake OpenAI-compatible servers, a throwaway HOME. Real distributions: see
# tests/install/README.md (chroot runs).
# test-timeout: 300
set -uo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d /tmp/seedling-install-test.XXXXXX)"
trap 'for p in $(cat "$T/pids" 2>/dev/null); do kill "$p" 2>/dev/null; done; rm -rf "$T"' EXIT
P=0; F=0
pass() { P=$((P+1)); printf '  ok   %s\n' "$*"; }
failt() { F=$((F+1)); printf '  FAIL %s\n' "$*"; }
has() { grep -qF -- "$2" <<<"$1"; }
ck() { if has "$1" "$2"; then pass "$3"; else failt "$3"; printf '%s\n' "$1" | tail -15 | sed 's/^/      | /'; fi; }
ck_not() { if has "$1" "$2"; then failt "$3"; else pass "$3"; fi; }
freeport() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
server() {  # server MODE KIND -> port
  local port; port="$(freeport)"
  python3 -B "$KIT/tests/install/fake_openai_server.py" "$port" "$1" "${2:-plain}" >/dev/null 2>&1 &
  echo $! >> "$T/pids"          # server() runs in $(...): record the pid in a file, not a variable
  for _ in $(seq 50); do curl -s "http://127.0.0.1:$port/v1/models" >/dev/null 2>&1 && break; sleep 0.1; done
  printf '%s' "$port"
}

# --- a PATH with the real tools the installer needs, plus stubs (apt-get, sudo, uname when asked)
TB="$T/bin"; mkdir -p "$TB"
for c in bash sh env jq python3 git curl flock setsid tar gzip awk sed grep cat cmp mktemp dirname basename readlink \
         mv cp rm mkdir chmod ln ls head tail tr cut sort uniq seq sleep date stat install sha256sum touch wc find id \
         timeout tee xargs printf kill ps hostname nproc crontab gpg ldd uname getent; do
  p="$(command -v "$c" 2>/dev/null)" && [[ "$p" == /* ]] && ln -sf "$p" "$TB/$c"
done
cat > "$TB/sudo" <<EOF
#!/bin/bash
echo "sudo \$*" >> "$T/sudo.log"
EOF
cat > "$TB/apt-get" <<EOF
#!/bin/bash
echo "apt-get \$*" >> "$T/apt.log"
EOF
chmod +x "$TB/sudo" "$TB/apt-get"
rm -f "$TB/gpg"                         # one recommended tool missing, so the package step has something to do

# --- a fake OpenCode package and a lock that pins it
mkdir -p "$T/pkg/package/bin"
printf '#!/bin/sh\necho 1.19.6\n' > "$T/pkg/package/bin/opencode"; chmod +x "$T/pkg/package/bin/opencode"
tar -czf "$T/oc.tgz" -C "$T/pkg" package
SRI="sha512-$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha512(open(sys.argv[1],"rb").read()).digest()).decode())' "$T/oc.tgz")"
{ echo "version 1.19.6"; for p in linux-x64 linux-x64-baseline linux-arm64 linux-x64-musl linux-arm64-musl linux-x64-baseline-musl; do
  echo "$p $SRI file://$T/oc.tgz"; done; } > "$T/good.lock"
sed "s/sha512-[^ ]*/sha512-AAAA/" "$T/good.lock" > "$T/bad.lock"

inst() {  # inst HOME-name args... (clean environment, like a new login shell, no terminal)
  local h="$T/$1"; shift; mkdir -p "$h"
  env -i HOME="$h" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="${LOCK:-$T/good.lock}" \
    INSTALL_TOOLCHECK_TIMEOUT=20 bash "$KIT/install.sh" "$@" </dev/null 2>&1
}

echo "dry run changes nothing"
out="$(inst h-dry --dry-run --org "$T/h-dry/org" --name d --binder "Dry." --no-model)"
ck "$out" "dry run: nothing will change" "dry run announced"
ck "$out" "would run: sudo apt-get update && sudo apt-get install -y --no-install-recommends gnupg" "package plan shown"
ck "$out" "would download, check sha512" "OpenCode plan shown"
if [[ -z "$(ls -A "$T/h-dry")" && ! -e "$T/sudo.log" && ! -e "$T/apt.log" ]]; then pass "no file written, no package command run"
else failt "dry run changed something: $(ls -A "$T/h-dry") $(cat "$T/sudo.log" 2>/dev/null)"; fi

echo "consent: no terminal and no --yes installs nothing"
out="$(inst h-noyes --no-org --no-model)"
ck "$out" "n (no terminal to ask on" "asks, and the answer without a terminal is no"
[[ ! -e "$T/sudo.log" ]] && pass "sudo not run" || failt "sudo ran without consent"
[[ ! -e "$T/h-noyes/.local/share/seedling" ]] && pass "OpenCode not installed" || failt "OpenCode installed without consent"
[[ ! -e "$T/h-noyes/.bashrc" ]] && pass ".bashrc not touched" || failt ".bashrc changed without consent"
ck "$out" "gpg: sudo apt-get update && sudo apt-get install" "summary gives the exact command for what is missing"

echo "--yes: packages through sudo, OpenCode checked and linked, PATH block"
out="$(inst h1 --yes --no-org --no-model)"
ck "$(cat "$T/sudo.log" 2>/dev/null)" "sudo apt-get install -y --no-install-recommends gnupg" "sudo apt-get install gnupg"
ck "$out" "sha512 matches the pinned value" "checksum verified"
[[ -x "$T/h1/.local/share/seedling/opencode/1.19.6/linux-x64/opencode" || -x "$T/h1/.local/share/seedling/opencode/1.19.6/linux-x64-baseline/opencode" ]] \
  && pass "OpenCode unpacked to a versioned directory" || failt "OpenCode not unpacked"
[[ -L "$T/h1/.local/bin/opencode" ]] && pass "~/.local/bin/opencode linked" || failt "no link"
[[ "$(grep -c '>>> seedling' "$T/h1/.bashrc")" == 1 ]] && pass "PATH block added once" || failt "PATH block count"

echo "running again changes nothing; damage is repaired"
cp "$T/h1/.bashrc" "$T/rc.before"
out="$(inst h1 --yes --no-org --no-model)"
cmp -s "$T/rc.before" "$T/h1/.bashrc" && pass ".bashrc unchanged on second run" || failt ".bashrc changed on second run"
ck "$out" "OpenCode 1.19.6 present" "OpenCode recognised as present"
ocb="$(readlink "$T/h1/.local/bin/opencode")"; printf 'broken' > "$ocb"
out="$(inst h1 --yes --no-org --no-model)"
ck "$out" "damaged or incomplete" "damaged OpenCode noticed"
[[ "$("$ocb" --version)" == 1.19.6 ]] && pass "damaged OpenCode reinstalled" || failt "not reinstalled"
sed -i 's#^export PATH=.*#export PATH="/old/kit/bin:$PATH"#' "$T/h1/.bashrc"
printf 'echo mine\n' >> "$T/h1/.bashrc"
out="$(inst h1 --yes --no-org --no-model)"
if grep -qF "$KIT/bin" "$T/h1/.bashrc" && ! grep -q /old/kit "$T/h1/.bashrc" && grep -q '^echo mine' "$T/h1/.bashrc" \
   && [[ "$(grep -c '>>> seedling' "$T/h1/.bashrc")" == 1 ]]; then pass "moved toolkit: PATH block replaced, your lines kept"
else failt "PATH block repair"; cat "$T/h1/.bashrc"; fi

echo "a download that does not match its checksum is refused"
out="$(LOCK=$T/bad.lock inst h-bad --yes --no-org --no-model)"
ck "$out" "REFUSED" "mismatch refused"
[[ -z "$(find "$T/h-bad/.local/share/seedling" -name opencode -type f 2>/dev/null)" ]] && pass "nothing installed" || failt "installed despite mismatch"

echo "model server: llama.cpp with tool calling"
p="$(server tools-ok llama.cpp)"
out="$(inst h2 --yes --org "$T/h2/org" --name t2 --binder "Test." --endpoint "http://127.0.0.1:$p")"
ck "$out" "llama.cpp at http://127.0.0.1:$p/v1" "found and named"
ck "$out" "context length (from the server): 32768" "context read from the server"
ck "$out" "tool calling works" "tool call checked"
ck "$out" "turtle: on" "turtle mode switched on"
ck "$out" "doctor: 0 fail" "doctor passes"
e="$T/h2/org/.organism/open_endpoints.json"
[[ "$(jq -r .default "$e")" == llamacpp && "$(jq -r .endpoints.llamacpp.base_url "$e")" == "http://127.0.0.1:$p/v1" \
   && "$(jq -r .endpoints.llamacpp.context "$e")" == 32768 && "$(jq -r .endpoints.llamacpp.key_env "$e")" == null ]] \
  && pass "endpoint written and made the default" || failt "endpoint file: $(cat "$e")"
[[ "$(jq -r .endpoints.local.base_url "$e")" == http://127.0.0.1:8080/v1 ]] && pass "toolkit endpoints kept" || failt "toolkit endpoints lost"
[[ "$(jq -r .default_pipe "$T/h2/org/.organism/registry.json")" == open ]] && pass "members default to the local model" || failt "default pipe"
r="$(cd "$KIT/core/turtle" && python3 -B -c 'import sys, cost; from pathlib import Path; print(cost.billing_kind(Path(sys.argv[1]), "open", {}))' "$T/h2/org")"
[[ "$r" == local ]] && pass "counted as local (\$0)" || failt "billing kind $r"
r="$(python3 -B "$KIT/lib/pipes/open_config.py" "" "" "$T/h2/org" | sed -n 3p)"
[[ "$r" == organism-llamacpp/qwen-test-4b ]] && pass "open pipe resolves the endpoint" || failt "open_config: $r"
n1="$(jq '.endpoints | length' "$e")"
out2="$(inst h2 --yes --org "$T/h2/org" --endpoint "http://127.0.0.1:$p")"
ck "$out2" "already the default" "second run: endpoint recognised as already set"
ck "$out2" "nothing to change" "second run: nothing to change, nothing asked"
[[ "$(jq '.endpoints | length' "$e")" == "$n1" && "$(jq -r .default "$e")" == llamacpp ]] && pass "endpoint replaced, not duplicated" || failt "endpoint duplicated"
[[ "$(grep -c '^OPENCODE_BIN=' "$T/h2/org/.env")" == 1 ]] && pass "OPENCODE_BIN written once" || failt "OPENCODE_BIN lines"

echo "model server: tool call comes back as text (llama-server without --jinja)"
p="$(server tools-text llama.cpp)"
out="$(inst h3 --yes --no-org --endpoint "http://127.0.0.1:$p/v1")"; rc=$?
ck "$out" "TOOL CALLING DOES NOT WORK" "said plainly"
ck "$out" "--jinja" "llama.cpp fix given"
[[ $rc != 0 ]] && pass "exit status says something is missing" || failt "exit 0 despite missing tool calling"

echo "model server: refuses tools (HTTP 400), vLLM context, Ollama note, key-protected, nothing running"
p="$(server tools-400 plain)"; out="$(inst h4 --yes --no-org --endpoint "http://127.0.0.1:$p" --context 16384)"
ck "$out" "refused a request that offers a tool (HTTP 400" "400 explained"
p="$(server tools-ok vllm)"; out="$(inst h5 --yes --no-org --endpoint "http://127.0.0.1:$p")"
ck "$out" "context length (from the server): 65536" "vLLM max_model_len read"
p="$(server tools-ok ollama)"; out="$(inst h6 --yes --no-org --endpoint "http://127.0.0.1:$p")"
ck "$out" "OLLAMA_CONTEXT_LENGTH" "Ollama context note"
p="$(server needs-key plain)"; out="$(inst h7 --yes --no-org --endpoint "http://127.0.0.1:$p")"
ck "$out" "wants an access key" "key-protected server: points to .env, asks for no key"
p="$(freeport)"; out="$(inst h8 --yes --no-org --endpoint "http://127.0.0.1:$p")"
ck "$out" "nothing answered at" "no server: said so"
ck "$out" "llama-server --jinja" "no server: how to start one"

echo "an OpenCode of your own on PATH: the organism still uses the pinned copy"
mkdir -p "$T/own"; printf '#!/bin/sh\necho 0.9.0\n' > "$T/own/opencode"; chmod +x "$T/own/opencode"; ln -sf "$T/own/opencode" "$TB/opencode"
p="$(server tools-ok llama.cpp)"
out="$(inst h9 --yes --org "$T/h9/org" --name t9 --binder "Test." --endpoint "http://127.0.0.1:$p")"
rm -f "$TB/opencode"
grep -q "^OPENCODE_BIN=$T/h9/.local/share/seedling/opencode/1.19.6/" "$T/h9/org/.env" && pass "OPENCODE_BIN set in .env" || failt "OPENCODE_BIN not set"
[[ "$(stat -c %a "$T/h9/org/.env")" == 600 ]] && pass ".env stays mode 600" || failt ".env mode"

echo "macOS older than 13 is refused with the reason (the macOS path itself: tests/install/test_mac.sh)"
printf '#!/bin/sh\n[ "$1" = -s ] && echo Darwin || echo arm64\n' > "$T/uname"
printf '#!/bin/sh\necho 12.7.4\n' > "$TB/sw_vers"; chmod +x "$T/uname" "$TB/sw_vers"
cp -P "$TB/uname" "$T/uname.real"; ln -sf "$T/uname" "$TB/uname"
out="$(inst h10 --yes)"; rc=$?
rm -f "$TB/uname" "$TB/sw_vers"; cp -P "$T/uname.real" "$TB/uname"
ck "$out" "macOS 13 (Ventura) or newer is needed" "old macOS explained"; [[ $rc == 3 ]] && pass "exit 3" || failt "rc $rc"

echo "curl | bash form: clones the toolkit, then continues from the clone"
mkdir -p "$T/src"; (cd "$KIT" && tar --exclude=.git --exclude=__pycache__ -cf - .) | (cd "$T/src" && tar -xf -)
git -C "$T/src" init -q && git -C "$T/src" add -A && git -C "$T/src" -c user.name=t -c user.email=t@t commit -qm kit
out="$(env -i HOME="$T/h11" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="$T/good.lock" \
       SEEDLING_REPO_URL="$T/src" bash -s -- --yes --no-org --no-model --kit-dir "$T/h11/kit" < "$KIT/install.sh" 2>&1)"
ck "$out" "no toolkit here yet" "bootstrap mode"
[[ -x "$T/h11/kit/bin/organism" ]] && pass "toolkit cloned" || failt "not cloned"
ck "$out" "toolkit at $T/h11/kit" "continued from the clone"
grep -qF "$T/h11/kit/bin" "$T/h11/.bashrc" && pass "PATH points at the clone" || failt "PATH"

echo "interactive: questions answered on a terminal"
if command -v python3 >/dev/null; then
  pa="$(server tools-ok llama.cpp)"; pb="$(server tools-ok vllm)"
  mkdir -p "$T/h12"
  # answers in order: packages, OpenCode, rc file, which server (2 = the second listed), create organism, where,
  # name (Enter = default), purpose, service
  out="$(python3 - "$T" "$KIT" "$TB" "$pa" "$pb" <<'PY'
import os, pty, sys, time, select
T, KIT, TB, pa, pb = sys.argv[1:6]
answers = ["y", "y", "y", "abc", "2", "y", f"{T}/h12/org", "", "Answer questions about the shop.", "n"]
env = {"HOME": f"{T}/h12", "SHELL": "/bin/bash", "PATH": TB, "LANG": "C.UTF-8", "TERM": "dumb",
       "SEEDLING_OPENCODE_LOCK": f"{T}/good.lock", "INSTALL_TOOLCHECK_TIMEOUT": "20"}
pid, fd = pty.fork()
if pid == 0:
    os.chdir(f"{T}/h12")
    os.execve("/bin/bash", ["bash", f"{KIT}/install.sh", "--endpoint", f"http://127.0.0.1:{pa}",
                            "--endpoint", f"http://127.0.0.1:{pb}"], env)
buf, out, end = b"", b"", time.time() + 120
prompts = (b"[y/N] ", b"[Y/n] ", b": ")
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.5)
    if not r:
        if answers and buf.rstrip(b" ").endswith((b"]", b":")) :
            os.write(fd, (answers.pop(0) + "\n").encode()); buf = b""
        continue
    try:
        d = os.read(fd, 4096)
    except OSError:
        break
    if not d:
        break
    out += d; buf += d
sys.stdout.write(out.decode("utf-8", "replace"))
PY
)"
  ck "$out" "Which one" "asked which server"
  ck "$out" "please type a number from 1 to 2" "a non-number is asked again, not a crash"
  ck "$out" "using qwen-test-4b on http://127.0.0.1:$pb/v1" "picked the second server"
  ck "$out" "Create your first organism now?" "offered to create an organism"
  [[ "$(jq -r .default_pipe "$T/h12/org/.organism/registry.json" 2>/dev/null)" == open ]] && pass "organism created from the answers" || failt "no organism"
  grep -q "Answer questions about the shop." "$T/h12/org/CLAUDE.md" 2>/dev/null && pass "purpose written into the charter" || failt "purpose missing"
  [[ "$(jq -r '.endpoints[.default].context' "$T/h12/org/.organism/open_endpoints.json" 2>/dev/null)" == 65536 ]] && pass "chosen server's context written" || failt "context"
fi

echo "review fixes (CHECK_turtle_installer)"
# B1: an organism that already exists is not changed without a yes
H="$T/h13"; mkdir -p "$H"
env -i HOME="$H" PATH="$TB:$KIT/bin" bash -c "organism init '$H/org' --name mine --binder 'Mine.' >/dev/null"
p="$(server tools-ok llama.cpp)"
out="$(cd "$H/org" && inst h13 --endpoint "http://127.0.0.1:$p")"
ck "$out" "this would change" "existing organism: changes listed"
[[ "$(jq -r '.run_mode // "none"' "$H/org/.organism/organism.json")" == none && "$(jq -r .default_pipe "$H/org/.organism/registry.json")" == claude \
   && ! -e "$H/org/.organism/open_endpoints.json" ]] && pass "existing organism untouched without a yes" || failt "B1: organism changed without consent"
out="$(cd "$H/org" && inst h13 --no-model --yes)"
[[ "$(jq -r .default_pipe "$H/org/.organism/registry.json")" == claude ]] && pass "--no-model does not move swarms to a missing model" || failt "switched to open without a model"
# M1: damaged endpoints file left alone; own OPENCODE_BIN kept; backup of a good file
printf '{"default": "mybox", "endpoints": {"mybox": {},}}' > "$H/org/.organism/open_endpoints.json"
printf 'OPENCODE_BIN=/opt/my/opencode\n' >> "$H/org/.env"
out="$(cd "$H/org" && inst h13 --yes --endpoint "http://127.0.0.1:$p")"
grep -q '"mybox": {},}' "$H/org/.organism/open_endpoints.json" && pass "damaged endpoints file left as it is" || failt "M1: damaged file replaced"
ck "$out" "cannot be read" "damaged file reported"
grep -qx 'OPENCODE_BIN=/opt/my/opencode' "$H/org/.env" && pass "your own OPENCODE_BIN kept" || failt "M1: OPENCODE_BIN replaced"
[[ "$(jq -r .default_pipe "$H/org/.organism/registry.json")" == claude ]] && pass "damaged endpoints file: organism not switched (N1)" || failt "N1: switched to open with an unreadable endpoints file"
printf '{"default":"mybox","endpoints":{"mybox":{"base_url":"http://gpu-box.lan:9000/v1","model":"m","context":8192}}}
' > "$H/org/.organism/open_endpoints.json"
out="$(inst h13 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p")"
out="$(inst h13 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p" --context 16384)"
jq -e '.default == "mybox" and .endpoints.mybox.base_url == "http://gpu-box.lan:9000/v1"' "$H/org/.organism/open_endpoints.json.before-install" >/dev/null \
  && pass "the original endpoints file is kept, not overwritten by later runs" || failt "backup lost the original"
jq -e '.endpoints.mybox.model == "m" and .default == "llamacpp"' "$H/org/.organism/open_endpoints.json" >/dev/null && pass "your other endpoints kept" || failt "endpoints lost"
# N3: --yes in the directory of an organism you did not name changes nothing
H="$T/h20"; mkdir -p "$H"; env -i HOME="$H" PATH="$TB:$KIT/bin" bash -c "organism init '$H/org' --name x --binder 'X.' >/dev/null"
out="$(cd "$H/org" && inst h20 --yes --endpoint "http://127.0.0.1:$p")"
[[ "$(jq -r .default_pipe "$H/org/.organism/registry.json")" == claude ]] && pass "--yes alone does not switch the organism in the current directory" || failt "N3"
ck "$out" "name it to change it unattended" "says how to change it"
# N2 + N6: .env lines kept byte for byte; export form recognised as your own
printf 'A=1
PASSWORD=café
export OPENCODE_BIN=/opt/mine/opencode
' > "$H/org/.env"; chmod 600 "$H/org/.env"
out="$(inst h20 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p")"
grep -qa $'PASSWORD=café' "$H/org/.env" && pass "non-UTF-8 .env line kept (N2)" || failt "N2: .env line lost"
[[ "$(grep -c OPENCODE_BIN "$H/org/.env")" == 1 ]] && pass "'export OPENCODE_BIN=' counted as your own (N6)" || failt "N6"
printf 'A=1
B=2
' > "$H/org/.env"; out="$(inst h20 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p")"
grep -qx A=1 "$H/org/.env" && grep -qx B=2 "$H/org/.env" && grep -q '^OPENCODE_BIN=' "$H/org/.env" && [[ "$(stat -c %a "$H/org/.env")" == 600 ]] \
  && pass ".env: lines kept, pinned OpenCode added, mode 600" || failt ".env rewrite"
[[ -f "$H/org/.env.before-install" && "$(stat -c %a "$H/org/.env.before-install")" == 600 ]] && pass ".env backup kept, mode 600" || failt ".env backup"
# M2: a broken marker block is not "repaired" by deleting the rest of the file
H="$T/h14"; mkdir -p "$H"; printf 'alias a=b\n# >>> seedling (added by install.sh; run it again to repair) >>>\nexport PATH=/x:$PATH\nalias keepme=1\n' > "$H/.bashrc"
cp "$H/.bashrc" "$T/rc14"
out="$(inst h14 --yes --no-org --no-model)"
cmp -s "$T/rc14" "$H/.bashrc" && pass "damaged block: .bashrc untouched" || failt "M2: .bashrc changed"
ck "$out" "damaged seedling block" "damaged block reported"
# R1: valid JSON of the wrong shape is also left alone, organism not switched
H="$T/h22"; mkdir -p "$H"; env -i HOME="$H" PATH="$TB:$KIT/bin" bash -c "organism init '$H/org' --name y --binder 'Y.' >/dev/null"
for bad in '{"default":"llamacpp","endpoints":{"llamacpp":"oops"}}' '{"endpoints":[]}'; do
  printf '%s' "$bad" > "$H/org/.organism/open_endpoints.json"
  out="$(inst h22 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p")"
  [[ "$(jq -r .default_pipe "$H/org/.organism/registry.json")" == claude && "$(cat "$H/org/.organism/open_endpoints.json")" == "$bad" ]] \
    && pass "wrong-shape endpoints file left alone, organism not switched: $bad" || failt "R1: $bad"
  ck_not "$out" "already the default" "no false 'already the default' line"
done
rm "$H/org/.organism/open_endpoints.json"
# R3: a dry run with --yes in the organism's directory shows what a real run does (nothing)
out="$(cd "$H/org" && inst h22 --yes --dry-run --endpoint "http://127.0.0.1:$p")"
ck "$out" "name it to change it unattended" "dry run matches the real --yes rule"
# R4: a symlinked .env is edited where it really is
mv "$H/org/.env" "$H/real.env"; ln -s "$H/real.env" "$H/org/.env"
out="$(inst h22 --yes --org "$H/org" --endpoint "http://127.0.0.1:$p")"
[[ -L "$H/org/.env" ]] && grep -q '^OPENCODE_BIN=' "$H/real.env" && pass "symlinked .env kept as a link, target updated" || failt "R4 symlink"
# R5: under sudo, nothing happens before the question (curl|bash form too); --yes does not answer it
if command -v unshare >/dev/null && unshare -r true 2>/dev/null; then
  mkdir -p "$T/h23"; out="$(unshare -r env -i SUDO_USER=someone HOME="$T/h23" PATH="$TB" bash -s -- --yes < "$KIT/install.sh" 2>&1)"
  ck "$out" "You ran this with sudo" "curl|bash under sudo: asks first"
  ck_not "$out" "Get the toolkit" "curl|bash under sudo: no clone before the answer"
else pass "skip sudo check (no user namespaces)"; fi
# N5: an end line above the start line is also refused
H="$T/h21"; mkdir -p "$H"; printf 'a
# <<< seedling <<<
b
# >>> seedling (added by install.sh; run it again to repair) >>>
keep=1
' > "$H/.bashrc"; cp "$H/.bashrc" "$T/rc21"
out="$(inst h21 --yes --no-org --no-model)"
cmp -s "$T/rc21" "$H/.bashrc" && pass "end-before-start block refused (N5)" || failt "N5"
# m1: unwritable rc is not reported as installed
H="$T/h15"; mkdir -p "$H"; printf 'x\n' > "$H/.bashrc"; chmod 444 "$H/.bashrc"
out="$(inst h15 --yes --no-org --no-model)"
ck_not "$out" "installed now:  OpenCode 1.19.6, PATH in" "read-only .bashrc not counted as done"
ck "$out" "could not write" "read-only .bashrc reported"
# M3: a toolkit path with a space
mkdir -p "$T/sp ace"; (cd "$KIT" && tar --exclude=.git --exclude=__pycache__ -cf - .) | (cd "$T/sp ace" && tar -xf -)
p="$(server tools-ok llama.cpp)"; mkdir -p "$T/h16"
out="$(env -i HOME="$T/h16" SHELL=/bin/bash PATH="$TB" SEEDLING_OPENCODE_LOCK="$T/good.lock" bash "$T/sp ace/install.sh" --yes --no-org --endpoint "http://127.0.0.1:$p" </dev/null 2>&1)"
ck "$out" "tool calling works" "toolkit path with a space: server found"
# m2: address without http://
out="$(inst h17 --yes --no-org --endpoint "127.0.0.1:$p")"
ck "$out" "tool calling works" "address without http:// accepted"
# M5: an Unsloth model on Ollama is still Ollama; assumed context said out loud
po="$(freeport)"; python3 - "$po" >/dev/null 2>&1 <<'PY' &
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, c, o):
        b = json.dumps(o).encode(); self.send_response(c); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/v1/models": return self.send(200, {"data": [{"id": "hf.co/unsloth/Qwen3-8B-GGUF:Q4_K_M"}]})
        if self.path == "/api/version": return self.send(200, {"version": "0.9"})
        self.send(404, {})
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
echo $! >> "$T/pids"; sleep 0.5
out="$(inst h18 --yes --no-org --endpoint "http://127.0.0.1:$po")"
ck "$out" "ollama at" "Unsloth model on Ollama recognised as Ollama"
ck "$out" "OLLAMA_CONTEXT_LENGTH" "Ollama context warning kept"
ck "$out" "ASSUMING 32768" "assumed context said out loud"
# m3: --help in the curl|bash form
out="$(env -i HOME="$T/h19" PATH="$TB" bash -s -- --help < "$KIT/install.sh" 2>&1)"
ck "$out" "--endpoint URL" "--help works in the curl|bash form"

echo "test_install: $P passed, $F failed"
((F == 0))
