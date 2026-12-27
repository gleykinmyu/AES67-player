#!/usr/bin/env bash
# Build the shipping candidate in a fresh directory. Never install a module.
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
flags=()
version=bondagit-2.0-fc2.1
if [[ ${1:-} == --lab-gaps ]]; then
    flags=(KCFLAGS=-DAES67_HOLDOVER_TEST)
    version+=-lab
    shift
fi
if [[ $# != 2 ]]; then
    echo "Использование: bash $0 [--lab-gaps] каталог_исходников новый_каталог_сборки" >&2
    exit 2
fi
repo=$(realpath -- "$1")
dir=$(realpath -- "$(dirname -- "$0")")
patches=("$dir/frame-clock.patch" "$dir/holdover.patch" "$dir/pcm-clear.patch")
if [[ ${#flags[@]} -ne 0 ]]; then
    patches+=("$dir/holdover-gap.patch")
fi
rev=b8dd5cd3a30e0d8c4cf999320379133e2674af1c
git -C "$repo" cat-file -e "$rev^{commit}"
mkdir -- "$2"
cd -- "$2"
git -C "$repo" archive "$rev" driver common | tar -xf -
for change in "${patches[@]}"; do
    patch --batch --fuzz=0 -p1 < "$change"
done
test -f driver/holdover.h
if [[ ${#flags[@]} -eq 0 ]]; then
    if grep -Eq 'test_gap_ms|AES67_HOLDOVER_TEST|fc_ignore_until' driver/PTP.c; then
        echo "Ошибка сборки fc2.1, обнаружен диагностический код" >&2
        exit 1
    fi
fi
nice -n 16 make -C driver -j2 "${flags[@]}" modules
ko=driver/MergingRavennaALSA.ko
test "$(modinfo -F version "$ko")" = "$version"
# A clean Pi has no RAVENNA module. Compare the full magic with the
# kernel's ALSA PCM dependency instead, retaining the release check.
magic=$(modinfo -F vermagic "$ko")
[[ $magic == "$(uname -r) "* && $magic == "$(modinfo -F vermagic snd-pcm)" ]]
params=$(nm "$ko")
grep -q ' __param_transport_state$' <<< "$params"
if grep -q ' __param_test_gap_ms$' <<< "$params"; then
    test "${#flags[@]}" -eq 1
else
    test "${#flags[@]}" -eq 0
fi
sha256sum "${patches[@]}" "$ko"
