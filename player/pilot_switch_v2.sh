#!/usr/bin/env bash
# Run from the installed pilot root. Requires a preflighted release directory.
set -euo pipefail
umask 077
version=${1:?release commit}
[[ $version =~ ^[a-f0-9]{7,40}$ ]]
stage="$PWD/step4/release-$version"
data="$PWD/state/v1/data"
old="$stage/v1-backup"
before="$stage/before"
test -d "$stage"
test -d "$data"
test ! -L "$data"
test -f player/.env
exec 9>"$stage/switch.lock"
flock -n 9
export CARD="${CARD:-2}" AUDIO_IF="$(cat nic)" PLAYER_HOME="$data"
export AUDIO_GID="$(stat -c %g "/dev/snd/pcmC${CARD}D0p")"
compose=(docker compose -p aes67-v1 -f player/compose.yaml -f player/live.yaml)
load_env() {
  set -a
  source player/.env
  set +a
}
load_env
transport=$("${compose[@]}" ps -q aes67)
test -n "$transport"
rollback() {
  trap - EXIT
  set -e
  echo "Restoring previous runtime and data"
  "${compose[@]}" stop control engine
  if test -d "$old"; then
    if test -d "$data"; then
      test ! -e "$stage/v2-failed"
      mv -T "$data" "$stage/v2-failed"
    fi
    mv -T "$old" "$data"
  fi
  cp -p "$before"/{compose.yaml,.env,wait_live.py} player/
  unset PLAYER_V2
  load_env
  "${compose[@]}" up -d --no-deps --no-build engine control
  python3 -B -m player.wait_live "$("${compose[@]}" ps -q engine)" "$transport"
  echo "Restored"
}
check_idle() {
python3 -B - "$1" <<'PY'
import sys
from player.ipc import call
s=call("status")
voices=s[sys.argv[1]]
if not (s["ready"] and s["ptp"]=="locked" and not s["generator"]
        and not s["degraded"] and not s["fallback"] and voices
        and all(v["status"]=="stopped" for v in voices.values())):
    raise SystemExit("Runtime not idle or not ready")
print("idle",s["revision"],len(voices),s["xruns"],s["drops"])
PY
}
if [[ ${2:-} == rollback ]]; then
  test -d "$old"
  test -f "$before/.env"
  check_idle players
  rollback
  exit 0
fi
test ! -e "$before"
test ! -e "$old"
test ! -e "$stage/v2-failed"
test -f "$stage/data/active"
test -f "$stage/data/library.db"
test -f "$stage/source.db"
test -S /run/player-agent/host.sock
test -L /run/player-telemetry || test -d /run/player-telemetry
for target in runtime control; do
  docker image inspect "local/player-$target:v2-$version" --format '{{.Id}}'
done
check_idle blocks
diff -qr "$data/media" "$stage/data/media"
cmp "$data/admin.hash" "$stage/data/admin.hash"
mkdir "$before"
cp -p player/{compose.yaml,.env,wait_live.py} "$before/"
python3 -B - "$stage" "$version" <<'PY'
from pathlib import Path
import re,sys
stage=Path(sys.argv[1])
tag="v2-"+sys.argv[2]
src=Path("player/compose.yaml").read_text()
cert="      - ../state/v1/cert:/cert:ro"
assert src.count(cert)==1 and "/run/player-" not in src and "PLAYER_V2:" not in src
out,n=re.subn(r"image: local/player-control:[^\s]+","image: local/player-control:"+tag,src)
assert n==1
(stage/"compose.yaml").write_text(out.replace(cert,cert+"\n      - /run/player-agent:/run/player-agent:ro\n      - /run/player-telemetry:/run/player-telemetry:ro"))
env=Path("player/.env").read_text()
env,n=re.subn(r"(?m)^PLAYER_VERSION=.*$","PLAYER_VERSION="+tag,env)
assert n==1 and "PLAYER_V2=" not in env
(stage/".env").write_text(env.rstrip()+"\nPLAYER_V2=1\n")
PY
# A failed check after this point always brings back the original pair.
trap 'rc=$?; rollback; exit "$rc"' EXIT
"${compose[@]}" stop control
check_idle blocks
python3 -B - "$stage" <<'PY'
import sqlite3,sys,pathlib
stage=pathlib.Path(sys.argv[1])
def db(p):
    return sqlite3.connect("file:"+str(p)+"?mode=ro",uri=True)
with db("state/v1/data/library.db") as a, db(stage/"source.db") as b:
    if list(a.iterdump()) != list(b.iterdump()):
        raise SystemExit("Original database changed since snapshot")
with db("state/v1/data/events.db") as a, sqlite3.connect(stage/"data/events.db") as b:
    a.backup(b)
PY
cmp "$data/admin.hash" "$stage/data/admin.hash"
"${compose[@]}" stop engine
mv -T "$data" "$old"
mv -T "$stage/data" "$data"
cp -p "$stage"/{compose.yaml,.env} step4/package/player/wait_live.py player/
load_env
"${compose[@]}" config --quiet
"${compose[@]}" up -d --no-deps --no-build engine control
python3 -B -m player.wait_live "$("${compose[@]}" ps -q engine)" "$transport"
test "$transport" = "$("${compose[@]}" ps -q aes67)"
python3 -B - <<'PY'
import time
from player.ipc import call
s=call("status")
time.sleep(3)
t=call("status")
assert t["frame"]>s["frame"] and t["installationId"] and t["players"]
print("frames advanced",t["frame"]-s["frame"],"players",list(t["players"]))
PY
check_idle players
trap - EXIT
echo "Switch complete"
