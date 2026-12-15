#!/bin/bash
# release_from_ci.sh TAG — run by .github/workflows/release.yml (on a push of a tag v*, or started by hand with the
# tag). Publishes the GitHub Release for TAG from a GREEN mac-app run of the tag's own commit:
#   1. checks (before any waiting) that TAG is v<APP_VERSION> of the tag's mac/brand.env and that the tag has
#      mac/release-notes/<APP_VERSION>.md; a release that already exists is left alone (exit 0);
#   2. looks for a mac-app run of exactly that commit (a branch push, a tag, or one started by hand) whose 'app' job
#      succeeded, and publishes its disk image; no Mac runner is needed when the branch push was already green;
#   3. with none: waits for a mac-app run of the commit that is queued or running; with none of those either, starts
#      mac-app on the tag. GitHub sometimes never gives the job a Mac (macOS arm64 capacity: the job is cancelled
#      after about 15 minutes with no steps, "not acquired by Runner of type hosted"); such a run is started again,
#      up to MAX_STARTS times. A run that started and failed (the build, the disk image, the update test) is a real
#      failure: nothing is published and the job fails.
# Needs: gh (logged in through GH_TOKEN), git with the tag fetched, GITHUB_REPOSITORY, sha256sum.
#   MAX_STARTS (default 4)  WAIT_MAX_SEC (default 19800 = 5.5 h)  POLL_SEC (default 60)  OUT (default ./dist)
set -euo pipefail
T="${1:?usage: release_from_ci.sh TAG (e.g. v0.1.2)}"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"
MAX_STARTS="${MAX_STARTS:-4}"; WAIT_MAX_SEC="${WAIT_MAX_SEC:-19800}"; POLL_SEC="${POLL_SEC:-60}"; OUT="${OUT:-dist}"
WF=mac-app.yml
say() { echo "release: $*"; }
die() { echo "release: $*" >&2; exit 1; }

SHA="$(git rev-list -n 1 "refs/tags/$T" 2>/dev/null)" || die "tag $T is not in this checkout (git fetch origin tag $T)"
BRAND="$(git show "$SHA:mac/brand.env" 2>/dev/null)" || die "no mac/brand.env in $T"
V="$(sed -n 's/^APP_VERSION="\(.*\)"/\1/p' <<<"$BRAND")"
[[ "$T" == "v$V" ]] || die "tag $T does not match APP_VERSION=$V in the tag's mac/brand.env: no release"
NOTES="$(git show "$SHA:mac/release-notes/$V.md" 2>/dev/null)" || die "no release notes at mac/release-notes/$V.md in $T: no release"
MIN="$(git show "$SHA:mac/build/MIN_MACOS" 2>/dev/null | tr -d '[:space:]')" || true
[[ -n "$MIN" ]] || die "no mac/build/MIN_MACOS in $T"
say "tag $T = commit $SHA, version $V, macOS $MIN or newer"
if gh release view "$T" --repo "$REPO" </dev/null >/dev/null 2>&1; then say "a release $T already exists: nothing to do"; exit 0; fi

runs() {  # one line per mac-app run of this commit, newest first: id number status conclusion
  gh run list --repo "$REPO" --workflow "$WF" --commit "$SHA" --limit 100 </dev/null \
    --json databaseId,number,status,conclusion,headSha \
    --jq ".[] | select(.headSha == \"$SHA\") | \"\(.databaseId) \(.number) \(.status) \(.conclusion)\""
}
app_job() {  # the 'app' job of the run given: "<conclusion> <number of steps> <runner labels>"
  gh run view "${1}" --repo "$REPO" --json jobs </dev/null \
    --jq '.jobs[] | select(.name == "app") | "\(.conclusion // "none") \(.steps | length) \((.labels // []) | join(","))"' | head -1
}

publish() {  # arguments: run id, run number (= the app's build number, CFBundleVersion), runner labels
  local rid="${1}" bnum="${2}" labels="${3:-}"
  rm -rf "$OUT"; mkdir -p "$OUT"
  gh run download "$rid" --repo "$REPO" --name coherent-turtle-dmg --dir "$OUT" </dev/null || return 1
  local D; D="$(ls "$OUT"/*.dmg 2>/dev/null | head -1)"
  [[ -n "$D" && -s "$D" ]] || return 1
  # (called as 'publish ... && exit 0', so set -e is off in here: every step checks itself)
  cp "$D" "$OUT/Coherent-Turtle.dmg" || die "copy failed"   # the stable name: releases/latest/download/Coherent-Turtle.dmg
  [[ "$D" == "$OUT/Coherent-Turtle-$V.dmg" ]] || cp "$D" "$OUT/Coherent-Turtle-$V.dmg" || die "copy failed"
  (cd "$OUT" && sha256sum Coherent-Turtle.dmg "Coherent-Turtle-$V.dmg" > SHA256SUMS.txt && cat SHA256SUMS.txt) || die "sha256sum failed"
  # what mac/release/publish_appcast.sh reads to put this build into the update feed
  printf '{"version": "%s", "build": %s, "min_macos": "%s", "dmg": "Coherent-Turtle-%s.dmg", "commit": "%s", "built_by_run": %s, "runner": "%s"}\n' \
    "$V" "$bnum" "$MIN" "$V" "$SHA" "$rid" "$labels" > "$OUT/release.json" || die "cannot write release.json"
  { printf '%s\n\n---\n\n' "$NOTES"
    printf '%s\n' "Coherent Turtle $V for Macs with Apple silicon and macOS $MIN or newer." "" \
      "Beta: the app is not yet signed by Apple, so the first time macOS stops it; open System Settings >" \
      "Privacy & Security and click Open Anyway (the disk image's Read Me First shows how)." "" \
      "Check the download: shasum -a 256 Coherent-Turtle.dmg must match SHA256SUMS.txt."; } > "$OUT/notes.md" || die "cannot write notes"
  if ! gh release create "$T" "$OUT/Coherent-Turtle.dmg" "$OUT/Coherent-Turtle-$V.dmg" "$OUT/SHA256SUMS.txt" \
        "$OUT/release.json" --repo "$REPO" --title "Coherent Turtle $V" --notes-file "$OUT/notes.md" --verify-tag </dev/null; then
    if gh release view "$T" --repo "$REPO" </dev/null >/dev/null 2>&1; then say "$T was published meanwhile by another run"; return 0; fi
    die "gh release create failed"
  fi
  say "published $T from mac-app run $rid (build $bnum, runner ${labels:-unknown})"
  [[ -z "${GITHUB_STEP_SUMMARY:-}" ]] || printf '### Released %s\n\nFrom mac-app run %s (build %s) of %s.\n' \
    "$T" "$rid" "$bnum" "$SHA" >> "$GITHUB_STEP_SUMMARY"
}

starts=0; deadline=$(( $(date +%s) + WAIT_MAX_SEC )); seen_bad=" "; realfail=""   # realfail: sticky
while :; do
  (( $(date +%s) < deadline )) || die "gave up waiting after $WAIT_MAX_SEC s; start this workflow again with the tag"
  active=0
  list="$(runs)" || { say "could not list mac-app runs (GitHub API); trying again"; sleep "$POLL_SEC"; continue; }
  while read -r id num status concl; do
    [[ -n "$id" && "$seen_bad" != *" $id "* ]] || continue
    if [[ "$status" != completed ]]; then active=1; continue; fi
    info="$(app_job "$id")" || { say "could not read run $id (GitHub API); trying again"; active=1; continue; }
    read -r jc steps labels <<<"$info"
    if [[ "$jc" == success ]]; then
      say "green mac-app run $id (build $num, runner ${labels:-unknown}) of $SHA"
      publish "$id" "$num" "${labels:-}" && exit 0
      say "run $id has no usable disk image (artifact expired?): not used"; seen_bad+="$id "; continue
    fi
    seen_bad+="$id "
    # no step ran: GitHub never gave the job a Mac (cancelled, or a start-up failure); started again below
    if [[ "${steps:-0}" == 0 ]]; then say "mac-app run $id never ran a step ($jc): no Mac runner"; continue; fi
    if [[ "$jc" == failure ]]; then say "mac-app run $id of $SHA FAILED after ${steps:-0} steps"; realfail="$id"; continue; fi
    say "mac-app run $id: app job '${jc:-none}' after ${steps:-0} steps; not used"
  done <<<"$list"
  if (( ! active )) && [[ -n "$realfail" ]]; then
    die "mac-app run $realfail of $SHA failed (a real failure, not a missing runner) and no other run is green or running: no release. Fix, then tag again."
  fi
  if (( ! active )); then
    (( starts < MAX_STARTS )) || die "no green mac-app run of $SHA after starting $starts runs (GitHub gave no Mac runner); start this workflow again later"
    starts=$(( starts + 1 ))
    say "no green or running mac-app run of $SHA; starting one on $T ($starts of $MAX_STARTS)"
    before="$list"
    gh workflow run "$WF" --repo "$REPO" --ref "$T" </dev/null \
      || die "could not start $WF on $T (is $WF on the default branch? are actions: write granted?)"
    for _ in 1 2 3 4 5 6 7 8 9 10; do   # wait until the new run is listed, so it is not started twice
      sleep "$POLL_SEC"; now="$(runs)" || continue
      [[ "$now" != "$before" ]] && break
    done
    continue
  fi
  sleep "$POLL_SEC"
done
