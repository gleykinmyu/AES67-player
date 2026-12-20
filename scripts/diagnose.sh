#!/bin/bash
cd "$(dirname "$0")/.."
source scripts/profile.sh
export PATH=$PATH:/usr/sbin
source .env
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
sudo ethtool "$AUDIO_IF"
ethtool -T "$AUDIO_IF"
ls /dev/ptp*
aplay -l
uptime
vcgencmd get_throttled
vcgencmd measure_temp
if [[ $(cat /sys/class/net/"$AUDIO_IF"/carrier) == 1 ]]; then
  sudo timeout 45 tcpdump -pni "$AUDIO_IF" -s0 -vv -A "udp port 9875 or udp port 319 or udp port 320 or dst host $GROUP" -c 180
  sudo timeout 5 tcpdump -pni "$AUDIO_IF" 'ip multicast' -c 50
fi
