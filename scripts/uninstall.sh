#!/bin/bash
set -e
cd "$(dirname "$0")/.."
docker compose down
if [[ -d /sys/module/MergingRavennaALSA ]]; then
 sudo rmmod MergingRavennaALSA
fi
