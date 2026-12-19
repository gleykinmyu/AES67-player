#!/bin/bash
# Build a local-only runtime from the matching Debian 13 arm64 host.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(mktemp -d "$PWD/state/runtime.XXXXXX")
mkdir -p "$root"/{bin,usr/bin,usr/local/bin,usr/lib,usr/share,etc,run/audio}
cp state/aes67-daemon "$root/usr/local/bin/"
cp -r src "$root/app"
cp -r config "$root/config"
cp /bin/{bash,cp,sed,grep,sleep,cat} "$root/bin/"
cp /usr/bin/{aplay,curl,python3} "$root/usr/bin/"
cp -r /usr/lib/python3.13 "$root/usr/lib/"
cp -r /usr/share/alsa "$root/usr/share/"
find "$root/bin" "$root/usr/bin" "$root/usr/local/bin" "$root/usr/lib/python3.13/lib-dynload" -type f -exec ldd {} + 2>/dev/null | awk '/=> \//{print $3} /^\s*\// && /ld-linux/{print $1}' | sort -u >state/libs
echo /lib/ld-linux-aarch64.so.1 >>state/libs
while read -r lib; do cp -L --parents "$lib" "$root"; done <state/libs
printf 'root:x:0:0:root:/root:/bin/bash\n' >"$root/etc/passwd"
printf 'FROM scratch\nCOPY . /\nWORKDIR /run/audio\nENTRYPOINT ["/bin/bash","/app/run.sh"]\n' | docker build -t local/aes67:28ad64f -f - "$root"
