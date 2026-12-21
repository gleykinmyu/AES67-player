#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
dir=work/soak
case "$1" in
start)
  case "$2" in 30m|1h|8h|26h|72h) ;; *) exit 2;; esac
  sec=$(("${2%?}" * 3600))
  if [ "$2" = 30m ]; then sec=1800; fi
  mkdir -p work
  run=$(mktemp -d work/soak.XXXXXXXX)
  if ! mkdir "$dir"; then rmdir "$run"; echo "Check work/soak first"; exit 1; fi
  echo "$run" > "$dir/current"
  nohup bash -c 'ulimit -f 1024; exec python3 tests/continuous.py serve ma "$1" "$2"' _ "$sec" "$run" >"$run/log" 2>&1 </dev/null &
  echo "$!" > "$dir/pid"; echo "$run";;
status|stop|results)
  run=$(cat "$dir/current")
  if [ "$1" = results ]; then cat "$run/latest.json"; exit; fi
  if [ -f "$run/latest.json" ] && kill -0 "$(cat "$dir/pid")" 2>/dev/null; then python3 tests/continuous.py client "$run" "$1"; fi
  if ! kill -0 "$(cat "$dir/pid")" 2>/dev/null; then
    echo "finished: $run"
    mv "$dir" "$run/metadata"
  fi;;
*) exit 2;;
esac
