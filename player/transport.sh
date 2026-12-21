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
python3 - "$pid" <<'PY'
import json,os,time,sys,urllib.request
from pathlib import Path
path=Path('/transport/state/ptp.lock')
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
while True:
 os.kill(int(sys.argv[1]),0)
 try:
  with opener.open('http://127.0.0.1:18067/api/ptp/status',timeout=1) as response:
   locked=json.load(response)['status']=='locked'
 except Exception:locked=False
 tmp=path.with_suffix('.new')
 tmp.write_text(str(int(time.time()) if locked else 0))
 tmp.replace(path)
 time.sleep(1)
PY
