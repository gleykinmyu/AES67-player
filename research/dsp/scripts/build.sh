#!/bin/bash
set -euo pipefail
dir=${1:-release}
cmake -B "$dir" -DCMAKE_BUILD_TYPE="${2:-Release}" "${@:3}"
cmake --build "$dir" -j "${JOBS:-3}"
