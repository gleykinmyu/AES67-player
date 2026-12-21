#!/bin/bash
set -eu
set -- "${1:-2}"
case "$1" in 2|24|72) ;; *) exit 2;; esac
mkdir -p results
exec release/engine 16 8 $(($1*3600)) 2 B > "results/soak-$1.csv"
