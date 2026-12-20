#!/bin/bash
# Guest only. Online provisioning does not start any media service.
set -euo pipefail
[[ $(hostname) == ravenna-research && -d /exchange ]]
export DEBIAN_FRONTEND=noninteractive
sed -i 's/ deb-src//g;s/ trixie-backports//g' /etc/apt/sources.list.d/debian.sources
apt-get -o Acquire::Retries=2 update
if [[ ! -e /usr/sbin/policy-rc.d ]]; then
 printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
 chmod +x /usr/sbin/policy-rc.d
 trap 'unlink /usr/sbin/policy-rc.d' EXIT
fi
dpkg --configure -a
apt-get -o Acquire::Retries=2 install -y --no-install-recommends linux-headers-"$(uname -r)" docker.io docker-cli docker-compose build-essential cmake libboost-log-dev libboost-program-options-dev libasound2-dev alsa-utils linuxptp iperf3 stress-ng iproute2 iputils-ping tcpdump ethtool curl python3 openssh-client openssh-server
apt-get clean
systemctl enable --now docker
docker compose version
df -h /
