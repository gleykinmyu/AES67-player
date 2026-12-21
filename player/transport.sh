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
python3 - "$pid" <<'PY' &
import json, os, sys, time, urllib.request
from pathlib import Path

pid = int(sys.argv[1])
stamp = Path("/transport/state/ptp.lock")
tmp = stamp.with_suffix(".new")
client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
while True:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        break
    value = 0
    try:
        with client.open("http://127.0.0.1:18067/api/ptp/status", timeout=1) as response:
            if json.load(response).get("status") == "locked":
                value = int(time.time())
    except (OSError, ValueError, AttributeError):
        pass
    tmp.write_text(f"{value}\n")
    tmp.replace(stamp)
    time.sleep(1)
PY
wait -n || true
exit 1
