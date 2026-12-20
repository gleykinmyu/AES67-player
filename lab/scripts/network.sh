#!/bin/bash
# NetworkManager profiles are private to this installation.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
[[ $(uname) == Linux && -n ${SSH_CONNECTION:-} ]]
ip route get "${SSH_CONNECTION%% *}" | grep -F "dev $WIFI_IF "
[[ $(nmcli -g GENERAL.TYPE dev show "$PARENT_IF") == ethernet ]]
mkdir -p state
snapshot=state/network
nm(){ sudo nmcli "$@"; }
restore(){
 [[ -d $snapshot ]] || return 0
 [[ $(cat "$snapshot/parent") == "$PARENT_IF" ]] || return 1
 local key id
 for key in control audio trunk; do
   [[ -f $snapshot/$key ]] || continue
   id=$(cat "$snapshot/$key")
   uuids=$(nm -g UUID con show) || return 1
   if grep -qx "$id" <<<"$uuids"; then nm con delete uuid "$id" || return 1; fi
 done
 id=$(cat "$snapshot/old")
 if [[ -n $id && $id != -- ]]; then nm con up uuid "$id" ifname "$PARENT_IF" || return 1
 else nm dev disconnect "$PARENT_IF" || true; fi
 mv "$snapshot" "$snapshot.$(date +%s).$$"
}
if [[ $1 == rollback ]]; then
 if [[ -d $snapshot ]]; then scripts/stop.sh; restore; fi
 exit
fi
python3 scripts/hardware.py
python3 - <<'PY2'
import ipaddress as ip
import os
import json
import subprocess
e=os.environ
wifi=json.loads(subprocess.check_output(['ip','-j','addr','show','dev',e['WIFI_IF']]))[0]
for addr in wifi['addr_info']:
    if addr['family']!='inet':
        continue
    subnet=ip.ip_interface(f"{addr['local']}/{addr['prefixlen']}").network
    for key in ['AUDIO_CIDR']+(['CONTROL_CIDR'] if e['CONTROL_IF'] else []):
        if subnet.overlaps(ip.ip_interface(e[key]).network):
            raise SystemExit('Wi-Fi overlap: '+key)
PY2

if [[ -d $snapshot ]]; then
 cmp "$snapshot/config" .env || { echo 'Rollback with previous settings first'; exit 1; }
 python3 scripts/network.py
 exit
fi
for child in "$AUDIO_IF" "$CONTROL_IF"; do
 [[ -z $child || $child == "$PARENT_IF" || ! -e /sys/class/net/$child ]]
done
sudo -v
previous=$(nmcli -g GENERAL.CON-UUID device show "$PARENT_IF")
mkdir "$snapshot"
echo "$PARENT_IF" >"$snapshot/parent"
echo "$previous" >"$snapshot/old"
cp .env "$snapshot/config"
trap 'restore' EXIT
profile(){
 local key=$1 id
 shift
 id=$(cat /proc/sys/kernel/random/uuid)
 echo "$id" >"$snapshot/$key"
 nm con add "$@" con-name "a67-$key" connection.uuid "$id" connection.autoconnect no ipv6.method disabled ipv4.ignore-auto-dns yes
 nm con up uuid "$id"
 nm con mod uuid "$id" connection.autoconnect-priority 900 connection.autoconnect yes
}
audio=(ipv4.method manual ipv4.addresses "$AUDIO_CIDR" ipv4.never-default yes)
if [[ $MODE == baseline ]]; then
 profile audio type ethernet ifname "$PARENT_IF" "${audio[@]}"
else
 profile trunk type ethernet ifname "$PARENT_IF" ipv4.method disabled
 profile audio type vlan ifname "$AUDIO_IF" dev "$PARENT_IF" id "$AUDIO_VLAN_ID" "${audio[@]}"
 if [[ -n $CONTROL_IF ]]; then
   gw=(ipv4.never-default yes)
   if [[ -n $CONTROL_GATEWAY ]]; then gw=(ipv4.gateway "$CONTROL_GATEWAY" ipv4.route-metric 900); fi
   profile control type vlan ifname "$CONTROL_IF" dev "$PARENT_IF" id "$CONTROL_VLAN_ID" ipv4.method manual ipv4.addresses "$CONTROL_CIDR" "${gw[@]}"
 fi
fi
python3 scripts/network.py
trap - EXIT
