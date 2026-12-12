#!/usr/bin/env bash
# tests/install/test_no_git.sh — the toolkit with no git anywhere on PATH: make the .tar.gz, unpack it, install from
# it, create an organism, run a turtle turn with a stub agent, organism doctor, patch bundles, and the curl | bash
# form downloading the .tar.gz. No network, no root (stub package manager and sudo, fake OpenCode package).
# test-timeout: 300
set -uo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d /tmp/seedling-nogit-test.XXXXXX)"
LOOP=""
trap '[[ -n "$LOOP" ]] && kill -TERM -- "-$LOOP" 2>/dev/null; sleep 0.5; rm -rf "$T"' EXIT
P=0; F=0
pass() { P=$((P+1)); printf '  ok   %s\n' "$*"; }
failt() { F=$((F+1)); printf '  FAIL %s\n' "$*"; }
has() { grep -qF -- "$2" <<<"$1"; }
ck() { if has "$1" "$2"; then pass "$3"; else failt "$3"; printf '%s\n' "$1" | tail -15 | sed 's/^/      | /'; fi; }
ck_not() { if has "$1" "$2"; then failt "$3"; printf '%s\n' "$1" | grep -F -- "$2" | head -3 | sed 's/^/      | /'; else pass "$3"; fi; }

# --- a PATH with the real tools the toolkit needs, without git; stub package manager and sudo
TB="$T/bin"; mkdir -p "$TB"
for c in bash sh env jq python3 curl flock setsid tar gzip awk sed grep cat cmp mktemp dirname basename readlink \
         mv cp rm mkdir chmod ln ls head tail tr cut sort uniq seq sleep date stat install sha256sum touch wc find id \
         timeout tee xargs printf kill ps hostname nproc crontab gpg ldd uname getent du diff realpath nohup pgrep; do
  p="$(command -v "$c" 2>/dev/null)" && [[ "$p" == /* ]] && ln -sf "$p" "$TB/$c"
done
printf '#!/bin/bash\necho "sudo $*" >> "%s/sudo.log"\n' "$T" > "$TB/sudo"
printf '#!/bin/bash\necho "apt-get $*" >> "%s/apt.log"\n' "$T" > "$TB/apt-get"
chmod +x "$TB/sudo" "$TB/apt-get"
if PATH="$TB" command -v git >/dev/null 2>&1; then failt "git is on the test PATH"; else pass "no git on the test PATH"; fi

# --- fake OpenCode package and its lock (as in test_install.sh)
mkdir -p "$T/pkg/package/bin"
printf '#!/bin/sh\necho 1.19.6\n' > "$T/pkg/package/bin/opencode"; chmod +x "$T/pkg/package/bin/opencode"
tar -czf "$T/oc.tgz" -C "$T/pkg" package
SRI="sha512-$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha512(open(sys.argv[1],"rb").read()).digest()).decode())' "$T/oc.tgz")"
{ echo "version 1.19.6"; for p in linux-x64 linux-x64-baseline linux-arm64 linux-x64-musl linux-arm64-musl linux-x64-baseline-musl; do
  echo "$p $SRI file://$T/oc.tgz"; done; } > "$T/good.lock"

echo "make the .tar.gz without git"
out="$(env -i HOME="$T" PATH="$TB" LANG=C.UTF-8 bash "$KIT/lib/install/make_tarball.sh" "$T/dist" 2>&1)"; rc=$?
ck "$out" "or no git)" "packed as a plain copy"
[[ $rc == 0 && -s "$T/dist/seedling.tar.gz" ]] && pass "seedling.tar.gz written" || failt "make_tarball rc=$rc"
(cd "$T/dist" && sha256sum -c --status seedling.tar.gz.sha256) && pass "sha256 file matches" || failt "sha256 file"
list="$(tar -tzf "$T/dist/seedling.tar.gz")"
ck "$list" "seedling/install.sh" "archive holds install.sh under seedling/"
ck_not "$list" "/.git/" "no .git in the archive"
ck_not "$list" "__pycache__" "no caches in the archive"

echo "copy mode leaves out ignored and local files, refuses key-like files"
mkdir -p "$T/cp"; tar -xzf "$T/dist/seedling.tar.gz" -C "$T/cp"; C="$T/cp/seedling"
mkdir -p "$C/browser-flow" "$C/integrations/x"; echo s > "$C/browser-flow/state.json"; echo k > "$C/.env"
cp "$T/dist/seedling.tar.gz" "$C/seedling.tar.gz"
out="$(env -i HOME="$T" PATH="$TB" LANG=C.UTF-8 bash "$C/lib/install/make_tarball.sh" "$C" 2>&1)"; rc=$?
l2="$(tar -tzf "$C/seedling.tar.gz" 2>/dev/null)"
[[ $rc == 0 ]] && pass "packed (output inside the toolkit)" || failt "rc=$rc $out"
ck_not "$l2" "browser-flow" "ignored folder left out"
ck_not "$l2" "seedling/.env" ".env left out"
ck_not "$l2" "seedling/seedling.tar.gz" "an earlier archive is not packed into the new one"
echo x > "$C/integrations/x/.npmrc"; echo x > "$C/integrations/x/svc-service-account.json"; echo x > "$C/integrations/x/credentials.json"
mkdir -p "$C/integrations/x/.aws"; echo x > "$C/integrations/x/.aws/config"
out="$(env -i HOME="$T" PATH="$TB" LANG=C.UTF-8 bash "$C/lib/install/make_tarball.sh" "$T/cp-out" 2>&1)"; rc=$?
ck "$out" "look like keys or credentials" "key-like files stop the run"
ck "$out" "integrations/x/.npmrc" "and are named"
ck "$out" "integrations/x/credentials.json" "credentials.json refused"
ck "$out" "integrations/x/.aws/config" ".aws folder refused"
[[ $rc != 0 && ! -e "$T/cp-out/seedling.tar.gz" ]] && pass "no archive written" || failt "archive written (rc=$rc)"

echo "unpack and install with no git (--yes)"
mkdir -p "$T/h1"; tar -xzf "$T/dist/seedling.tar.gz" -C "$T/h1"; K="$T/h1/seedling"
[[ -x "$K/install.sh" && -x "$K/bin/organism" ]] && pass "unpacked toolkit is runnable (modes kept)" || failt "modes lost"
inst() {  # inst HOME install.sh args...
  local h="$1" i="$2"; shift 2; mkdir -p "$h"
  env -i HOME="$h" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="$T/good.lock" \
    bash "$i" "$@" </dev/null 2>&1
}
out="$(inst "$T/h1" "$K/install.sh" --yes --no-git --org "$T/h1/org" --name nogit --binder "Test without git." --no-model)"; rc=$?
ck_not "$out" "missing (required): git" "git not required"
ck "$out" "git: not installed (your choice" "--no-git: git not offered"
ck_not "$(cat "$T/sudo.log" "$T/apt.log" 2>/dev/null)" " git" "no package command for git"
ck "$out" "git is not installed, so the organism is not made a git repository" "init says once that there is no git"
[[ "$(grep -c 'not made a git repository' <<<"$out")" == 1 ]] && pass "said once" || failt "said $(grep -c 'not made a git repository' <<<"$out") times"
[[ -f "$T/h1/org/.organism/registry.json" && ! -e "$T/h1/org/.git" ]] && pass "organism created, no .git" || failt "organism/.git"
ck "$out" "doctor: 0 fail" "doctor passes inside the installer"
ck_not "$out" "Traceback" "no Python traceback"
[[ -f "$T/h1/.local/share/seedling/git-declined" ]] && pass "--no-git remembered" || failt "decline not recorded"
out="$(inst "$T/h1" "$K/install.sh" --yes --no-org --no-model)"
ck "$out" "git: not installed (your choice" "second run: not offered again, even with --yes"
[[ $rc == 0 ]] && pass "installer exit 0 without git" || failt "installer rc=$rc"

echo "--yes without --no-git offers git once (here the stub package manager does not install it)"
: > "$T/sudo.log"
out="$(inst "$T/h2" "$K/install.sh" --yes --no-org --no-model)"; rc=$?
ck "$out" "Install git (optional)? [y/N] y (--yes)" "offered as optional, default no"
ck "$(cat "$T/sudo.log")" "apt-get install -y --no-install-recommends git" "--yes installs it (through sudo)"
ck "$out" "git did not install; that is fine" "a failed git install is a note, not a failure"
[[ $rc == 0 ]] && pass "exit 0" || failt "rc=$rc"
out="$(inst "$T/h3" "$K/install.sh" --no-org --no-model)"
ck "$out" "Install git (optional)? [y/N] n (no terminal" "no terminal: not installed"

echo "doctor and a turtle turn with no git"
ORGP="$PATH"; S="$K/tests/runtime/stub_bin"
E=(env -i HOME="$T/h1" PATH="$S:$K/bin:$TB" LANG=C.UTF-8 ORGANISM_ROOT="$T/h1/org" XDG_STATE_HOME="$T/state"
   ORGANISM_TURTLE_HARNESS_NAMES="=stub_agent" ORGANISM_TURTLE_TEST=1 ORGANISM_MACHINE_DIR="$T/machine"
   ORGANISM_TURTLE_SCOPE=0 ORGANISM_MIN_FREE_MB=1 ORGANISM_PULSE_SEC=1 ORGANISM_STOP_GRACE_SEC=2)
org() { (cd "$T/h1/org" && "${E[@]}" organism "$@") 2>&1; }
out="$(org doctor)"; rc=$?
ck "$out" "git not installed (optional" "doctor: git listed as optional"
ck_not "$out" "FAIL" "doctor: no FAIL"
[[ $rc == 0 ]] && pass "doctor exit 0" || failt "doctor rc=$rc"
org turtle on >/dev/null || failt "turtle on"
for kv in "idle_max_sec 1" "watch_sec 0.5" "max_turns_per_hour 10000"; do org turtle set $kv >/dev/null; done
org turtle urgent "Write a note that says hello." >/dev/null || failt "urgent"
(cd "$T/h1/org" && exec setsid "${E[@]}" organism turtle run) > "$T/loop.log" 2>&1 &
LOOP=$!
for _ in $(seq 120); do grep -q '"outcome": *"ok"' "$T/h1/org/logs/turns.jsonl" 2>/dev/null && break; sleep 0.5; done
kill -TERM -- "-$LOOP" 2>/dev/null; for _ in $(seq 40); do kill -0 "$LOOP" 2>/dev/null || break; sleep 0.25; done; LOOP=""
if grep -q '"outcome": *"ok"' "$T/h1/org/logs/turns.jsonl" 2>/dev/null; then pass "a turtle turn finished ok"
else failt "no ok turn"; tail -20 "$T/loop.log" | sed 's/^/      | /'; cat "$T/h1/org/logs/turns.jsonl" 2>/dev/null | tail -3; fi
[[ -f "$T/h1/org/ok.txt" ]] && pass "the stub agent did its work in the organism" || failt "no ok.txt"
ck_not "$(cat "$T/loop.log")" "Traceback" "loop: no Python traceback"
ck_not "$(cat "$T/loop.log")" "git" "loop log never mentions git"
PATH="$ORGP"

echo "patch bundles with no git"
ab=(--anti-binder "a" --why-rejected "b" --resurrection "c")
org speciate steward ops --binder "ops works." >/dev/null
b="$T/h1/org/$(org patch create --from steward-ops --to root --desc with-patch --target-base . "${ab[@]}" | tail -1)"
printf -- '--- a/x.txt\n+++ b/x.txt\n@@ -0,0 +1 @@\n+hi\n' > "$b/change.patch"
jq '.payload.patch_files=["change.patch"]' "$b/manifest.json" > "$T/m" && mv "$T/m" "$b/manifest.json"
out="$(org patch apply "$b")"; rc=$?
ck "$out" "needs git, which is not installed" "a .patch bundle: one plain sentence"
[[ $rc != 0 && "$(jq -r .status "$b/manifest.json")" == PENDING && -d "$b" ]] && pass "bundle left as it was (PENDING)" || failt "bundle changed (rc=$rc)"
[[ "$(grep -c . <<<"$out")" == 1 ]] && pass "error is one line" || failt "error lines: $out"
b2="$T/h1/org/$(org patch create --from steward-ops --to root --desc new-only --target-base . "${ab[@]}" | tail -1)"
mkdir -p "$b2/new_files/docs"; echo "new doc" > "$b2/new_files/docs/added.txt"
out="$(org patch apply "$b2")"; rc=$?
[[ $rc == 0 && -f "$T/h1/org/docs/added.txt" ]] && pass "a bundle with only new files applies without git" || { failt "new-files bundle rc=$rc"; printf '%s\n' "$out" | tail -5; }

echo "curl | bash form with no git: downloads the .tar.gz"
out="$(env -i HOME="$T/h4" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="$T/good.lock" \
       SEEDLING_TARBALL_URL="file://$T/dist/seedling.tar.gz" \
       bash -s -- --yes --no-git --no-org --no-model --kit-dir "$T/h4/kit" < "$K/install.sh" 2>&1)"; rc=$?
ck "$out" "git is not installed, so the toolkit is downloaded as a .tar.gz" "says it downloads instead of cloning"
[[ -x "$T/h4/kit/bin/organism" && -x "$T/h4/kit/install.sh" ]] && pass "toolkit downloaded and unpacked" || failt "not unpacked"
ck "$out" "toolkit at $T/h4/kit" "continued from the download"
[[ -z "$(ls -A "$T/h4" | grep seedling-download)" ]] && pass "no temporary download left behind" || failt "temp left"
[[ $rc == 0 ]] && pass "exit 0" || failt "rc=$rc"
out="$(env -i HOME="$T/h4" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_OPENCODE_LOCK="$T/good.lock" \
       SEEDLING_TARBALL_URL="file://$T/dist/seedling.tar.gz" \
       bash -s -- --yes --no-org --no-model --kit-dir "$T/h4/kit" < "$K/install.sh" 2>&1)"
ck "$out" "toolkit already at $T/h4/kit (to update it" "second run reuses the download"
printf 'not a tarball' > "$T/bad.tar.gz"
out="$(env -i HOME="$T/h5" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_TARBALL_URL="file://$T/bad.tar.gz" \
       bash -s -- --yes --no-org --no-model --kit-dir "$T/h5/kit" < "$K/install.sh" 2>&1)"; rc=$?
ck "$out" "not a readable .tar.gz" "a broken download is refused"
[[ $rc != 0 && ! -e "$T/h5/kit" ]] && pass "nothing left at the toolkit path" || failt "rc=$rc / kit dir exists"
out="$(env -i HOME="$T/h7" SHELL=/bin/bash PATH="$TB" LANG=C.UTF-8 SEEDLING_TARBALL_URL="file://$T/nothing-here.tar.gz" \
       bash -s -- --yes --no-org --no-model --kit-dir "$T/h7/kit" < "$K/install.sh" 2>&1)"; rc=$?
ck "$out" "download failed" "a failed download is said plainly"
ck_not "$out" "unbound variable" "no shell error after a failed download"
[[ $rc != 0 && -z "$(ls -A "$T/h7" 2>/dev/null | grep -v '^\.local$')" ]] && pass "a failed download leaves nothing behind" || failt "left: $(ls -A "$T/h7")"
out="$(env -i HOME="$T/h6" PATH="$TB" LANG=C.UTF-8 SEEDLING_REPO_URL=https://github.com/example/toolkit bash -s -- --dry-run --no-org --no-model --kit-dir "$T/h6/kit" < "$K/install.sh" 2>&1)"
ck "$out" "would download https://github.com/example/toolkit/archive/HEAD.tar.gz" "dry run names the repository's .tar.gz"
[[ ! -e "$T/h6/kit" ]] && pass "dry run downloads nothing" || failt "dry run wrote"

echo "test_no_git: $P passed, $F failed"
((F == 0))
