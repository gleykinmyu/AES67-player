#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p state/vm/exchange
cd state/vm
[[ $(uname -sm) == 'Darwin arm64' && ! -e disk.raw ]]
f=debian-13-generic-arm64.tar.xz
base=https://cloud.debian.org/images/cloud/trixie/latest
if [[ ! -f $f ]]; then curl -fsSL "$base/$f" -o "$f"; fi
if [[ ! -s sums ]]; then curl -fsSL "$base/SHA512SUMS" -o sums; fi
grep " $f$" sums | shasum -a 512 -c -
tar xf "$f" disk.raw
python3 -c 'import os; assert os.stat("disk.raw").st_size<=6*1024**3; os.truncate("disk.raw",6*1024**3)'
echo 'instance-id: ravenna-research-01' >meta-data
cat >user-data <<'CLOUD'
#cloud-config
hostname: ravenna-research
ssh_pwauth: false
write_files:
  - path: /etc/systemd/system/bench.service
    content: |
      [Unit]
      After=local-fs.target
      [Service]
      ExecStart=/usr/local/bin/bench
      Restart=on-failure
      RestartSec=5
      [Install]
      WantedBy=multi-user.target
  - path: /usr/local/bin/bench
    permissions: '0700'
    content: |
      #!/bin/bash
      set -eu
      mkdir -p /exchange
      mountpoint -q /exchange || mount -t virtiofs exchange /exchange
      cd /exchange
      uname -a >boot
      while sleep 1; do
        if test -f request; then
          mv request active
          status=0
          bash -euo pipefail active >reply 2>&1 || status=$?
          echo "$status" >done
        fi
      done
runcmd:
  - systemctl daemon-reload
  - systemctl enable --now bench
CLOUD
mkisofs -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
if [[ ! -x runner ]]; then
 swiftc -module-cache-path "$PWD/../cache/swift" ../../vm/Runner.swift -o runner
 codesign -s - --entitlements ../../vm/vz.plist runner
fi
touch owned
