#!/bin/bash
cd /root/a67 || exit
docker ps -a
docker logs --tail 16 a67bench-audio-1
docker top a67bench-gm-1
curl -sS --max-time 2 http://127.0.0.1:18067/api/ptp/status
cat /proc/asound/RAVENNA/pcm0p/sub0/{status,hw_params}
dmesg|tail -15
timeout 3 tcpdump -pni a67pi -c 4 'udp port 319 or udp port 320'
