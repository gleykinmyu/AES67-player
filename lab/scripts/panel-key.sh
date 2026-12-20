#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p state/control state/media/music
chmod 770 state/control
if [[ ! -s state/panel.key ]]; then
 umask 077
 python3 -c 'import secrets; print(secrets.token_urlsafe(24))' >state/panel.key
fi
