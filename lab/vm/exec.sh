#!/bin/bash
set -eu
cd "$(dirname "$0")/../state/vm/exchange"
[[ -s boot && -d ../running && ! -e request ]]
mkdir busy
trap 'rmdir busy' EXIT
rm -f "done"
cat >request.tmp
mv request.tmp request
until [[ -s "done" ]]; do sleep 1; [[ -d ../running ]] || exit 1; done
cat reply
exit "$(cat "done")"
