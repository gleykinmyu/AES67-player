#!/bin/bash
# Fallback for the Debian 13 arm64 host with Boost runtime already installed.
set -euo pipefail
cd "$(dirname "$0")/../state"
deb=boost.deb
if [[ ! -f $deb ]]; then
 apt-get download libboost1.83-dev=1.83.0-4.2
 deb=libboost1.83-dev_1.83.0-4.2_arm64.deb
fi
echo "0f82bfbd6d1afae0d03da64e4e2ac531effcf66e89e962a4fb6bebf0ec35db6e  $deb" | sha256sum -c -
dpkg-deb -x "$deb" headers
mkdir -p native
cd native
root=$PWD/../up
grep 'set(SOURCES' "$root/daemon/CMakeLists.txt" | cut -c13- | tr -d ')' > files
echo 'driver_handler.cpp driver_manager.cpp' >>files
sed 's|[^ ]*\.cpp|../up/daemon/&|g' files | xargs -n1 -P3 g++ -std=c++17 -O1 -DNDEBUG -DBOOST_LOG_DYN_LINK -DBOOST_LOG_USE_NATIVE_SYSLOG -I../headers/usr/include -I"$root/3rdparty/cpp-httplib" -I"$root/3rdparty/ravenna-alsa-lkm/common" -I"$root/3rdparty/ravenna-alsa-lkm/driver" -c
g++ *.o -pthread -l:libboost_log.so.1.83.0 -l:libboost_log_setup.so.1.83.0 -l:libboost_program_options.so.1.83.0 -l:libboost_thread.so.1.83.0 -l:libboost_filesystem.so.1.83.0 -o ../aes67-daemon
