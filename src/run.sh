#!/bin/bash
set -eu
[[ $AUDIO_IF == eth0 || $AUDIO_IF == eth0.10 || $AUDIO_IF == a67test ]]
cp /config/status.json .
sed "s/@NIC@/$AUDIO_IF/" /config/daemon.conf > daemon.conf
aes67-daemon -a 127.0.0.1 -c daemon.conf &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; exit' TERM INT
until curl -fsS http://127.0.0.1:18067/api/ptp/status 2>/dev/null; do
  kill -0 "$pid"
  sleep 1
done
python3 -u /app/player.py &
wait -n || true
kill -TERM "$pid" || true
wait "$pid" || true
exit 1
