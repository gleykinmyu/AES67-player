#!/bin/bash
set -eu
cd "$(dirname "$0")/../state/vm"
[[ -f owned && -d running ]]
touch shutdown
