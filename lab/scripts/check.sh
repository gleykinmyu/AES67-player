#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
unset PYTHONOPTIMIZE MULTICAST_ADDRESS RTP_PORT PTP_DOMAIN SOURCE_NAME MAX_JITTER_MS
for path in audioctl scripts/*.sh src/*.sh vm/*.sh tests/*/*.sh; do bash -n "$path"; done
export PYTHONPYCACHEPREFIX="$PWD/state/cache"
python3 -m compileall -q src scripts tests admin tools
python3 tests/audio.py
python3 tests/fixture.py
python3 tests/timestamp/check.py
python3 tests/timestamp/check_capture.py
python3 tests/timestamp/check_report.py
python3 tests/timestamp/check_watch.py
python3 tests/ptp/host_health.py
python3 tests/offline.py
if [[ -f state/media/1.wav && -f state/media/2.wav && -f state/media/3.wav ]]; then
 python3 tests/voices.py
else
 echo 'NOT TESTED optional bells'
fi
if python3 -c 'import yaml' 2>/dev/null; then
 python3 - <<'PY'
import yaml
services=yaml.safe_load(open('compose.yaml'))['services']
for name,svc in services.items():
    assert not svc.get('privileged') and svc['cap_drop']==['ALL']
    assert not set(svc.get('cap_add',[]))-{'NET_RAW','NET_BIND_SERVICE'}
    if name in ('rx','gm'):
        assert svc['network_mode']=='none'
print('PASS YAML and capability policy')
PY
fi
if command -v docker >/dev/null; then
 compose=(docker compose)
elif [[ $(uname -sm) == 'Darwin arm64' && -x state/docker-compose-darwin-aarch64 ]]; then
 compose=(state/docker-compose-darwin-aarch64)
else
 echo 'BLOCKED Compose config'
 exit 0
fi
for mode in baseline single aes67 dual load; do
 (
  export A67_MODE=$mode
  source scripts/env.sh
  "${compose[@]}" --profile '*' config --format json | python3 tests/compose.py
 )
done
