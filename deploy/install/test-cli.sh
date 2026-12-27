#!/bin/bash
# Run with bash. All service and hardware interactions are excluded.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$(mktemp -d)
trap 'rm -rf -- "$root"' EXIT
cp audioctl "$root"
source deploy/install/prepare.sh
cd "$root"
mkdir -p state/v1/data
base=state/v1

# A legacy database must be caught before invoking Docker.
docker() { exit 101; }
touch state/v1/data/library.db
if (guard_install); then exit 1; else [[ $? == 2 ]]; fi

export PLAYER_UID=65532 PLAYER_GID=65532 PLAYER_VERSION=v2-test PLAYER_AGENT=1
export PLAYER_BIND=127.0.0.1 PLAYER_ORIGIN=https://localhost:8443 PLAYER_USB_UUID=ABCD
unset PLAYER_USB_ROOT
save_install
unset PLAYER_AGENT PLAYER_USB_UUID
printf 'CARD=3\nAUDIO_GID=29\nAUDIO_IF=lab0.20\n' >state/live.env
files=$(bash audioctl config-files)
[[ $files == $'player/compose.yaml\nplayer/agent.yaml\nplayer/usb-late.yaml' ]]
[[ $(bash audioctl config-files-live) == "$files"$'\nplayer/live.yaml' ]]
mkdir -p state/fc21/driver
touch state/fc21/driver/MergingRavennaALSA.ko
[[ $(bash audioctl config-files-live) == "$files"$'\nplayer/live.yaml\nplayer/ptp-only.yaml\nplayer/render-rr.yaml' ]]
[[ $(bash audioctl config-files) == "$files" ]]
if WINDOW_CONFIRMED=no bash audioctl live-start vlan; then exit 1; fi
# An ignored or sourced settings file must not execute shell code.
printf '%s\n' 'INJECT=$(touch injected)' >>state/install.env
if bash audioctl config-files; then exit 1; fi
[[ ! -e injected ]]
echo 'PASS · настройки установки и профили Compose'
