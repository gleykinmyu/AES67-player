#!/bin/bash
# Dedicated SSH daemon and one-shot credentials only on the emulated control link.
set -euo pipefail
eval "$(python3 scripts/settings.py --lab)"
[[ $(hostname) == ravenna-research && -e /etc/a67-disposable-vm && -f state/bench/owner && $MODE == load ]]
for nic in /sys/class/net/*; do [[ ! -e $nic/device ]]; done
tmp=$(mktemp -d)
mkdir -p /run/sshd
ssh-keygen -q -t ed25519 -N '' -f "$tmp/key"
ssh-keygen -q -t ed25519 -N '' -f "$tmp/host"
echo "[$CONTROL_IP]:2222 $(cat "$tmp/host.pub")" >"$tmp/known"
ctrl(){ ip netns exec a67ctrl "$@"; }
cleanup(){
 kill "$sshd" "$http" 2>/dev/null || true
 unlink "$tmp/key"; unlink "$tmp/host"
}
# The account is restricted to a fixed sink. No external port or system SSH edits.
echo "restrict,command=\"cat >/dev/null\" $(cat "$tmp/key.pub")" >"$tmp/authorized"
chmod 600 "$tmp/authorized"
/usr/sbin/sshd -D -e -f /dev/null -h "$tmp/host" -p 2222 -o "ListenAddress=$CONTROL_IP" -o PasswordAuthentication=no -o PermitRootLogin=forced-commands-only -o "AuthorizedKeysFile=$tmp/authorized" -o UsePAM=yes >"$tmp/sshd.log" 2>&1 &
sshd=$!
python3 -m http.server 8800 --bind "$CONTROL_IP" --directory config 2>"$tmp/http.log" &
http=$!
trap cleanup EXIT
sleep .5
stress-ng --vm 1 --vm-bytes 96M --hdd 1 --hdd-bytes 32M --timeout 7s &
worker=$!
ctrl ssh -b "$CONTROL_PEER" -o "UserKnownHostsFile=$tmp/known" -o BatchMode=yes -o StrictHostKeyChecking=yes -p 2222 -i "$tmp/key" root@"$CONTROL_IP" sink < <(head -c 67108864 /dev/zero) &
client=$!
seq 1 60 | xargs -P 4 -I% ip netns exec a67ctrl curl -fsS -o /dev/null "http://$CONTROL_IP:8800/?n=%" &
web=$!
tests/vlan/capture.sh 6 >"/exchange/extra-$1"
wait "$client"
wait "$web"
wait "$worker"
