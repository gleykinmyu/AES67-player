#!/usr/bin/env bash
# Build the transport experiment in a fresh directory. Never install a module.
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
flags=()
if [[ ${1:-} == --lab-gaps ]]; then
    flags=(KCFLAGS=-DAES67_HOLDOVER_TEST)
    shift
fi
if [[ $# != 2 ]]; then
    echo "Использование: bash $0 [--lab-gaps] каталог_исходников новый_каталог_сборки" >&2
    exit 2
fi
repo=$(realpath -- "$1")
patch=$(realpath -- "$(dirname -- "$0")/frame-clock.patch")
hold=$(realpath -- "$(dirname -- "$0")/holdover.patch")
rev=b8dd5cd3a30e0d8c4cf999320379133e2674af1c
git -C "$repo" cat-file -e "$rev^{commit}"
mkdir -- "$2"
cd -- "$2"
git -C "$repo" archive "$rev" driver common | tar -xf -
patch --batch --fuzz=0 -p1 < "$patch"
patch --batch --fuzz=0 -p1 < "$hold"
test -f driver/holdover.h
nice -n 16 make -C driver -j2 "${flags[@]}" modules
ko=driver/MergingRavennaALSA.ko
test "$(modinfo -F version "$ko")" = bondagit-2.0-fc2
test "$(modinfo -F vermagic "$ko")" = "$(modinfo -F vermagic MergingRavennaALSA)"
params=$(nm "$ko")
if grep -q ' __param_test_gap_ms$' <<< "$params"; then
    test "${#flags[@]}" -eq 1
else
    test "${#flags[@]}" -eq 0
fi
sha256sum "$patch" "$hold" "$ko"
