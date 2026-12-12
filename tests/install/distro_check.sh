#!/usr/bin/env bash
# tests/install/distro_check.sh [debian ubuntu fedora archlinux ...] — run install.sh on fresh Linux distributions.
# For maintainers; needs network, not part of tests/run_all.sh. No root, no containers: each distribution's plain root
# filesystem (linuxcontainers.org image, sha256 checked) is unpacked and entered in an unprivileged user namespace,
# where you are root but only uid 0 exists. The installer runs the way `curl ... | bash` runs it (script on stdin,
# toolkit cloned from a copy of this one), installs the real packages and the real OpenCode, finds a fake model server
# on the host, creates an organism and runs doctor. PASS = installer exit 0 and an organism in turtle mode on the
# found endpoint.
# Adjustments a real machine does not need, because only uid 0 exists here: apt sandbox user root; chown/chgrp to
# other ids made to succeed; pacman DisableSandbox, CheckSpace off, keyring initialised (an Arch first boot does this).
# DISTRO_CHECK_NO_GIT=1: the machine never gets git. The toolkit comes as the .tar.gz (lib/install/make_tarball.sh)
# downloaded by curl in the curl | bash form, the installer runs with --no-git, and then a turtle turn runs with the
# test stand-in agent; PASS also needs: no git on the machine, no .git in the organism, one ok turn.
# Needs: unshare (util-linux) with user namespaces enabled, curl, git (not in NO_GIT mode), python3, xz. Work dir: $DISTRO_CHECK_DIR
# (default /tmp/seedling-distro-check). Default distributions: debian ubuntu fedora archlinux.
set -uo pipefail
KIT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)"
W="${DISTRO_CHECK_DIR:-/tmp/seedling-distro-check}"; mkdir -p "$W"
IDX="https://images.linuxcontainers.org"
declare -A REL=([debian]=bookworm [ubuntu]=noble [fedora]=44 [archlinux]=current)
DISTROS=("$@"); ((${#DISTROS[@]})) || DISTROS=(debian ubuntu fedora archlinux)
unshare -r true 2>/dev/null || { echo "user namespaces are not available here"; exit 2; }

NO_GIT="${DISTRO_CHECK_NO_GIT:-0}"
rm -rf "$W/kit"; mkdir -p "$W/kit"
if [[ "$NO_GIT" == 1 ]]; then   # the toolkit as the downloadable .tar.gz
  bash "$KIT/lib/install/make_tarball.sh" --copy "$W/kit" >/dev/null || { echo "make_tarball failed"; exit 2; }
  SRC_ENV="SEEDLING_TARBALL_URL=file:///srv/kit/seedling.tar.gz"; EXTRA="--no-git"
else                            # the toolkit as a git repository (what a clone would give)
  (cd "$KIT" && tar --exclude=.git --exclude=__pycache__ --exclude=browser-capture -cf - .) | (cd "$W/kit" && tar -xf -)
  git -C "$W/kit" init -q && git -C "$W/kit" add -A && git -C "$W/kit" -c user.name=check -c user.email=check@localhost commit -qm kit
  SRC_ENV="SEEDLING_REPO_URL=/srv/kit"; EXTRA=""
fi

PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
python3 -B "$KIT/tests/install/fake_openai_server.py" "$PORT" tools-ok llama.cpp >/dev/null 2>&1 & SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT

index="$(curl -fsSL "$IDX/meta/1.0/index-system")" || { echo "cannot read the image index"; exit 2; }
rc_all=0
for d in "${DISTROS[@]}"; do
  rel="${REL[$d]:-}"; [[ -n "$rel" ]] || { echo "$d: unknown (known: ${!REL[*]})"; rc_all=1; continue; }
  path="$(grep "^$d;$rel;amd64;default;" <<<"$index" | tail -1 | cut -d';' -f6)"
  [[ -n "$path" ]] || { echo "$d: no image"; rc_all=1; continue; }
  dl="$W/dl/$d"; mkdir -p "$dl"
  if [[ ! -s "$dl/rootfs.tar.xz" || "$(cat "$dl/path" 2>/dev/null)" != "$path" ]]; then
    curl -fsSL -o "$dl/rootfs.tar.xz" "$IDX$path/rootfs.tar.xz" && curl -fsSL -o "$dl/SHA256SUMS" "$IDX$path/SHA256SUMS" \
      && (cd "$dl" && grep ' rootfs.tar.xz$' SHA256SUMS | sha256sum -c --status) && echo "$path" > "$dl/path" \
      || { echo "$d: download or checksum failed"; rc_all=1; continue; }
  fi
  R="$W/$d"; unshare -r rm -rf "$R"; mkdir -p "$R"
  unshare -r tar -xJf "$dl/rootfs.tar.xz" -C "$R" --exclude='./dev/*' 2>/dev/null
  rm -f "$R/etc/resolv.conf"; cp /etc/resolv.conf "$R/etc/resolv.conf"
  [[ -d "$R/etc/apt" ]] && echo 'APT::Sandbox::User "root";' > "$R/etc/apt/apt.conf.d/99userns"
  if [[ -f "$R/etc/pacman.conf" ]]; then
    sed -i 's/^\[options\]/[options]\nDisableSandbox/; s/^CheckSpace/#CheckSpace/' "$R/etc/pacman.conf"
    printf 'Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch\n' > "$R/etc/pacman.d/mirrorlist"
  fi
  for c in chown chgrp; do f="$R/usr/bin/$c"; [[ -e "$f" && ! -L "$f" ]] || f="$R/bin/$c"
    unshare -r sh -c 'mv "$1" "$1.real" && printf "#!/bin/sh\n\"\$0.real\" \"\$@\" 2>/dev/null; exit 0\n" > "$1" && chmod +x "$1"' _ "$f"; done
  mkdir -p "$R/srv/kit" "$R/proc" "$R/dev" "$R/tmp"; cp "$KIT/install.sh" "$R/tmp/install.sh"
  log="$W/$d.log"
  unshare -r -m -p -f bash -c "
    mount -t proc proc '$R/proc' && mount --rbind /dev '$R/dev' && mount --rbind '$W/kit' '$R/srv/kit' || exit 9
    /usr/sbin/chroot '$R' /usr/bin/env -i HOME=/root SHELL=/bin/bash TERM=dumb LANG=C.UTF-8 \
      PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin $SRC_ENV \
      bash -c '[ -x /usr/bin/pacman-key ] && { pacman-key --init; pacman-key --populate archlinux; } >/dev/null 2>&1
        cd /root && bash -s -- --yes $EXTRA --org /root/my-org --name check --binder \"Check the installer.\" \
          --endpoint http://127.0.0.1:$PORT < /tmp/install.sh; echo INSTALLER_EXIT=\$?
        if [ $NO_GIT = 1 ]; then
          command -v git >/dev/null 2>&1 && echo GIT_PRESENT || echo GIT_ABSENT
          [ -e /root/my-org/.git ] && echo ORG_GIT_PRESENT
          K=/root/seedling; S=\$K/tests/runtime/stub_bin
          export PATH=\$S:\$K/bin:\$PATH ORGANISM_ROOT=/root/my-org OPENCODE_BIN=\$S/opencode \
            ORGANISM_TURTLE_HARNESS_NAMES==stub_agent ORGANISM_TURTLE_TEST=1 ORGANISM_TURTLE_SCOPE=0 ORGANISM_MIN_FREE_MB=1
          cd /root/my-org && organism turtle set idle_max_sec 1 >/dev/null && organism turtle urgent \"Write hello.\" >/dev/null
          timeout -s TERM 45 organism turtle run >/tmp/loop.log 2>&1
          grep -q \"outcome.: *.ok\" logs/turns.jsonl 2>/dev/null && echo TURN_OK || { echo TURN_FAIL; tail -20 /tmp/loop.log; }
        fi'
  " > "$log" 2>&1
  ok=1
  grep -q '^INSTALLER_EXIT=0' "$log" || ok=0
  [[ "$(unshare -r cat "$R/root/my-org/.organism/organism.json" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("run_mode"))' 2>/dev/null)" == turtle ]] || ok=0
  unshare -r grep -q "127.0.0.1:$PORT/v1" "$R/root/my-org/.organism/open_endpoints.json" 2>/dev/null || ok=0
  if [[ "$NO_GIT" == 1 ]]; then
    grep -qx GIT_ABSENT "$log" && grep -qx TURN_OK "$log" && ! grep -qx ORG_GIT_PRESENT "$log" || ok=0
  fi
  if ((ok)); then echo "PASS $d ($(sed -n 's/^  installed now:  //p' "$log"))"
  else echo "FAIL $d (log: $log)"; sed -n '/== Summary/,$p' "$log" | head -20 | sed 's/^/    /'; rc_all=1; fi
done
exit $rc_all
