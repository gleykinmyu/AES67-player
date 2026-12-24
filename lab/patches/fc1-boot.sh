#!/bin/sh
# The original module and modules-load configuration stay in place.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd /etc/aes67-player/fc1
exec 9>lock
flock -w 3 9
module=MergingRavennaALSA
case "${1:-}" in
    load)
        test -e enabled || exit 0
        test ! -e pending || exit 1
        test ! -d "/sys/module/$module" || exit 0
        test "$(uname -r)" = "$(cat kernel)"
        sha256sum --check --status checksums
        # If a boot fails before confirmation, the next boot uses stock.
        mv enabled pending
        sync -f .
        modprobe snd-pcm
        insmod ./fc1.ko index=2
        ;;
    confirm)
        test -e pending || exit 0
        test "$(cat /sys/module/$module/version)" = bondagit-2.0-fc1
        test "$(cat /sys/module/$module/srcversion)" = "$(cat srcversion)"
        test "$(readlink /proc/asound/RAVENNA)" = card2
        systemctl is-active --quiet ssh.service
        mv pending enabled
        sync -f .
        ;;
    disable)
        if test -e enabled; then mv -f enabled disabled; fi
        if test -e pending; then mv -f pending disabled; fi
        sync -f .
        ;;
    *)
        exit 2
        ;;
esac
