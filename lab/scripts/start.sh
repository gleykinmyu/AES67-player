#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
[[ $MODE != single ]]
python3 scripts/hardware.py
python3 scripts/network.py
scripts/panel-key.sh
if [[ ! -d /sys/module/MergingRavennaALSA ]]; then
 sudo modprobe snd_pcm
 sudo insmod state/up/3rdparty/ravenna-alsa-lkm/driver/MergingRavennaALSA.ko
fi
CARD=$(readlink /proc/asound/RAVENNA|sed 's/card//')
export CARD
[[ $CARD =~ ^[0-9]+$ ]]
sudo python3 scripts/preflight.py "$AUDIO_IP" "$AUDIO_IF" "$MULTICAST_ADDRESS" "$RTP_PORT" "$PTP_DOMAIN"
docker compose up -d --no-build --wait --wait-timeout 120 audio panel
