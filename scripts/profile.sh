# Source after changing to the project root.
profile=$(docker compose config --format json | python3 -c '
import ipaddress,json,sys
audio=json.load(sys.stdin)["services"]["audio"]
n=int(audio["environment"].get("AUDIO_CHANNELS",4))
if n not in (4,8): raise ValueError(n)
path=next((v["source"] for v in audio["volumes"] if v["target"]=="/config/status.json"),"config/status.json")
source,=json.load(open(path))["sources"]
addr=ipaddress.IPv4Address(source["address"])
if not addr.is_multicast or source["map"]!=list(range(n)): raise ValueError("Invalid source")
print(n,addr)') || exit 1
read -r CHANNELS GROUP <<<"$profile"
export CHANNELS GROUP
