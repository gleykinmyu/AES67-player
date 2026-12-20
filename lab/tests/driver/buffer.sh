#!/bin/bash
set -euo pipefail
cd /root/a67
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
# Separate daemon container with no player. No competing ALSA writer.
docker stop -t 4 a67bench-audio-1
eval "$(python3 scripts/settings.py --lab)"
CARD=$(readlink /proc/asound/RAVENNA | sed s/card//)
[[ $CARD =~ ^[0-9]+$ ]]
export CARD
dc(){ docker compose -p a67bench -f compose.yaml -f docker/lab.yaml --profile lab "$@"; }
dc run -d --no-deps --name a67-clock --entrypoint bash audio -ec 'python3 /app/render.py; exec aes67-daemon -a 127.0.0.1 -c daemon.conf'
trap 'docker rm -f a67-clock >/dev/null' EXIT
sleep 5
for ms in 5 10 20 40 80 100; do
 key="/exchange/buffer-$1-$ms"
 timeout 60 python3 tests/driver/buffer.py "$ms" >"$key" 2>&1 &
 player=$!
 for _ in {1..220}; do
   if grep -q buffer_size "$key" || ! kill -0 "$player" 2>/dev/null; then break; fi
   sleep .2
 done
 if grep -q buffer_size "$key"; then
   ip netns exec a67rx timeout -s INT 5 tcpdump -pni rx0 -s0 -w - >state/b.pcap 2>"$key.tcp" & cap=$!
   sleep 2
   stress-ng --cpu 2 --cpu-load 65 --timeout 2s >/dev/null 2>&1
   wait "$cap" || [[ $? == 124 ]]
   python3 tools/inspect_rtp.py state/b.pcap >"$key.json"
 fi
 wait "$player" || echo "FAIL $ms"
done
