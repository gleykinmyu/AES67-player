#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
mode=${1:-silence}
[[ $mode == silence || $mode == tones ]]
docker compose exec -T audio bash /app/health.sh
sudo -v
if [[ $mode == tones ]]; then
 trap 'scripts/tone.sh all off' EXIT
 scripts/tone.sh all -30
else
 scripts/tone.sh all off
fi
sleep 3
capture(){
 sudo timeout -s INT 35 tcpdump -Z "$USER" -p -Q out -ni "$1" -s0 -w "state/$1.pcap" "$2" || [[ $? == 124 ]]
}
filter="udp and (dst host $MULTICAST_ADDRESS or port 9875 or port 319 or port 320)"
capture "$WIFI_IF" "$filter" &
pid=$!
if [[ -n $CONTROL_IF ]]; then
 capture "$CONTROL_IF" "$filter" &
 ctrl=$!
fi
capture "$AUDIO_IF" "$filter"
wait "$pid"
if [[ -n $CONTROL_IF ]]; then
 wait "$ctrl"
 [[ $(stat -c%s "state/$CONTROL_IF.pcap") == 24 ]]
 echo 'PASS control'
fi
scripts/tone.sh all off
[[ -s state/$WIFI_IF.pcap && $(stat -c%s "state/$WIFI_IF.pcap") == 24 ]] || { echo 'Check Wi-Fi capture'; exit 1; }
echo 'PASS Wi-Fi'
python3 tests/wire.py "$mode" "state/$AUDIO_IF.pcap"
docker compose exec -T audio bash /app/health.sh
