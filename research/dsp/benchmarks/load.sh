#!/bin/bash
set -eu
mkdir -p results
runs=("1 1 1" "1 8 1" "8 8 2" "16 8 2" "16 8 8")
if [ "$(uname -m)" = x86_64 ];then runs+=("32 8 2" "32 16 2" "64 32 2");fi
first=yes
for run in "${runs[@]}";do
 read -r s c w <<< "$run"
 release/engine "$s" "$c" "${1:-10}" "$w" B >results/current.csv
 if [ "$first" = yes ];then head -1 results/current.csv >results/load.csv;first=no;fi
 tail -1 results/current.csv >>results/load.csv
done
rm -f results/current.csv
