#!/bin/bash
set -euo pipefail
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
sw(){ ip netns exec a67sw "$@"; }
clean(){ sw tc qdisc del dev rx root 2>/dev/null || true; }
trap clean EXIT
sw tc qdisc add dev rx root netem delay 6ms 200us loss 2%
tests/vlan/capture.sh 5 >"/exchange/E$1"
