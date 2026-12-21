#!/bin/bash
set -euo pipefail
old="$HOME/.cache/a67-research-v1"
base="$HOME/.cache/a67-dsp-v1"
mkdir -p "$base"/{lists/partial,debs/partial,root,lab}
if [ ! -f "$base/ready" ];then
  opts=(-o "Dir::State::lists=$base/lists" -o "Dir::Cache::archives=$base/debs" -o Debug::NoLocking=true)
  if [ -e "$old/root/usr/bin/bwrap" ]; then cp -a "$old/root/usr" "$base/root/"; fi
  apt-get "${opts[@]}" update -qq
  apt-get "${opts[@]}" --download-only -y --no-install-recommends install bubblewrap $(cat packages)
  for p in "$base"/debs/*.deb; do dpkg-deb -x "$p" "$base/root"; done
  tar -C /usr --exclude=./lib/wsl --exclude=./lib/modules -cf - . | tar -C "$base/root/usr" --skip-old-files -xf -
  touch "$base/ready"
fi
exec "$base/root/usr/bin/bwrap" --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$base/root/usr" /usr --bind "$PWD" /tmp/src --bind "$base/lab" /tmp/lab --chdir /tmp/lab --setenv MATPLOTLIBRC /usr/share/matplotlib/matplotlib.conf --setenv HOME /tmp --setenv OPENBLAS_NUM_THREADS 1 "$@"
