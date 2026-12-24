#!/bin/sh
# The engine image has no Python. /proc/uptime uses CLOCK_BOOTTIME in cs.
set -eu
last=0
previous=0
count=0
echo "Ожидание 12 последовательных подтверждений PTP"
while :; do
    stamp=0
    seq=0
    extra=
    if [ -r /data/transport/ptp.boot ]; then
        read -r stamp seq extra < /data/transport/ptp.boot || stamp=0
        if [ -n "$extra" ]; then stamp=0; fi
    fi
    for field in "$stamp" "$seq"; do
        case "$field" in ''|0*|*[!0-9]*|?????????????*) stamp=0 ;; esac
    done
    read -r uptime rest < /proc/uptime
    now=$((${uptime%.*} * 100 + 1${uptime#*.} - 100))
    if [ "$stamp" -eq 0 ] || [ "$stamp" -gt "$now" ] || [ "$((now - stamp))" -gt 200 ]; then
        count=0
        last=0
        previous=0
    elif [ "$stamp" != "$last" ] || [ "$seq" != "$previous" ]; then
        if [ "$seq" -ne "$((previous + 1))" ] || [ "$stamp" -le "$last" ] || [ "$((stamp - last))" -gt 200 ]; then
            count=0
        fi
        count=$((count + 1))
        last=$stamp
        previous=$seq
        if [ "$count" -ge 12 ]; then
            echo "PTP стабилен, запуск ALSA"
            exec /usr/local/bin/runtime "$@"
        fi
    fi
    sleep 0.2
done
