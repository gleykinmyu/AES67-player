#!/bin/bash
set -euo pipefail
cd /root/a67
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && ! -e state/bench/owner ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
case $1 in
 20) dir=state/up/3rdparty/ravenna-alsa-lkm/driver ;;
 25) dir=state/v25/driver ;;
 *) exit 2 ;;
esac
if [[ -e /sys/module/MergingRavennaALSA ]]; then rmmod MergingRavennaALSA; fi
modprobe snd_pcm
insmod "$dir/MergingRavennaALSA.ko"
cat /sys/module/MergingRavennaALSA/version
