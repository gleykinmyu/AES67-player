#!/bin/bash
# One-time migration from the original AES67 pilot unit. Never modify networking.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
[[ $EUID == 0 ]]
old=aes67-player-host-agent.service
new=player-agent.service
unit=/etc/systemd/system/$old
conf=/etc/aes67-player/agent.conf
backup=/var/backups/aes67-player/pre-deb
restore() {
    [[ -f "$backup/$old" && -f "$backup/agent.conf" ]]
    (cd "$backup"; sha256sum --quiet -c SHA256SUMS)
    cmp -s "$backup/host_agent.py" /usr/local/lib/aes67-player/host_agent.py || return 1
    systemctl disable --now "$new" || true
    install -m0644 "$backup/$old" "$unit"
    install -m0600 "$backup/agent.conf" "$conf"
    systemctl daemon-reload
    systemctl enable --now "$old"
    systemctl is-active --quiet "$old"
}
if [[ ${1:-} == revert ]]; then
    restore
    exit
fi
[[ ${1:-} == install && -f "$unit" && ! -L "$unit" && -f "$conf" && ! -L "$conf" ]]
[[ ! -e /etc/systemd/system/player-agent.service ]]
systemctl is-active --quiet "$old"
systemctl is-enabled --quiet "$old"
[[ -z $(systemctl show "$old" -p DropInPaths --value) ]]
uid=$(docker inspect -f '{{.Config.User}}' aes67-v1-control-1)
[[ $uid =~ ^([1-9][0-9]*):([1-9][0-9]*)$ ]]
user=${BASH_REMATCH[1]}
group=${BASH_REMATCH[2]}
grep -Fxq "CONTROL_UID=$user" "$conf"
grep -Fxq "CONTROL_GID=$group" "$conf"
[[ -f state/player-host-agent.deb ]]
[[ $(dpkg-deb -f state/player-host-agent.deb Package) == player-host-agent ]]
[[ $(dpkg-deb -f state/player-host-agent.deb Version) == '2.0.0~dev2' ]]
prior=$(dpkg-query -W -f='${Version}' player-host-agent 2>/dev/null || true)
[[ -z $prior || $prior == '2.0.0~dev2' ]]
if [[ ! -e "$backup" ]]; then
    install -d -m0700 "$backup"
    cp -p "$unit" "$conf" /usr/local/lib/aes67-player/host_agent.py "$backup/"
    (cd "$backup"; sha256sum "$old" agent.conf host_agent.py > SHA256SUMS)
else
    cmp "$backup/$old" "$unit"
    cmp "$backup/agent.conf" "$conf"
    cmp "$backup/host_agent.py" /usr/local/lib/aes67-player/host_agent.py
fi
(cd "$backup"; sha256sum --quiet -c SHA256SUMS)
inode=$(stat -c %i /run/player-agent)
# Install dependencies while the old service still owns its socket.
apt-get install --no-upgrade --no-remove --no-install-recommends -y ./state/player-host-agent.deb
trap 'trap - ERR; restore; exit 1' ERR
systemctl disable --now "$old"
mv "$unit" "$backup/inactive.service"
systemctl daemon-reload
systemctl enable --now "$new"
for i in {1..50}; do
    if systemctl is-active --quiet "$new" && [[ -S /run/player-agent/host.sock ]]; then
        if setpriv --reuid "$user" --regid "$group" --clear-groups python3 -IB - <<'PY'
import json,socket
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(10)
    s.connect("/run/player-agent/host.sock")
    s.sendall(b'{"version":1,"op":"status"}\n')
    response=json.loads(s.makefile("rb").readline(65536))
    if response.get("version")!=1 or "interfaces" not in response:
        raise RuntimeError("HOST_AGENT")
PY
        then
            trap - ERR
            if [[ $inode != $(stat -c %i /run/player-agent) ]]; then
                echo "Каталог сокета изменился, пересоздайте Control при переключении."
            fi
            echo "Host Agent установлен. После переключения проверьте доступность из Control."
            exit 0
        fi
    fi
    sleep 0.2
done
false
