#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname) == Linux && -d /lib/modules/$(uname -r)/build ]]
scripts/build.sh
driver=state/up/3rdparty/ravenna-alsa-lkm/driver
make -C "$driver" -j3

if [[ ! -d /sys/module/MergingRavennaALSA ]]; then
 sudo modprobe snd_pcm
 sudo insmod "$driver/MergingRavennaALSA.ko"
fi
