#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/profile.sh
source .env
scripts/panel-key.sh
[[ ( $AUDIO_IF == eth0 || $AUDIO_IF == eth0.10 ) && $(cat /sys/class/net/eth0/carrier) == 1 ]] || { echo 'No Ethernet'; exit 1; }
ip=$(ip -4 -o addr show dev "$AUDIO_IF"|awk '{print $4}'|cut -d/ -f1)
[[ -n $ip && $ip != *$'\n'* ]]
if [[ -n ${SSH_CONNECTION:-} ]]; then
 read -r client _ local_ip _ <<<"$SSH_CONNECTION"
 ip route get "$client" from "$local_ip" | grep -E "dev ($WIFI_IF|eth0[.]20|lo)( |$)"
fi
if [[ ! -d /sys/module/MergingRavennaALSA ]]; then
 sudo modprobe snd_pcm
 sudo insmod state/up/3rdparty/ravenna-alsa-lkm/driver/MergingRavennaALSA.ko
fi
export CARD=$(readlink /proc/asound/RAVENNA|sed 's/card//')
[[ $CARD =~ ^[0-9]+$ ]]
sudo python3 scripts/preflight.py "$ip" "$AUDIO_IF" "$GROUP"
docker compose up -d --no-build
