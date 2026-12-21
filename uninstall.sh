#!/bin/bash
set -eu
cd "$(dirname "$0")"
[[ ${WINDOW_CONFIRMED:-} == yes ]] || { echo "Подтвердите окно обслуживания";exit 2; }
CARD="${CARD:-0}" AUDIO_GID="${AUDIO_GID:-0}" AUDIO_IF="${AUDIO_IF:-unused}" docker compose -p aes67-v1 -f player/compose.yaml -f player/live.yaml --profile broker down
echo "Данные сохранены в state/v1"
