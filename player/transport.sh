#!/bin/bash
set -eu
[[ "$AUDIO_IF" =~ ^[[:alnum:]_-]+(\.[0-9]+)?$ ]]
test -d "/sys/class/net/$AUDIO_IF"
cd /run/audio
cp /config/status.json .
sed "s/@NIC@/$AUDIO_IF/" /config/daemon.conf >daemon.conf
aes67-daemon -a 127.0.0.1 -c daemon.conf &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; exit' TERM INT
stamp=/transport/state/ptp.lock
while kill -0 "$pid" 2>/dev/null; do
  value=0
  if curl --noproxy '*' -fsS --max-time 1 http://127.0.0.1:18067/api/ptp/status 2>/dev/null |
     grep -Eq '"status"[[:space:]]*:[[:space:]]*"locked"'; then
    value=$(date +%s)
  fi
  printf '%s\n' "$value" >"$stamp.new"
  mv "$stamp.new" "$stamp"
  sleep 1
done
exit 1
