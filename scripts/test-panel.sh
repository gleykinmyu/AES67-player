#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec sh experiments/eight/test.sh
