#!/bin/bash
cd "$(dirname "$0")/.." || exit
export PATH=$PATH:/usr/sbin
source scripts/env.sh
cat /proc/device-tree/model
echo
uname -a
cat /etc/os-release
free -h
df -h /
grep -E '^CONFIG_(PREEMPT|SND|MODULES|PTP_1588_CLOCK)=' /lib/modules/"$(uname -r)"/build/.config
docker --version
docker compose version
docker ps -a
ip -br a
ip route
ip maddr
ss -ulnp
ethtool "$AUDIO_IF"
ethtool -T "$AUDIO_IF"
ls /dev/ptp*
aplay -l
uptime
vcgencmd get_throttled
vcgencmd measure_temp
ip -d link show
ethtool -k "$PARENT_IF"
