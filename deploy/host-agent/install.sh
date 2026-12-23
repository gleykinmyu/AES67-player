#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $EUID == 0 && ${1:-} =~ ^[1-9][0-9]*$ && ${2:-} =~ ^[1-9][0-9]*$ ]]
file=/etc/aes67-player/agent.conf
if [[ -e /etc/systemd/system/player-agent.service ||
      -e /etc/systemd/system/aes67-player-host-agent.service ]] ||
   systemctl is-active --quiet aes67-player-host-agent.service ||
   systemctl is-enabled --quiet aes67-player-host-agent.service ||
   { [[ -e /run/player-agent/host.sock ]] && ! systemctl is-active --quiet player-agent.service; }; then
    echo "Обнаружен другой Host Agent. Сначала сохраните прежнюю установку и согласуйте переключение по docs/host.md" >&2
    exit 1
fi
if [[ -e $file ]]; then
    if ! grep -Fxq "CONTROL_UID=$1" "$file" || ! grep -Fxq "CONTROL_GID=$2" "$file"; then
        echo "UID или GID Control не совпадает с настройками Host Agent" >&2
        exit 1
    fi
fi
if [[ ${3:-} == --check ]]; then exit 0; fi
if [[ ! -e $file ]]; then
    install -d -m0750 /etc/aes67-player
    (umask 077; printf 'CONTROL_UID=%s\nCONTROL_GID=%s\nAUDIO_INTERFACES=\nHOST_ACTIONS=\n' "$1" "$2" >"$file")
fi
sh deploy/host-agent/build.sh
apt-get install -y --no-install-recommends --reinstall ./state/player-host-agent.deb
systemctl daemon-reload
systemctl enable player-agent.service
systemctl restart player-agent.service
for attempt in {1..50}; do
    if systemctl is-active --quiet player-agent.service && [[ -S /run/player-agent/host.sock ]]; then
        exit 0
    fi
    sleep 0.2
done
echo "Служба хоста не открыла сокет" >&2
exit 1
