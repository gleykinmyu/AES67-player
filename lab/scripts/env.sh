# shellcheck shell=bash
settings=$(python3 scripts/settings.py) || exit 1
eval "$settings"
