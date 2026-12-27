#!/bin/bash
set -eu
cd "$(dirname "$0")"
case "${1:-}" in
    --batch) exec ./audioctl install ;;
    --wizard) ;;
    "")
        if [[ ! -t 0 || ! -t 1 || -n ${PLAYER_BIND:-} || -n ${PLAYER_PREBUILT:-} ||
              ( -e state/install.env && ! -e state/wizard.json ) ]]; then
            exec ./audioctl install
        fi ;;
    *) echo "Использование: sudo ./install.sh [--wizard | --batch]" >&2; exit 2 ;;
esac
exec /usr/bin/python3 -B -m deploy.install.wizard
