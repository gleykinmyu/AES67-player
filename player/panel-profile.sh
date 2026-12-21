#!/bin/bash
# Installed as root. Only switch monitoring and the retired HTTP proxy.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 && $# == 1 ]] || exit 2
cfg=/etc/aes67-player/panel-profiles
units=/etc/systemd/system
drop="$units/aes67-host-health.service.d/50-player-v1.conf"
legacy=(aes67-panel.socket aes67-panel.service)
check_files() {
  for name in "${legacy[@]}"; do
    test -s "$cfg/$name"
    if [[ -e $units/$name ]]; then cmp "$cfg/$name" "$units/$name"; fi
  done
  test -s "$cfg/v1.conf"
  test -s "$cfg/v1.env"
  test -s /usr/local/lib/aes67/v1.crt
  test -s /usr/local/lib/aes67/host_health_v1.py
  if [[ -e $drop ]]; then cmp "$cfg/v1.conf" "$drop"; fi
}
case "$1" in
  check) check_files ;;
  v1)
    check_files
    install -D -m 0644 "$cfg/v1.conf" "$drop"
    systemctl daemon-reload
    systemctl restart aes67-host-health.service
    systemctl is-active --quiet aes67-host-health.service
    if [[ -f $units/aes67-panel.socket ]]; then
      systemctl disable --no-reload aes67-panel.socket
      systemctl stop aes67-panel.socket aes67-panel.service
      for name in "${legacy[@]}";do unlink "$units/$name";done
      systemctl daemon-reload
    fi ;;
  legacy)
    check_files
    for name in "${legacy[@]}"; do install -m 0644 "$cfg/$name" "$units/$name"; done
    if [[ -f $drop ]];then unlink "$drop";fi
    systemctl daemon-reload
    systemctl enable --now aes67-panel.socket
    systemctl restart aes67-host-health.service ;;
  *) exit 2 ;;
esac
