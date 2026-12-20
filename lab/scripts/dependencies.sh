#!/bin/bash
# Debian host prerequisites. Never change kernel, SSH or Docker group membership.
set -euo pipefail
[[ $(uname) == Linux ]]
packages=(git build-essential iproute2 iputils-ping tcpdump alsa-utils ethtool python3 curl kmod)
if [[ ${1:-} == vm ]]; then packages+=(stress-ng iperf3); fi
if [[ ! -e /lib/modules/$(uname -r)/build/Makefile ]]; then
 packages+=("linux-headers-$(uname -r)")
fi
if ! command -v docker >/dev/null; then packages+=(docker.io); fi
if ! docker compose version >/dev/null 2>&1; then packages+=(docker-compose); fi
sudo apt-get update
sudo env DEBIAN_FRONTEND=noninteractive apt-get install --no-upgrade -y "${packages[@]}"
docker compose version
docker info >/dev/null
