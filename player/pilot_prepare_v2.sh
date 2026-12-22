#!/usr/bin/env bash
# Prepare the local v1 pilot without altering the live data or containers.
set -euo pipefail
umask 077
version=${1:?release commit}
revision=${2:?active revision}
draft=${3:?draft version}
[[ $version =~ ^[a-f0-9]{7,40}$ && $revision =~ ^[0-9]+$ && $draft =~ ^[0-9]+$ ]]
stage="$PWD/step4/release-$version"
src="$PWD/state/v1/data"
test -f "$src/admin.hash"
test -f "$src/library.db"
test -f "$src/events.db"
test -d "$src/media"
test -f step4/package/player/wait_live.py
for setting in mqtt.json tokens.json bootstrap.json; do
  if test -e "$src/$setting"; then
    echo "Requires separate integration or storage migration: $setting" >&2
    exit 1
  fi
done
test -z "$(find "$src/media" -type l -print -quit)"
control="local/player-control:v2-$version"
engine="local/player-runtime:v2-$version"
for image in "$engine" "$control"; do
  docker image inspect --format '{{.Id}}' "$image"
done
mkdir "$stage" "$stage/data" "$stage/data/ram" "$stage/data/transport"
python3 -B - "$stage" <<'PY'
import sqlite3,sys,pathlib
stage=pathlib.Path(sys.argv[1])
for name,path in [('library.db',stage/'source.db'),('events.db',stage/'data/events.db')]:
    with sqlite3.connect('file:state/v1/data/'+name+'?mode=ro',uri=True) as source, sqlite3.connect(path) as dest:
        source.backup(dest)
        dest.execute('pragma journal_mode=delete')
        if dest.execute('pragma integrity_check').fetchone()!=('ok',):
            raise SystemExit("Database integrity check failed")
PY
cp -p "$src/admin.hash" "$stage/data/"
cp -a "$src/media" "$stage/data/"
args=(--network none --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp:rw,mode=1777 --cap-drop ALL --security-opt=no-new-privileges)
docker run --rm "${args[@]}" -v "$stage:/stage" --entrypoint python "$control" -B -m player.store_v2 migrate /stage/source.db /stage/data/library.db --revision "$revision" --draft "$draft" --media-root /stage/data
args+=(-v "$stage/data:/data")
probe=$(docker run -d --rm "${args[@]}" "$engine" null)
trap 'docker stop -t 8 "$probe" >/dev/null || true' EXIT
for i in {1..30}; do
  test ! -S "$stage/data/runtime.sock" || break
  sleep 1
done
docker run -i --rm "${args[@]}" -e PLAYER_HOME=/data -e PLAYER_V2=1 --entrypoint python "$control" -B - "$revision" <<'PY'
import sys
from player.web import create
service=create().state.service
if service.doc.model_dump()!=service.draft()["document"]:
    raise SystemExit("Review pending draft before switching")
if any(p.startup!="stop" or any(t.storage!="media" for t in p.tracks) for p in service.doc.players):
    raise SystemExit("Review autostart or external media before switching")
s=service.state()
if not (s["revision"]==int(sys.argv[1]) and s["players"] and s["ready"]
        and s["ptp"]=="disabled" and not s["degraded"] and not s["fallback"]
        and all(p["status"]=="stopped" for p in s["players"].values())):
    raise SystemExit("Isolated preflight failed")
print("Validated revision",s["revision"],"players",list(s["players"]))
PY
