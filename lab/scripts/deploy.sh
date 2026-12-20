#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/env.sh
ssh "$DEPLOY_HOST" 'set -e; uname -a; cat /etc/os-release; ip -br a; ip -d link; ip route; ip route get "${SSH_CONNECTION%% *}"; df -h /; nmcli device; docker compose version; docker ps; ls -d /lib/modules/$(uname -r)/build; for x in make git python3 tcpdump; do command -v "$x"; done'
[[ ${1:-} == apply ]] || exit 0
python3 scripts/hardware.py
ssh "$DEPLOY_HOST" 'ip route get "${SSH_CONNECTION%% *}"' | grep -F "dev $WIFI_IF "
git diff --quiet HEAD -- scripts audioctl src tests admin config compose.yaml Dockerfile docker .env.example .dockerignore
git archive HEAD scripts audioctl src tests admin config compose.yaml Dockerfile docker .env.example .dockerignore | ssh "$DEPLOY_HOST" 'mkdir -p ~/aes67-audio-server && cd ~/aes67-audio-server && tar xf -'
ssh "$DEPLOY_HOST" 'set -e
 cd ~/aes67-audio-server
 umask 077
 cat >state-env.tmp
 if test -d state/network; then cmp state/network/config state-env.tmp; fi
 if test -f .env && ! cmp -s .env state-env.tmp; then cp .env .env.before-$(date +%s); fi
 mv state-env.tmp .env' <.env
ssh -t "$DEPLOY_HOST" 'set -e; cd ~/aes67-audio-server; ./audioctl install; ./audioctl stop; ./audioctl network-apply; if ! grep -qx MODE=single .env; then ./audioctl start || { ./audioctl rollback; exit 1; }; fi'
