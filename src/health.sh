#!/bin/bash
set -eo pipefail
curl -fsS --max-time 2 http://127.0.0.1:18067/api/ptp/status | grep -E '"status": *"locked"'
grep -q RUNNING /alsa-status
