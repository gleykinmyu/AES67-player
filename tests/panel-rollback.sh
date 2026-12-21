#!/bin/bash
# Exercise only a disposable copy, without Docker, systemd or a real player.
set -euo pipefail
cd "$(dirname "$0")/.."
test -f audioctl
tmp=$(mktemp -d)
trap 'rm -f -- "$tmp"/{docker,sudo,profile,log,audioctl}; rmdir "$tmp"' EXIT
sed "s|^profile=/usr/local/sbin/aes67-panel-profile$|profile=$tmp/profile|" audioctl >"$tmp/audioctl"
grep -Fqx "profile=$tmp/profile" "$tmp/audioctl"
printf '%s\n' '#!/bin/bash' 'echo "profile $*" >>"$LOG"' >"$tmp/profile"
printf '%s\n' '#!/bin/bash' 'test "$1" = -n && shift; exec "$@"' >"$tmp/sudo"
printf '%s\n' '#!/bin/bash' 'echo "$*" >>"$LOG"' 'if [[ "$*" == *"ps --status running -q audio" ]]; then echo old;fi' >"$tmp/docker"
chmod +x "$tmp"/{docker,profile,sudo}
export LOG="$tmp/log" PATH="$tmp:$PATH"
unset PLAYER_USB_ROOT WINDOW_CONFIRMED
if bash "$tmp/audioctl" rollback 2>/dev/null;then exit 1;fi
test ! -e "$LOG"
export WINDOW_CONFIRMED=yes
bash "$tmp/audioctl" rollback
grep -q 'stop control engine aes67$' "$LOG"
grep -q 'start audio$' "$LOG"
grep -q 'up -d --no-deps --no-build --pull never control$' "$LOG"
test "$(tail -1 "$LOG")" = "profile legacy"
: > "$LOG"
bash "$tmp/audioctl" restore-panel
if grep -q 'stop control' "$LOG";then exit 1;fi
test "$(tail -1 "$LOG")" = "profile legacy"
echo 'PASS rollback and restore-panel (mock commands)'
