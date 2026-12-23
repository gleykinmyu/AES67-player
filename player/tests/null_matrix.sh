#!/usr/bin/env bash
# Private volume. No physical devices, network or installation data.
set -euo pipefail
version=${1:?image tag}
seconds=${2:-60}
probe=$(dirname "$0")/matrix_probe.py
[[ -f "$probe" && $seconds =~ ^[1-9][0-9]{0,4}$ ]] && (( seconds <= 14400 )) || exit 2
[[ $version =~ ^[a-zA-Z0-9_.-]+$ && $EUID -ne 0 ]]
root=$(mktemp -d)
mkdir "$root/media"
touch "$root/.matrix-probe"
args=(--pull never --network none --read-only --cap-drop ALL --security-opt=no-new-privileges
  --user "$(id -u):$(id -g)" -v "$root:/data" --tmpfs /tmp:mode=1777,size=32m)
id=$(docker run -d --rm --ulimit nice=28:28 "${args[@]}" "local/player-runtime:$version" null)
trap 'docker stop -t 8 "$id" >/dev/null; python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$root"' EXIT
docker run -i --rm "${args[@]}" -e PLAYER_HOME=/data --entrypoint python \
  "local/player-control:$version" -B - null "$seconds" < "$probe"
