#!/bin/bash
# Mount propagation requires the host mount namespace.
set -euo pipefail
root=/run/player-media
target=$root/volume
marker=$root/device.json
case "$1" in
 root)
    if ! mountpoint -q "$root"; then
        install -d -m0755 "$root"
        mount -t tmpfs -o size=64k,mode=0755,noexec,nosuid,nodev player-media "$root"
    fi
    [[ $(findmnt -n -o SOURCE --mountpoint "$root") == player-media ]]
    mount --make-shared "$root"
    if ! mountpoint -q "$target"; then install -d -m000 "$target"; fi
    ;;
 attach)
    [[ $PLAYER_USB_UUID =~ ^[a-fA-F0-9-]+$ ]]
    [[ $CONTROL_UID =~ ^[1-9][0-9]*$ && $CONTROL_GID =~ ^[1-9][0-9]*$ ]]
    device=/dev/disk/by-uuid/$PLAYER_USB_UUID
    [[ -b $device && ! -L $target ]]
    if mountpoint -q "$target"; then exit 1; fi
    [[ $(blkid -p -s UUID -o value "$device") == "$PLAYER_USB_UUID" ]]
    lsblk -snr -o TRAN "$device" | grep -Fx usb >/dev/null
    [[ -z $(lsblk -dnr -o MOUNTPOINTS "$device") ]]
    type=$(blkid -p -s TYPE -o value "$device")
    opts=nodev,nosuid,noexec
    case "$type" in
        vfat|exfat) opts+=",uid=$CONTROL_UID,gid=$CONTROL_GID,umask=0077" ;;
        ext4) ;;
        *) exit 1 ;;
    esac
    mount -t "$type" -o "$opts" "$device" "$target"
    trap 'umount "$target"' ERR
    [[ $(findmnt --noheadings -o UUID --mountpoint "$target") == "$PLAYER_USB_UUID" ]]
    printf '{"uuid":"%s","dev":%s}\n' "$PLAYER_USB_UUID" "$(stat -c %d "$target")" >"$marker.tmp"
    chmod 0644 "$marker.tmp"
    mv -T "$marker.tmp" "$marker"
    trap - ERR
    ;;
 detach)
    if mountpoint -q "$target"; then
        if fuser -m -M "$target" >/dev/null 2>&1; then exit 1; fi
        sync -f "$target"
        umount "$target"
    fi
    rm -f "$marker"
    ;;
 *) exit 2 ;;
esac
