#!/bin/bash
set -euo pipefail
eval "$(python3 scripts/settings.py --lab)"
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner ]]
[[ -z $(ip route show default) ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
out=state/probe
mkdir -p "$out"
duration=${1:-5}
record(){
 local label=$1 dev=$2
 shift 2
 "$@" timeout -s INT "$duration" tcpdump -pni "$dev" -s0 -w - "udp or (vlan and udp)" >"$out/$label.pcap" 2>"$out/$label.log" || [[ $? == 124 ]]
}
pids=()
record audio "$AUDIO_IF" & pids+=($!)
record lower a67pi & pids+=($!)
record trunk trunk ip netns exec a67sw & pids+=($!)
record rx rx0 ip netns exec a67rx & pids+=($!)
record ctrl ctrl0 ip netns exec a67ctrl & pids+=($!)
for pid in "${pids[@]}"; do wait "$pid"; done
grep 'dropped by kernel' "$out"/*.log
python3 tools/inspect_rtp.py "$out"/*.pcap
