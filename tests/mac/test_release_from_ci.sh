#!/bin/bash
# test_release_from_ci.sh: mac/release/release_from_ci.sh against a stand-in 'gh' (tests/mac/stub_gh.py) and a
# throw-away git repository with a tag. Runs on Linux or a Mac; needs jq (the stand-in applies the script's real
# --jq filters with it) and python3. Cases: a green branch build is published without starting a Mac job; GitHub
# gives no runner twice, then a run goes green; a real build failure publishes nothing; a release that exists is
# left alone; a tag that does not match APP_VERSION stops before anything; no runner ever -> gives up after 4 starts;
# a real failure stays remembered; a start-up failure with no steps counts as no runner; an expired image is skipped.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"
SCRIPT="$ROOT/mac/release/release_from_ci.sh"
command -v jq >/dev/null || { echo "SKIP: no jq"; exit 0; }
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
mkdir -p "$W/bin"; cp "$HERE/stub_gh.py" "$W/bin/gh"; chmod +x "$W/bin/gh"
fails=0; n=0
ok()  { n=$((n+1)); echo "ok   $1"; }
bad() { n=$((n+1)); fails=$((fails+1)); echo "FAIL $1"; [[ -f "$2" ]] && sed 's/^/     | /' "$2" | tail -15; }

mkrepo() {  # arguments: dir, APP_VERSION, tag
  local dir="${1}" ver="${2}" tag="${3}"
  mkdir -p "$dir/mac/build" "$dir/mac/release-notes"
  printf 'APP_VERSION="%s"\n' "$ver" > "$dir/mac/brand.env"; echo 14.0 > "$dir/mac/build/MIN_MACOS"
  printf '# %s\n\nNotes.\n' "$ver" > "$dir/mac/release-notes/$ver.md"
  git -C "$dir" init -q && git -C "$dir" -c user.name=t -c user.email=t@t add -A \
    && git -C "$dir" -c user.name=t -c user.email=t@t commit -qm x && git -C "$dir" tag "$tag"
  git -C "$dir" rev-parse HEAD
}

run_case() {  # arguments: name, scenario json (SHA replaced), tag, version  -> sets RC, LOG, STATE
  local d="$W/$1"; mkdir -p "$d"; local sha; sha="$(mkrepo "$d/repo" "$4" "$3")"
  STATE="$d/state.json"; LOG="$d/log"
  sed "s/SHA/$sha/g" <<<"$2" > "$STATE"
  (cd "$d/repo" && env PATH="$W/bin:$PATH" STUB_GH_STATE="$STATE" GITHUB_REPOSITORY=o/r POLL_SEC=0 WAIT_MAX_SEC=60 \
     OUT="$d/dist" GITHUB_STEP_SUMMARY= /bin/bash "$SCRIPT" "$3") > "$LOG" 2>&1
  RC=$?
}
jqs() { jq -r "$1" "$STATE"; }

# 1. the branch push of the commit was green: published from it, no Mac job started, build = its run number
run_case green '{"runs":[{"id":101,"number":57,"sha":"SHA","polls":0,"app":"success","steps":21,"artifact":true},
  {"id":102,"number":58,"sha":"SHA","polls":0,"app":"cancelled","steps":0}],"dispatch":[]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.released.tag')" == v0.1.2 && "$(jqs '.dispatched|length')" == 0 \
      && "$(jqs '.released.release_json.build')" == 57 && "$(jqs '.released.release_json.version')" == 0.1.2 \
      && "$(jqs '.released.files|join(" ")')" == "Coherent-Turtle.dmg Coherent-Turtle-0.1.2.dmg SHA256SUMS.txt release.json" \
      && "$(jqs '.released.sums_ok')" == true && "$(jqs '.released.release_json.runner')" == macos-15 ]]; then ok "green branch build published, no Mac job started"; else bad "green" "$LOG"; fi

# 2. only runs that never got a runner: started again; two more get no runner, the third goes green
run_case retry '{"runs":[{"id":201,"number":60,"sha":"SHA","polls":0,"app":"cancelled","steps":0}],
  "dispatch":[{"polls":2,"app":"cancelled","steps":0},{"polls":1,"app":"cancelled","steps":0},
              {"polls":3,"app":"success","steps":21,"artifact":true}]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.dispatched|length')" == 3 && "$(jqs '.released.release_json.build')" == 1003 \
      && "$(jqs '[.dispatched[].ref]|unique|join(",")')" == v0.1.2 ]]; then ok "no runner twice, third start green, published"
else bad "retry" "$LOG"; fi

# 3. a run that started and failed (update test): nothing published, no new start, exit 1
run_case realfail '{"runs":[{"id":301,"number":61,"sha":"SHA","polls":0,"app":"failure","steps":14}],"dispatch":[]}' v0.1.2 0.1.2
if [[ $RC != 0 && "$(jqs '.released')" == null && "$(jqs '.dispatched|length')" == 0 ]] && grep -q 'real failure' "$LOG"
then ok "real build failure publishes nothing"; else bad "realfail" "$LOG"; fi

# 3b. an older run failed but a newer one (started by hand) is still running and goes green: published
run_case failthengreen '{"runs":[{"id":311,"number":65,"sha":"SHA","polls":0,"app":"failure","steps":14},
  {"id":312,"number":66,"sha":"SHA","polls":2,"app":"success","steps":21,"artifact":true}],"dispatch":[]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.released.release_json.build')" == 66 && "$(jqs '.dispatched|length')" == 0 ]]
then ok "failed run does not stop a running newer one"; else bad "failthengreen" "$LOG"; fi

# 3c. a real failure is remembered: the other run then gets no runner -> still nothing published, nothing started
run_case sticky '{"runs":[{"id":321,"number":67,"sha":"SHA","polls":0,"app":"failure","steps":14},
  {"id":322,"number":68,"sha":"SHA","polls":2,"app":"cancelled","steps":0}],"dispatch":[]}' v0.1.2 0.1.2
if [[ $RC != 0 && "$(jqs '.released')" == null && "$(jqs '.dispatched|length')" == 0 ]] && grep -q 'real failure' "$LOG"
then ok "real failure is remembered across polls"; else bad "sticky" "$LOG"; fi

# 3d. a start-up failure with no step (e.g. a runner label GitHub does not serve) is a missing runner, not a real failure
run_case startup '{"runs":[{"id":331,"number":69,"sha":"SHA","polls":0,"app":"failure","steps":0,"label":"macos-26"}],
  "dispatch":[{"polls":1,"app":"success","steps":21,"artifact":true}]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.dispatched|length')" == 1 && "$(jqs '.released.release_json.build')" == 1001 ]]
then ok "start-up failure with no steps is started again"; else bad "startup" "$LOG"; fi

# 4. the release exists already: nothing done
run_case exists '{"released":{"tag":"v0.1.2"},"runs":[],"dispatch":[]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.dispatched|length')" == 0 ]] && grep -q 'already exists' "$LOG"; then ok "existing release left alone"
else bad "exists" "$LOG"; fi

# 5. tag does not match APP_VERSION: stops before looking at runs
run_case mismatch '{"runs":[{"id":501,"number":62,"sha":"SHA","polls":0,"app":"success","steps":21,"artifact":true}],"dispatch":[]}' v0.1.3 0.1.2
if [[ $RC != 0 && "$(jqs '.released')" == null && "$(jqs '.calls|length')" == 0 ]]; then ok "tag/version mismatch stops first"
else bad "mismatch" "$LOG"; fi

# 6. GitHub never gives a runner: 4 starts, then gives up with exit 1
run_case never '{"runs":[],"dispatch":[{"polls":0,"app":"cancelled","steps":0},{"polls":0,"app":"cancelled","steps":0},
  {"polls":0,"app":"cancelled","steps":0},{"polls":0,"app":"cancelled","steps":0},{"polls":0,"app":"success","steps":1,"artifact":true}]}' v0.1.2 0.1.2
if [[ $RC != 0 && "$(jqs '.dispatched|length')" == 4 && "$(jqs '.released')" == null ]]; then ok "gives up after 4 starts"
else bad "never" "$LOG"; fi

# 7. a green run whose disk image expired is skipped; a newer start goes green
run_case expired '{"runs":[{"id":701,"number":63,"sha":"SHA","polls":0,"app":"success","steps":21,"artifact":false}],
  "dispatch":[{"polls":1,"app":"success","steps":21,"artifact":true}]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.released.release_json.build')" == 1001 ]]; then ok "expired artifact skipped, new build published"
else bad "expired" "$LOG"; fi

# 8. a run of ANOTHER commit is never used
run_case othersha '{"runs":[{"id":801,"number":64,"sha":"0000000000000000000000000000000000000000","polls":0,"app":"success","steps":21,"artifact":true}],
  "dispatch":[{"polls":0,"app":"success","steps":21,"artifact":true}]}' v0.1.2 0.1.2
if [[ $RC == 0 && "$(jqs '.released.release_json.build')" == 1001 ]]; then ok "runs of other commits ignored"
else bad "othersha" "$LOG"; fi

echo "$((n-fails))/$n passed"
[[ $fails == 0 ]]
