#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
[[ -s state/eth-before && $(cat /sys/class/net/eth0/carrier) == 0 ]]
sudo nmcli con mod "Wired connection 1" ipv4.method auto ipv4.addresses "" ipv4.never-default no ipv4.route-metric -1 ipv4.ignore-auto-dns no ipv6.never-default no ipv6.route-metric -1 ipv6.ignore-auto-dns no
