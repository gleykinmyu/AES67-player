#!/bin/bash
# Inject only into the dedicated guest after successful lab setup.
set -euo pipefail
cd /root/a67
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
eval "$(python3 scripts/settings.py --lab)"
[[ $MODE == load && -z $(ip route show default) ]]
sw(){ ip netns exec a67sw "$@"; }
mark(){ echo "$(date +%s.%N) $*" | tee -a "$dir/actions"; }
restore(){
 sw ip link set gm up || true
 sw tc qdisc del dev gm root 2>/dev/null || true
 ip netns exec a67gm tc qdisc del dev gm0 root 2>/dev/null || true
 ip link set a67pi up
}
trap restore EXIT
dir="/exchange/recover-$1"
mkdir -p "$dir"
watch_for=240
if [[ $1 == long* ]]; then watch_for=350; fi
python3 tools/watch.py "$watch_for" "state/$(basename "$dir")" --receiver &
watcher=$!
trap 'restore; kill -INT "$watcher" 2>/dev/null || true' EXIT
sleep 3
tone(){
 docker exec a67bench-audio-1 python3 /app/tones.py all -30
}
waitaudio(){
 for _ in {1..55}; do
   if docker exec a67bench-audio-1 bash /app/health.sh >/dev/null 2>&1; then
     mark healthy
     tone
     return 0
   fi
   sleep 1
 done
 mark unavailable
 return 1
}
ptp(){
 mark "ptp-down $1"
 sw ip link set gm down
 sleep "$1"
 sw ip link set gm up
 mark ptp-up
 sleep 7
}
tone
if [[ $1 == long* ]]; then
 ptp 300
else
 for n in 1 5 30; do ptp "$n"; done
 mark delay
 ip netns exec a67gm tc qdisc add dev gm0 root netem delay 2ms 250us
 sleep 6
 ip netns exec a67gm tc qdisc del dev gm0 root
 mark delay-end
 sleep 5
 mark gm-change
 old=$(docker top a67bench-gm-1 -eo pid,comm | awk '$2=="ptp4l"{print $1;exit}')
 [[ -n $old ]]
 kill -TERM "$old"
 sleep 1
 ip -n a67gm link set gm0 down
 ip -n a67gm link set gm0 address 02:67:00:00:00:fe
 ip -n a67gm link set gm0 up
 docker exec -d a67bench-gm-1 ptp4l -4 -S -i gm0 -m --free_running=1 --domainNumber="$PTP_DOMAIN" --logAnnounceInterval=0 --logSyncInterval=-3
 sleep 13
 mark ethernet-down
 ip link set a67pi down
 sleep 2
 ip link set a67pi up
 mark ethernet-up
 sleep 8
 mark vlan-delete
 ip link del "$AUDIO_IF"
 sleep 2
 ip link add link a67pi name "$AUDIO_IF" type vlan id "$AUDIO_VLAN_ID" reorder_hdr on
 ip addr add "$AUDIO_CIDR" dev "$AUDIO_IF"
 ip link set "$AUDIO_IF" up
 mark vlan-created
 sleep 9
 mark container-restart
 docker restart -t 3 a67bench-audio-1
 waitaudio || true
 sleep 5
 for proc in python3 aes67-daemon; do
   mark "terminate-$proc"
   pid=$(docker top a67bench-audio-1 -eo pid,comm|awk -v proc="$proc" '$2==proc{print $1;exit}')
   if [[ -n $pid ]]; then kill -TERM "$pid"; fi
   sleep 5
   if [[ $(docker inspect -f '{{.State.Running}}' a67bench-audio-1) == false ]]; then
     mark explicit-start
     docker start a67bench-audio-1
   fi
   waitaudio || true
   sleep 5
 done
fi
mark end
kill -INT "$watcher" || true
wait "$watcher"
cp state/"$(basename "$dir")"/{metrics.jsonl,summary.json,tcpdump.log} "$dir/"
python3 tools/report.py "$dir"
