#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
# Simulate each poll without sleeping or opening an audio device.
dir=$(mktemp -d)
trap 'rm -f "$dir/lock" "$dir/test.sh"; rmdir "$dir"' EXIT
sed -e 's|/data/transport/ptp.lock|"$dir/lock"|g' \
    -e 's|exec /usr/local/bin/runtime .*|test "$round" = 71|' \
    player/wait-alsa.sh > "$dir/test.sh"
round=0
date() { echo "$((1700000000 + round))"; }
sleep() {
    round=$((round + 1))
    test "$round" -le 71 || exit 1
    case "$round" in
        10) echo 0 ;;
        22) echo 1700000021 ;; # duplicate
        23) echo bad ;;
        35) echo 1700000032 ;; # stale
        47) echo 1700000048 ;; # future
        59) echo 0 ;;
        *) date ;;
    esac > "$dir/lock"
}
date > "$dir/lock"
. "$dir/test.sh"
