#!/bin/bash
set -eu
cd "$(dirname "$0")"
[[ ${WINDOW_CONFIRMED:-} == yes ]] || { echo "Подтвердите окно обслуживания";exit 2; }
docker compose -p aes67-v1 -f player/compose.yaml down
echo "Данные сохранены в state/v1"
