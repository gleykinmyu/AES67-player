#!/bin/bash
set -euo pipefail
uuid=${1:-}
[[ $EUID == 0 && $uuid =~ ^[a-fA-F0-9-]{4,64}$ ]]
config=/etc/aes67-player/usb.conf
if [[ -e $config ]] && ! grep -Fxq "PLAYER_USB_UUID=$uuid" "$config"; then
    echo "UUID уже настроен. Сначала штатно извлеките прежний носитель и сохраните настройки" >&2
    exit 1
fi
if [[ ${2:-} == --check ]]; then exit 0; fi
unit=$(systemd-escape --path --suffix=device "/dev/disk/by-uuid/$uuid")
install -d -m0755 /etc/systemd/system/player-usb.service.d
printf '[Unit]\nBindsTo=%s\nAfter=%s\n' "$unit" "$unit" >/etc/systemd/system/player-usb.service.d/device.conf
printf 'ACTION=="add", SUBSYSTEM=="block", ENV{ID_FS_UUID}=="%s", TAG+="systemd", ENV{SYSTEMD_WANTS}+="player-usb.service"\n' "$uuid" >/etc/udev/rules.d/95-player-usb.rules
printf 'PLAYER_USB_UUID=%s\n' "$uuid" >"$config"
systemctl daemon-reload
udevadm control --reload
systemctl enable --now player-media-root.service
if [[ -b /dev/disk/by-uuid/$uuid ]]; then systemctl start player-usb.service; fi
