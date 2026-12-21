#!/bin/bash
set -eu
mkdir -p results
export JOBS=2
ulimit -c 0
for pair in san:address,undefined santhread:thread; do
 dir=${pair%:*}
 flags="-O1 -g1 -fno-omit-frame-pointer -fsanitize=${pair#*:}"
 link=""
 if [ "$dir" = santhread ];then link=-no-pie;fi
 nice -n 10 bash scripts/build.sh "$dir" Debug "-DCMAKE_EXE_LINKER_FLAGS=$link" "-DCMAKE_C_FLAGS_DEBUG=$flags" "-DCMAKE_CXX_FLAGS_DEBUG=$flags" >"$dir.log" 2>&1 || { tail -8 "$dir.log";continue; }
 export ASAN_OPTIONS=detect_leaks=1
 export UBSAN_OPTIONS=print_stacktrace=1
 export TSAN_OPTIONS=halt_on_error=1
 {
  if [ "$dir" = san ];then
    "$dir/test" && echo test-ok || echo "test-code=$?"
    "$dir/decode" lsp inputs/range.wav && echo decode-ok || echo "decode-code=$?"
    "$dir/decode" ebu inputs/ref.flac && echo ebu-ok || echo "ebu-code=$?"
  fi
  "$dir/engine" 16 8 5 && echo engine-ok || echo "engine-code=$?"
 } >"$dir.out" 2>&1
 grep -E 'runtime error|^SUMMARY:|^FATAL:|^WARNING:|^==.*ERROR:|^([a-z]+)-(ok|code)' "$dir.out" | head -32 > "results/$dir.txt"
done
# Retry only startup mapping failures. Never discard a TSan race report.
if grep -q 'unexpected memory mapping' santhread.out;then
 for i in {1..5};do
  if santhread/engine 16 8 5 2 P >"thread$i.out" 2>&1;then
    cp "thread$i.out" results/thread-retry.csv
    break
  fi
  grep -q 'unexpected memory mapping' "thread$i.out" || { head -12 "thread$i.out";exit 1; }
 done
fi
