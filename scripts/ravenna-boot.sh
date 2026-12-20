#!/bin/bash
# Persist a verified working card at the index used by the existing container.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 022
name=MergingRavennaALSA
kernel=$(uname -r)
ko="state/up/3rdparty/ravenna-alsa-lkm/driver/$name.ko"
target="/lib/modules/$kernel/extra/$name.ko"
cfg=/etc/modprobe.d/aes67-ravenna.conf
bootcfg=/etc/modules-load.d/aes67-ravenna.conf
[[ $(uname) == Linux && -f $ko && -d /sys/module/$name ]]
card=$(readlink /proc/asound/RAVENNA)
[[ $card =~ ^card[0-9]+$ ]]
index=${card#card}
[[ $(modinfo -F vermagic "$ko") == "$kernel "* ]]
[[ $(modinfo -F name "$ko") == "$name" ]]
[[ $(modinfo -F srcversion "$ko") == "$(cat /sys/module/$name/srcversion)" ]]
options="options $name index=$index"
for f in "$target" "$cfg" "$bootcfg"; do [[ ! -L $f ]]; done
if [[ -e $target ]]; then cmp "$target" "$ko"; fi
if [[ -e $cfg ]]; then [[ $(cat "$cfg") == "$options" ]]; fi
if [[ -e $bootcfg ]]; then [[ $(cat "$bootcfg") == "$name" ]]; fi
printf '%s\n' "$kernel $card" "$target" "$cfg" "$options" "$bootcfg"
[[ ${1:-check} == apply ]] || exit 0
if [[ ! -e $target ]]; then sudo install -D -o root -g root -m 0644 "$ko" "$target"; fi
sudo depmod -a "$kernel"
[[ $(realpath "$(modinfo -n "$name")") == "$(realpath "$target")" ]]
if [[ ! -e $cfg ]]; then printf '%s\n' "$options" | sudo tee "$cfg"; fi
plan=$(modprobe --show-depends "$name")
printf '%s\n' "$plan"
[[ $plan == *"$name.ko index=$index"* ]]
if [[ ! -e $bootcfg ]]; then printf '%s\n' "$name" | sudo tee "$bootcfg"; fi
