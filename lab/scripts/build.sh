#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/sources.sh
if [[ ${1:-} == multi ]]; then
 for image in audio tools; do
   file=Dockerfile
   [[ $image == audio ]] || file=docker/tools.Dockerfile
   docker buildx build --platform linux/amd64,linux/arm64 -f "$file" --output "type=oci,dest=state/$image.tar" .
 done
else
 docker compose --profile lab build audio rx
fi
