#!/bin/bash
set -e
cd "$(dirname "$0")/.."
while read -r id; do
 grep -Fxq "$id" state/running.before && docker start "$id"
done < state/stopped.log
