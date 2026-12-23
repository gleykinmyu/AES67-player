#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
# Fixed package epoch for source exports without Git metadata.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1798012762}"
output=${1:-state/player-host-agent.deb}
mkdir -p "$(dirname "$output")"
root=$(mktemp -d)
trap 'rm -rf -- "$root"' EXIT
install -dm0755 "$root/DEBIAN" "$root/usr/lib/python3/dist-packages/player_host" "$root/lib/systemd/system"
install -m0644 deploy/host-agent/DEBIAN/control "$root/DEBIAN/"
install -m0644 common/host_agent.py common/network_manager.py "$root/usr/lib/python3/dist-packages/player_host/"
install -m0644 player/host-agent.service "$root/lib/systemd/system/player-agent.service"
install -m0644 deploy/host-agent/*.service "$root/lib/systemd/system/"
install -Dm0755 deploy/host-agent/restart.sh "$root/usr/lib/player-host-agent/restart"
install -Dm0755 deploy/host-agent/media.sh "$root/usr/lib/player-host-agent/media"
chmod 0755 "$root"
dpkg-deb --root-owner-group --build "$root" "$output"
