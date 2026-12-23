#!/bin/sh
set -eu
case "${1:-}" in
    control|engine|aes67) ;;
    *) exit 2 ;;
esac
id=$(/usr/bin/docker ps -q --filter label=com.docker.compose.project=aes67-v1 \
    --filter "label=com.docker.compose.service=$1" --filter label=com.docker.compose.oneoff=False)
case "$id" in
    ""|*[!a-f0-9]*) exit 1 ;;
esac
exec /usr/bin/docker restart "$id"
