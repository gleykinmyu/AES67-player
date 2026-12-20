#!/bin/bash
# Run from the local console of a dedicated offline VM only.
set -euo pipefail
cd "$(dirname "$0")/.."
unset PYTHONOPTIMIZE DOCKER_CONTEXT
export A67_ISOLATED_VM=1
export DOCKER_HOST=unix:///var/run/docker.sock
[[ $(uname) == Linux && $EUID == 0 && -f /etc/a67-disposable-vm && -z ${SSH_CONNECTION:-} ]] || { echo 'BLOCKED: isolated Linux VM console required'; exit 1; }
systemd-detect-virt --vm
routes4=$(ip -4 route show default)
routes6=$(ip -6 route show default)
[[ -z $routes4 && -z $routes6 ]]
settings=$(python3 scripts/settings.py --lab)
eval "$settings"
dir=state/bench
for path in /sys/class/net/*; do
 [[ ! -e $path/device ]]
 case ${path##*/} in
   lo|docker0) ;;
   a67pi|a67pi.*) [[ -f $dir/owner ]] ;;
   *) echo "Unexpected interface $path"; exit 1 ;;
 esac
done
dc(){ docker compose -f compose.yaml -f docker/lab.yaml -p a67bench --profile lab "$@"; }
ns(){ ip netns exec "a67$1" "${@:2}"; }
sw(){ ns sw "$@"; }
down(){
 [[ -f $dir/owner ]] || return 0
 dc down --timeout 2
 for n in rx gm ctrl sw; do
   if [[ -e /run/netns/a67$n ]]; then ip netns del "a67$n"; fi
 done
 if [[ -e /sys/class/net/a67pi ]]; then ip link del a67pi; fi
 mv "$dir/owner" "$dir/previous"
}
access(){
 local port=$1 vid=$2 addr=$3
 sw ip link add "$port" type veth peer name "${port}0"
 sw ip link set "${port}0" netns "a67$port"
 sw ip link set "$port" master br0 up
 sw bridge vlan add dev "$port" vid "$vid" pvid untagged
 ip -n "a67$port" link set lo up
 ip -n "a67$port" addr add "$addr" dev "${port}0"
 ip -n "a67$port" link set "${port}0" up
}
tag(){
 ip link add link a67pi name "$1" type vlan id "$2" reorder_hdr on
 ip addr add "$3" dev "$1"
 ip link set "$1" up
}
up(){
 [[ ! -e $dir/owner && ! -e /sys/class/net/a67pi ]]
 for n in rx gm ctrl sw; do [[ ! -e /run/netns/a67$n ]]; done
 containers=$(dc ps -aq)
 [[ -z $containers ]]
 mkdir -p "$dir" state/control state/media
 echo "$settings" >"$dir/owner"
 trap down EXIT
 dc up -d --no-build --pull never rx gm
 for n in rx gm; do
   id=$(dc ps -q "$n")
   [[ $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$id") == none ]]
   ip netns attach "a67$n" "$(docker inspect -f '{{.State.Pid}}' "$id")"
 done
 ip netns add a67sw
 ip netns add a67ctrl
 sw ip link add br0 type bridge vlan_filtering 1 vlan_default_pvid 0 mcast_snooping 0
 sw ip link set br0 up
 ip link add a67pi type veth peer name trunk netns a67sw
 sysctl -qw net.ipv6.conf.a67pi.disable_ipv6=1
 ip link set a67pi up
 sw sysctl -qw net.ipv6.conf.trunk.disable_ipv6=1
 sw ip link set trunk master br0 up
 ethtool -k a67pi >"$dir/features"
 sw ethtool -k trunk >>"$dir/features"
 if [[ $MODE == baseline ]]; then
   sw bridge vlan add dev trunk vid "$AUDIO_VLAN_ID" pvid untagged
   ip addr add "$AUDIO_CIDR" dev a67pi
 else
   sw bridge vlan add dev trunk vid "$AUDIO_VLAN_ID"
   tag "$AUDIO_IF" "$AUDIO_VLAN_ID" "$AUDIO_CIDR"
 fi
 if [[ -n $CONTROL_IF ]]; then
   sw bridge vlan add dev trunk vid "$CONTROL_VLAN_ID"
   tag "$CONTROL_IF" "$CONTROL_VLAN_ID" "$CONTROL_CIDR"
 fi
 access rx "$AUDIO_VLAN_ID" "$RECEIVER_IP/$AUDIO_PREFIX"
 access gm "$AUDIO_VLAN_ID" "$GM_IP/$AUDIO_PREFIX"
 access ctrl "$CONTROL_VLAN_ID" "$CONTROL_PEER/$CONTROL_PREFIX"
 sw bridge vlan show
 python3 scripts/network.py
 trap - EXIT
}
if [[ ${1:-} == down ]]; then down; exit; fi
if [[ ${1:-} == up ]]; then up; exit; fi
[[ -f $dir/owner && $(cat "$dir/owner") == "$settings" ]]
python3 scripts/network.py
capture(){
 ns "$1" timeout -s INT "$3" tcpdump -U -pni "$2" -s0 -w - >"$dir/$2.pcap" || [[ $? == 124 ]]
}
probe(){
 local n=$1 localip=$2 peer=$3
 ns "$n" python3 tests/probe.py listen "$peer" &
 local listener=$!
 sleep 0.4
 python3 tests/probe.py send "$localip" "$peer"
 wait "$listener"
 ping -I "$localip" -c2 -W1 "$peer"
 ns "$n" ping -c1 -W1 "$localip"
}
vlan(){
 capture sw trunk 10 & t=$!
 capture ctrl ctrl0 10 & c=$!
 capture rx rx0 10 & r=$!
 sleep 1
 ip neigh flush dev "$AUDIO_IF"
 probe rx "$AUDIO_IP" "$RECEIVER_IP"
 if [[ -n $CONTROL_IF ]]; then
   ip neigh flush dev "$CONTROL_IF"
   probe ctrl "$CONTROL_IP" "$CONTROL_PEER"
 fi
 wait "$t"; wait "$c"; wait "$r"
 python3 tests/tags.py "$dir"
}
ready(){
 for i in {1..90}; do
   if dc exec -T audio bash /app/health.sh 2>/dev/null; then return 0; fi
   sleep 1
 done
 dc logs --tail 25 audio gm
 return 1
}
start(){
 [[ $MODE != single ]]
 [[ $(ns gm ip -o link show | wc -l) == 2 ]]
 dc exec -T -d gm ptp4l -4 -S -i gm0 -m --free_running=1 --domainNumber="$PTP_DOMAIN" --logAnnounceInterval=0 --logSyncInterval=-3
 sleep 6
 dc up -d --no-build --pull never audio
 ready
}
stream(){
 local mode=${1:-tones}
 dc exec -T audio python3 /app/tones.py all -30
 sleep 1
 dc exec -T -e A67_ISOLATED_VM=1 rx python3 /tests/probe.py join "$RECEIVER_IP" "$MULTICAST_ADDRESS" "$RTP_PORT" &
 local receiver=$!
 capture ctrl ctrl0 24 & control=$!
 capture sw trunk 24 & trunk=$!
 capture rx rx0 24
 wait "$receiver"; wait "$control"; wait "$trunk"
 python3 tests/stream_tags.py "$dir"
 python3 tests/wire.py "$mode" "$dir/rx0.pcap"
 dc exec -T audio bash /app/health.sh
}
silence(){ dc exec -T audio python3 /app/tones.py all off; }
recover(){
 sw tc qdisc del dev rx root 2>/dev/null || true
 sw ip link set gm up
 if [[ ! -e /sys/class/net/$AUDIO_IF ]]; then tag "$AUDIO_IF" "$AUDIO_VLAN_ID" "$AUDIO_CIDR"; fi
 silence || true
}
load(){
 [[ $MODE == load && $LOAD_SECONDS -ge 30 ]]
 ready
 trap recover EXIT
 ns ctrl timeout "$((LOAD_SECONDS+10))" iperf3 -s -1 -B "$CONTROL_PEER" &
 server=$!
 sleep 1
 iperf3 -c "$CONTROL_PEER" -B "$CONTROL_IP" -b "$LOAD_RATE" -t "$LOAD_SECONDS" &
 client=$!
 stress-ng --cpu 2 --cpu-load 65 --timeout "${LOAD_SECONDS}s" &
 cpu=$!
 stream
 wait "$client"; wait "$server"; wait "$cpu"
 sw tc qdisc add dev rx root netem delay 6ms 200us loss 2%
 stream impaired
 cp "$dir/rx0.pcap" "$dir/impaired.pcap"
 sw tc qdisc del dev rx root
 sw ip link set gm down
 for i in {1..90}; do
   if curl -fsS http://127.0.0.1:18067/api/ptp/status | grep -E '"status": *"(unlocked|locking)"'; then break; fi
   sleep 1
 done
 [[ $i -lt 90 ]]
 sw ip link set gm up
 ready
 dc restart audio
 ready
 ip link del "$AUDIO_IF"
 sleep 4
 tag "$AUDIO_IF" "$AUDIO_VLAN_ID" "$AUDIO_CIDR"
 dc restart audio
 ready
 stream
}
if [[ $1 == vlan ]]; then vlan; exit; fi
CARD=$(readlink /proc/asound/RAVENNA | sed 's/card//')
[[ $CARD =~ ^[0-9]+$ ]]
export CARD
case $1 in
 start) start ;;
 check) ready; trap silence EXIT; stream ;;
 load) load ;;
 *) exit 2 ;;
esac
