#!/bin/bash
# Offer bounded control traffic on a 100 Mbit/s trunk in the disposable VM.
set -euo pipefail
eval "$(python3 scripts/settings.py --lab)"
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner && $MODE == load ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
out=/exchange
id=$1
ctrl(){ ip netns exec a67ctrl "$@"; }
cleanup(){ tc qdisc del dev a67pi root 2>/dev/null || true; }
trap cleanup EXIT
for qos in fifo htb; do
 if [[ $qos == fifo ]]; then
   tc qdisc add dev a67pi root tbf rate 100mbit burst 64kb latency 50ms
 else
   tc qdisc add dev a67pi root handle 1: htb default 20
   tc class add dev a67pi parent 1: classid 1:1 htb rate 100mbit
   tc class add dev a67pi parent 1:1 classid 1:10 htb rate 10mbit ceil 100mbit prio 0
   tc class add dev a67pi parent 1:1 classid 1:20 htb rate 90mbit ceil 100mbit prio 1
   tc filter add dev a67pi protocol 802.1Q parent 1: flower vlan_id "$AUDIO_VLAN_ID" classid 1:10
 fi
 for pct in 10 30 50 80 95; do
   key="$out/D$id-$qos-$pct"
   ctrl timeout 10 iperf3 -s -1 -B "$CONTROL_PEER" >/dev/null &
   server=$!
   sleep .2
   iperf3 -c "$CONTROL_PEER" -B "$CONTROL_IP" -b "${pct}M" -t 5 -J >"$key.iperf" &
   client=$!
   stress-ng --cpu 2 --cpu-load "$pct" --timeout 5s >"$key.cpu" 2>&1 &
   cpu=$!
   sleep .3
   ip netns exec a67rx timeout -s INT 4 tcpdump -pni rx0 -s0 -w - >state/d.pcap 2>"$key.tcp" || [[ $? == 124 ]]
   wait "$server"; wait "$client"; wait "$cpu"
   python3 tools/inspect_rtp.py state/d.pcap >"$key"
   curl -fsS http://127.0.0.1:18067/api/ptp/status
   tc -s class show dev a67pi >"$key.tc"
 done
 cleanup
done
