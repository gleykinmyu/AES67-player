#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p state
[[ -f .env ]] || cp .env.example .env
rev=28ad64f0fa9ed6d8f4b469afd322398346a5b53c
if [[ ! -d state/up ]]; then
 git init -q state/up
 git -C state/up fetch --depth 1 https://github.com/bondagit/aes67-linux-daemon "$rev"
 git -C state/up checkout --detach FETCH_HEAD
fi
[[ $(git -C state/up rev-parse HEAD) == "$rev" ]]
git -C state/up submodule update --init --recursive --depth 1
driver=state/up/3rdparty/ravenna-alsa-lkm/driver
make -C "$driver" -j3
docker compose build
if [[ ! -d /sys/module/MergingRavennaALSA ]]; then
 sudo modprobe snd_pcm
 sudo insmod "$driver/MergingRavennaALSA.ko"
fi
