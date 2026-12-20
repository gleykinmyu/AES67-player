#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
[[ ${1:-} == --confirm && -f state/vm/owned && ! -e state/vm/running && ! -L state/vm ]]
rm -rf state/vm
