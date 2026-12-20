#!/bin/bash
set -u
cd "$(dirname "$0")/.." || exit
source scripts/env.sh
[[ ${1:-72h} =~ ^([1-9][0-9]*)h$ ]] || exit 2
duration=$((BASH_REMATCH[1]*3600))
mkdir -p state
file=state/soak-$(date +%s).log
echo "$file"
sudo -v || exit 1
exec >>"$file" 2>&1
export EXPECT_SECONDS=$duration
sudo -n timeout -s INT $duration tcpdump -pni "$AUDIO_IF" -Q out -s 64 -Z "$USER" -w - \
 "udp dst port $RTP_PORT and dst host $MULTICAST_ADDRESS" | python3 tests/monitor.py &
monitor=$!
end=$((SECONDS+$duration))
prev=$(date +%s)
while ((SECONDS<end)); do
 now=$(date +%s)
 date -Is
 kill -0 "$monitor" 2>/dev/null || echo 'FAIL RTP monitor'
 ps -C aes67-daemon,aplay,python3 -o pid,pcpu,rss,comm
 timeout 8 python3 -IB tools/host_health.py "http://$PANEL_IP:$PANEL_PORT/" || echo 'FAIL health'
 timeout 8 docker compose logs --since "$prev" --tail 100 | grep -Ei 'error|underrun|xrun|lock|fail|warning'
 timeout 8 docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' "$(docker compose ps -q audio)"
 cat /proc/loadavg /proc/asound/RAVENNA/pcm0p/sub0/status
 vcgencmd measure_temp
 vcgencmd get_throttled
 ip -s link show "$AUDIO_IF"
 journalctl -k --since "@$prev" --no-pager |grep -Ei 'ravenn|merging|xrun|ptp|underrun|link is'
 prev=$now
 sleep 30
done
date -Is
wait "$monitor" || exit 1
! grep -q "^FAIL" "$file"
