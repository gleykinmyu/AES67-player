#!/bin/bash
set -eu
cd "$(dirname "$0")/../state/vm"
[[ -f owned && ! -e running ]]
[[ ${1:-offline} == offline || ${1:-offline} == provision || ${1:-offline} == rescue || ${1:-offline} == direct ]]
[[ ! -e exchange/request && ! -e exchange/busy && ! -e force-stop ]] || { echo "Check stale guest state or forced shutdown"; exit 1; }
[[ ${1:-offline} == rescue || ! -e exchange/repair.raw ]]
mkdir running
trap 'rmdir running' EXIT
rm -f shutdown force-stop exchange/boot
./runner "${1:-offline}" >console.log 2>&1
