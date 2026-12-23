#!/usr/bin/env bash
# Short test on a private volume. No physical devices, network or installation data.
set -euo pipefail
version=${1:?image tag}
[[ $version =~ ^[a-zA-Z0-9_.-]+$ && $EUID -ne 0 ]]
root=$(mktemp -d)
mkdir "$root/media"
args=(--pull never --network none --read-only --cap-drop ALL --security-opt=no-new-privileges
  --user "$(id -u):$(id -g)" -v "$root:/data" --tmpfs /tmp:mode=1777,size=32m)
id=$(docker run -d --rm --ulimit nice=28:28 "${args[@]}" "local/player-runtime:$version" null)
trap 'docker stop -t 8 "$id" >/dev/null; python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$root"' EXIT
docker run -i --rm "${args[@]}" -e PLAYER_HOME=/data --entrypoint python "local/player-control:$version" -B - <<'PY'
import hashlib, io, math, struct, time, wave
from pathlib import Path
from player.ipc import call
from player.model_v2 import Installation
players = []
for i in range(1, 17):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", ""))
        samples = [int(512 * math.sin(n * math.tau * (100+i) / 48000)) for n in range(48000)]
        f.writeframes(struct.pack("<48000h", *samples) * 3)
    digest = hashlib.sha256(buf.getvalue()).hexdigest()
    (Path("/data/media") / digest).write_bytes(buf.getvalue())
    players.append(dict(id=i, name=str(i), role="music", mode="playlist", loop=True,
                        tracks=[dict(id=1, file=digest, stream=True)]))
doc = Installation(schemaVersion=2, installationId="isolated", players=players,
                   outputs=[dict(name=str(j)) for j in range(1,9)],
                   groups=[], messages=[],
                   routes=[dict(player=i, output=j) for i in range(1,17) for j in range(1,9)])
assert call("status")["ptp"] == "disabled"
call("apply", config=doc.program(1, lambda *_: {"frames":144000}))
call("command", revision=1, batch=[dict(player=i, action="play") for i in range(1,17)])
time.sleep(.25)
start = time.monotonic()
last = peak = count = workers = wake = 0
slow = []
while time.monotonic() - start < 60:
    s = call("status", since=0)
    assert s["ready"] and s["frame"] > last and len(s["routes"]) == 128
    assert not (s["xruns"] or s["drops"] or s["timing"]["lost"])
    assert len(s["players"]) == 16 and all(p["status"]=="playing" for p in s["players"].values())
    assert len(s["outputs"]) == 8 and all(o["post"]["peak"]>0 for o in s["outputs"])
    assert not any(e["type"] == "failed" for e in s["events"])
    now = s["timing"]["renderUs"]["max"]
    if now > 5000 and now not in slow:
        print("late", round(time.monotonic()-start, 3), now, s["streamWorkers"], flush=True)
        slow.append(now)
    peak = max(peak, now)
    wake = max(wake, s["timing"]["wakeUs"]["max"])
    workers = max(workers, s["streamWorkers"])
    last = s["frame"]
    count += 1
    time.sleep(.1)
call("stopAll")
print(dict(checks=count, workers=workers, peakRenderUs=peak, peakWakeUs=wake, frames=last,
           renderCpu=s['timing'].get('renderCpu', -1), renderNice=s['timing'].get('renderNice')))
assert peak <= 5000 and workers >= 16
assert s["timing"].get("renderOverruns", 0) == 0
PY
