#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p state
[[ -f .env ]] || cp .env.example .env
rev=28ad64f0fa9ed6d8f4b469afd322398346a5b53c
if [[ ! -d state/up/.git ]]; then
 git init -q state/up
fi
if ! git -C state/up rev-parse --verify HEAD >/dev/null 2>&1; then
 git -C state/up fetch --depth 1 https://github.com/bondagit/aes67-linux-daemon "$rev"
 git -C state/up checkout --detach FETCH_HEAD
fi
[[ $(git -C state/up rev-parse HEAD) == "$rev" ]]
git -C state/up submodule update --init --recursive --depth 1
for spec in ravenna-alsa-lkm:b8dd5cd3a30e0d8c4cf999320379133e2674af1c cpp-httplib:07c6e58951931f8c74de8291ff35a3298fe481c4; do
 dir=state/up/3rdparty/${spec%:*}
 [[ $(git -C "$dir" rev-parse HEAD) == "${spec#*:}" ]]
done
git -C state/up diff --exit-code HEAD --ignore-submodules=untracked
