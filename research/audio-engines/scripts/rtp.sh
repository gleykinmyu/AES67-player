#!/bin/bash
# Run manually from the deployed repository. No tones unless explicitly enabled.
set -euo pipefail
dir=$(dirname "$(realpath "$0")")
group=$(python3 -c 'import json,ipaddress; s,=json.load(open("experiments/eight/config/status8.json"))["sources"]; a=ipaddress.IPv4Address(s["address"]); assert a.is_multicast;print(a)')
source .env
sudo -v
if [[ ${1:-} == --approved-tones ]]; then
    docker compose exec -T audio python3 -c 'import socket,json;s=socket.socket(socket.AF_UNIX);s.settimeout(2);s.connect("/control/player.sock");s.sendall(b"{\"op\":\"status\"}\n");d=json.loads(s.makefile().readline());assert d["ready"] and not any(c["file"] for c in d["channels"]) and d["tones"]==[None]*8'
    trap 'scripts/tone.sh all off' EXIT
    scripts/tone.sh all -30
    sleep .4
fi
sudo -n timeout 12 tcpdump -p -Q out -ni "$AUDIO_IF" -c 4000 -s 0 -w - "udp and dst host $group and dst port 5004" | python3 "$dir/../tests/rtp.py"
