#!/bin/bash
set -euo pipefail
cd /root/a67
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
if [[ -f state/bench/owner ]]; then ./audioctl lab down; fi
if [[ $(cat /sys/module/MergingRavennaALSA/version 2>/dev/null || true) != "bondagit-2.${1:1:1}" ]]; then vm/install-module.sh "$1"; fi
sed -i "s/^MODE=.*/MODE=$2/" .env
./audioctl lab up
./audioctl lab start
docker exec a67bench-audio-1 python3 /app/tones.py all -30
sleep .5
