#!/bin/bash
cd "$(dirname "$0")/.." || exit
docker compose ps -a
curl -fsS http://127.0.0.1:18067/api/ptp/status
echo
cat /proc/asound/RAVENNA/pcm0p/sub0/{status,hw_params}
docker compose logs --tail 15
