#!/bin/bash
# Keep the same daemon and read-only configuration as the deployed audio service.
set -eu
[[ $AUDIO_IF == eth0.10 && $PWD == /run/audio ]]
cp /config/status.json .
sed "s/@NIC@/$AUDIO_IF/" /config/daemon.conf > daemon.conf
exec aes67-daemon -a 127.0.0.1 -c daemon.conf
