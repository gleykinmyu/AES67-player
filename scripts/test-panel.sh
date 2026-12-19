#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
docker run --rm --network none --cap-drop ALL --tmpfs /music --tmpfs /control --tmpfs /run/audio \
 -v "$PWD/src:/app:ro" -v "$PWD/admin:/panel:ro" -v "$PWD/state/media:/media:ro" \
 -v "$PWD/tests:/tests:ro" --entrypoint /usr/bin/python3 local/aes67:28ad64f -B /tests/panel.py
