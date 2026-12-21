#!/bin/bash
# Optional unprivileged overlay for Debian 13 WSL, no system installation.
set -eu
base="$HOME/.cache/a67-research-v1"
mkdir -p "$base"/{lists/partial,debs/partial,root}
if [ ! -x "$base/root/usr/bin/bwrap" ]; then
  opts=(-o "Dir::State::lists=$base/lists" -o "Dir::Cache::archives=$base/debs" -o Debug::NoLocking=true)
  apt-get "${opts[@]}" update -qq
  apt-get "${opts[@]}" --download-only -y --no-install-recommends install bubblewrap $(cat docker/packages)
  for p in "$base"/debs/*.deb; do dpkg-deb -x "$p" "$base/root"; done
fi
if [ ! -f "$base/ready" ]; then
  tar -C /usr --exclude=./lib/wsl --exclude=./lib/modules -cf - . | tar -C "$base/root/usr" --skip-old-files -xf -
  touch "$base/ready"
fi
exec "$base/root/usr/bin/bwrap" --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$base/root/usr" /usr --bind "$PWD" /tmp/research/audio-engines --ro-bind "$PWD/../../experiments" /tmp/experiments --chdir /tmp/research/audio-engines --setenv HOME /tmp --setenv OPENBLAS_NUM_THREADS 1 "$@"
