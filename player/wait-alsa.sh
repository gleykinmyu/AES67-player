#!/bin/sh
# The transport replaces this file once per PTP poll. Never count a read twice.
set -eu
last=0
count=0
echo "Ожидание устойчивой синхронизации PTP"
while [ "$count" -lt 12 ]; do
    stamp=0
    if [ -r /data/transport/ptp.lock ]; then
        read -r stamp < /data/transport/ptp.lock || stamp=0
    fi
    case "$stamp" in ''|0*|*[!0-9]*|????????????*) stamp=0 ;; esac
    now=$(date +%s)
    if [ "$stamp" -eq 0 ] || [ "$stamp" -gt "$now" ] || [ "$((now - stamp))" -gt 2 ]; then
        last=0
        count=0
    elif [ "$stamp" != "$last" ]; then
        if [ "$stamp" -lt "$last" ] || [ "$((stamp - last))" -gt 2 ]; then
            count=0
        fi
        last=$stamp
        count=$((count + 1))
    fi
    if [ "$count" -lt 12 ]; then sleep 0.2; fi
done
echo "PTP стабилен, запуск ALSA"
exec /usr/local/bin/runtime "$@"
