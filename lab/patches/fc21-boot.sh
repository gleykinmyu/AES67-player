#!/bin/sh
# Pin the verified non-lab module until explicitly disabled.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd /etc/aes67-player/fc21
case "${1:-}" in
    disable)
        if test -f enabled; then mv -f enabled disabled; fi
        sync -f .
        exit 0 ;;
    load) test -f enabled || exit 0 ;;
    check) test -f enabled ;;
    *) exit 2 ;;
esac
test "$(uname -r)" = "$(cat kernel)"
sha256sum --check --status checksums
module=MergingRavennaALSA
test "$(modinfo -F version ./fc21.ko)" = bondagit-2.0-fc2.1
test "$(modinfo -F srcversion ./fc21.ko)" = "$(cat srcversion)"
case "$(modinfo -F vermagic ./fc21.ko)" in
    "$(uname -r) "*) ;;
    *) exit 1 ;;
esac
params=$(nm ./fc21.ko | awk '/ __param_/ {print $NF}')
echo "$params" | grep -qx __param_transport_state
if echo "$params" | grep -qx __param_test_gap_ms; then exit 1; fi
case "${1:-}" in
    check) exit 0 ;;
    load)
        if test ! -d "/sys/module/$module"; then
            modprobe snd-pcm
            insmod ./fc21.ko index=2
        fi
        ;;
    *) exit 2 ;;
esac
test "$(cat /sys/module/$module/version)" = bondagit-2.0-fc2.1
test "$(cat /sys/module/$module/srcversion)" = "$(cat srcversion)"
test ! -e "/sys/module/$module/parameters/test_gap_ms"
test -r "/sys/module/$module/parameters/transport_state"
test "$(readlink /proc/asound/RAVENNA)" = card2
