#!/bin/bash
# Run only from a rescue boot. Never run fsck on the mounted root.
set -euo pipefail
[[ -f /exchange/repair.raw && $(hostname) == ravenna-research ]]
dev=$(losetup --find --show --offset 134217728 /exchange/repair.raw)
trap 'losetup -d "$dev"' EXIT
[[ $(blkid -s TYPE -o value "$dev") == ext4 ]]
dumpe2fs -h "$dev" 2>/dev/null |grep -Ei 'error|state|last mount'
e2fsck -pf "$dev" || [[ $? == 1 ]]
