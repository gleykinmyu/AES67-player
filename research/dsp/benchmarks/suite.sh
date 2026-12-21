#!/bin/bash
set -eu
dir=${1:-release}
iterations=${2:-1500}
mkdir -p results
{
echo mode,frames,iterations,stage,cpu_pct,threads,maxrss_kib,init_ms,p50_us,p95_us,p99_us,p999_us,max_us,over,alloc,free,mutex,check
for mode in A B C D; do
 for n in 48 96 240 480 960 1920;do
  for test in -1 -2;do "$dir/bench" "$mode" "$n" "$iterations" "$test";done
 done
 "$dir/bench" "$mode" 480 "$iterations" -3
done
for test in {0..8};do "$dir/bench" B 480 "$iterations" "$test";done
} >results/"$dir"-bench.csv
