#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export COPYFILE_DISABLE=1
out=state/vm/exchange
tar --exclude=.git --exclude=__pycache__ -cf "$out/code.tar" audioctl .env.example compose.yaml Dockerfile docker scripts src tests tools config admin vm/*.sh
if [[ ! -e "$out/up.tar" ]]; then
 tar --exclude=.git -cf "$out/up.tar" state/up
 git -C state/up/3rdparty/ravenna-alsa-lkm archive --prefix=state/v25/ 62e52d5db98b9da0de86dbe6d139eedd523f9366 >"$out/v25.tar"
fi
