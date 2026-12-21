#!/bin/bash
set -eu
base="$HOME/.cache/a67-dsp-v1"
v="$base/vg"
mkdir -p "$v/debs" "$base/root/usr/lib/debug"
(
 cd "$v/debs"
 apt-get -o "Dir::State::lists=$base/lists" -o Debug::NoLocking=true download valgrind libc6-dbg
 for f in *.deb;do dpkg-deb -x "$f" "$v";done
)
"$base/root/usr/bin/bwrap" --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$base/root/usr" /usr --ro-bind "$v/usr/lib/debug" /usr/lib/debug --ro-bind "$v/usr" /tmp/vg --setenv VALGRIND_LIB /tmp/vg/libexec/valgrind --bind "$base/lab" /tmp/lab --chdir /tmp/lab --setenv HOME /tmp /tmp/vg/bin/valgrind --extra-debuginfo-path=/tmp/vg/lib/debug --leak-check=full --errors-for-leak-kinds=definite --error-exitcode=9 --log-file=vg.log release/engine 16 8 5 2 P >"$base/lab/results/valgrind.csv"
grep -E 'lost:|reachable:|ERROR SUMMARY:' "$base/lab/vg.log" |cut -d' ' -f2- >"$base/lab/results/valgrind.txt"
