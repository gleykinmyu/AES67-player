#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source .env
tmp=$(mktemp -d)
trap 'rm -f "$tmp/aes67-panel.socket" "$tmp/monitor"; rmdir "$tmp"' EXIT
python3 - "$PANEL_IP" "${BACKUP_PANEL_IP:-}" >"$tmp/aes67-panel.socket" <<'PY'
import ipaddress,sys
print('[Unit]\nDescription=AES67 control listeners\n[Socket]')
for value in dict.fromkeys(filter(None,sys.argv[1:])):
    ip=ipaddress.IPv4Address(value)
    if ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise ValueError('Specify a unicast management address')
    print(f'ListenStream={ip}:8067')
print('FreeBind=yes\n[Install]\nWantedBy=sockets.target')
PY
printf 'PANEL_URL=http://%s:8067/\n' "$PANEL_IP" >"$tmp/monitor"
test -x /usr/lib/systemd/systemd-socket-proxyd
sudo install -D -m 0644 tools/host_health.py /usr/local/lib/aes67/host_health.py
sudo install -m 0600 "$tmp/monitor" /etc/default/aes67-host-health
sudo install -m 0644 "$tmp/aes67-panel.socket" deploy/aes67-panel.service tools/aes67-host-health.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable aes67-panel.socket aes67-host-health.service
sudo systemctl stop aes67-panel.service aes67-panel.socket
sudo systemctl start aes67-panel.socket
sudo systemctl restart aes67-host-health.service
