#!/bin/bash
# Foreground monitoring, durable bounded pcap, JSON snapshots and anomaly context.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
[[ ${1:-} =~ ^(1|24|26|72)h$ ]]
duration=$((BASH_REMATCH[1]*3600))
extra=()
if [[ -f state/bench/owner && -e /etc/a67-disposable-vm ]]; then
 eval "$(python3 scripts/settings.py --lab)"
 name=$(docker compose -p a67bench -f compose.yaml -f docker/lab.yaml ps -q audio)
 extra=(--receiver)
else
 name=$(docker compose ps -q audio)
fi
[[ -n $name ]]
dir="state/observations-$(date +%s)"
mkdir -m 700 "$dir"
echo "$dir"
runner=(env)
if ((EUID!=0)); then runner=(sudo env); fi
"${runner[@]}" AUDIO_IF="$AUDIO_IF" MULTICAST_ADDRESS="$MULTICAST_ADDRESS" RTP_PORT="$RTP_PORT" python3 tools/watch.py "$duration" "$dir" --container "$name" "${extra[@]}"
python3 tools/report.py "$dir"
