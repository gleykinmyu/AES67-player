#!/bin/bash
# Native Debian arm64 build, install the same userland in local scratch images.
set -euo pipefail
[[ $(hostname) == ravenna-research ]]
cd /root/a67
for driver in state/up/3rdparty/ravenna-alsa-lkm/driver state/v25/driver; do
 make -j2 -C "$driver"
 modinfo "$driver/MergingRavennaALSA.ko" | head
done
root=$PWD/state/up
cmake -S "$root/daemon" -B state/build -DCPP_HTTPLIB_DIR="$root/3rdparty/cpp-httplib" -DRAVENNA_ALSA_LKM_DIR="$root/3rdparty/ravenna-alsa-lkm" -DWITH_STREAMER=OFF -DFAKE_DRIVER=OFF -DCMAKE_CXX_FLAGS="-O0 -g0"
cmake --build state/build -j2
cp state/build/aes67-daemon state/
img=state/image
mkdir -p "$img"/{bin,usr/bin,usr/local/bin,usr/lib,usr/share,etc,run/audio,tmp,var}
ln -sfn /run "$img/var/run"
cp state/aes67-daemon "$img/usr/local/bin/"
cp -r src "$img/app"
cp -r config "$img/config"
cp /bin/{bash,sleep,grep,cat,sh} "$img/bin/"
cp /usr/bin/{curl,python3} /usr/sbin/ptp4l "$img/usr/bin/"
cp -r /usr/lib/python3.13 "$img/usr/lib/"
cp -r /usr/share/alsa "$img/usr/share/"
find "$img/bin" "$img/usr/bin" "$img/usr/local/bin" "$img/usr/lib/python3.13/lib-dynload" -type f -exec ldd {} + 2>/dev/null | awk '/=> \//{print $3} /ld-linux/ && $1 ~ /^\//{print $1}' | sort -u >state/libs || true
echo /usr/lib/aarch64-linux-gnu/libasound.so.2 >>state/libs
echo /lib/ld-linux-aarch64.so.1 >>state/libs
while read -r lib; do cp -L --parents "$lib" "$img"; done <state/libs
echo 'root:x:0:0:root:/root:/bin/bash' >"$img/etc/passwd"
printf 'FROM scratch\nCOPY . /\nWORKDIR /run/audio\nENTRYPOINT ["/bin/bash","/app/run.sh"]\n' | DOCKER_BUILDKIT=0 docker build -t local/aes67:28ad64f -f - "$img"
printf 'FROM local/aes67:28ad64f\nENTRYPOINT []\nCMD ["sleep","infinity"]\n' | DOCKER_BUILDKIT=0 docker build -t local/a67-tools:1 -
touch /etc/a67-disposable-vm
