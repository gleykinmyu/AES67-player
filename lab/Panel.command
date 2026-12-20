#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [[ -f state/Звонки.html ]]; then open "$PWD/state/Звонки.html"; else
 source scripts/env.sh
 open "http://$PANEL_IP:$PANEL_PORT/"
fi
