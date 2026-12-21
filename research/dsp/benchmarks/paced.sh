#!/bin/bash
set -eu
{
head -1 results/release-bench.csv
for mode in A B C D;do
 for test in -1 -2;do
  for n in 48 96 240 480 960 1920;do
   it=100
   if [ "$n" = 480 ];then it=1200;fi
   release/bench "$mode" "$n" "$it" "$test" paced
  done
 done
done
} > results/paced.csv
