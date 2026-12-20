#!/bin/sh
set -eu
cd "$(dirname "$0")"
for n in 4 8; do AUDIO_CHANNELS=$n python3 -B test_channels.py; done
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges -e AUDIO_CHANNELS=8 --tmpfs /control --tmpfs /music --tmpfs /media --tmpfs /run/audio -v "$PWD/src:/test/src:ro" -v "$PWD/admin:/test/admin:ro" -v "$PWD/test_ws8.py:/test/check.py:ro" --user 0:0 --entrypoint python3 local/aes67-control:ws1 -B /test/check.py
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges -e AUDIO_CHANNELS=8 --user 1000:1000 -v "$PWD/src:/test/src:ro" -v "$PWD/test_null.py:/test/check.py:ro" --entrypoint python3 local/aes67:28ad64f -B /test/check.py
