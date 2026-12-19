#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
if [[ "$2" != off ]]; then docker compose exec -T audio bash /app/health.sh; fi
docker compose exec -T audio python3 /app/tones.py "$1" "$2"
