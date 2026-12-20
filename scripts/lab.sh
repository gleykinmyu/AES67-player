#!/bin/bash
# Isolated smoke test with no external audio network or clock.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/profile.sh
[[ ! -e /sys/class/net/a67test ]]
[[ -z $(docker compose ps -q audio) ]]
sudo -v
sudo ip link add a67test type dummy
cleanup(){
 docker compose -p a67lab down
 sudo ip link del a67test
}
trap cleanup EXIT
sudo ip addr add 192.0.2.67/32 dev a67test
sudo ip link set a67test up multicast on
export AUDIO_IF=a67test
export CARD=$(readlink /proc/asound/RAVENNA|sed 's/card//')
dc(){ docker compose -p a67lab "$@"; }
sudo timeout -s INT 78 tcpdump -Q out -pni wlan0 -w - "udp and (dst host $GROUP or port 9875 or port 319 or port 320)" >state/lab-wifi.pcap &
wifi=$!
sudo timeout -s INT 78 tcpdump -Q out -pni a67test -w - 'udp' >state/lab.pcap &
lab=$!
dc up -d --no-build audio
for i in 1 2; do
 sleep 34
 dc ps -a
 dc logs --tail 15
 curl -fsS --max-time 3 http://127.0.0.1:18067/api/ptp/status || true
 cat /proc/asound/RAVENNA/pcm0p/sub0/{status,hw_params}
 dc exec -T audio cat levels </dev/null
 docker stats --no-stream "$(dc ps -q audio)"
 if [[ $i == 1 ]]; then dc restart; fi
done
wait "$wifi" || [[ $? == 124 ]]
wait "$lab" || [[ $? == 124 ]]
wc -c state/lab*.pcap
tcpdump -r state/lab.pcap -Ann -c1 udp port 9875
