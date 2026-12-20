#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p state/media
for i in 1 2 3; do
 "${FFMPEG:-ffmpeg}" -v error -nostdin -y -i "$1/${i}zvonok.mp3" -vn -ar 48000 -ac 1 -c:a pcm_s16le "state/media/$i.wav"
done
