"""Opt-in render load for a disposable Runtime. Never opens an audio device."""

import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
import time
import wave

from player.ipc import call
from player.model_v2 import Installation


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def graph(root, silence):
    players, lengths = [], {}
    for i in range(1, 17):
        buf = io.BytesIO()
        # Different durations keep silent files distinct without any nonzero PCM.
        frames = 144000 + (48 * i if silence else 0)
        with wave.open(buf, "wb") as f:
            f.setparams((1, 2, 48000, 0, "NONE", ""))
            if silence:
                f.writeframes(bytes(frames * 2))
            else:
                samples = (
                    int(512 * math.sin(n * math.tau * (100 + i) / 48000))
                    for n in range(48000)
                )
                f.writeframes(struct.pack("<48000h", *samples) * 3)
        digest = hashlib.sha256(buf.getvalue()).hexdigest()
        with (root / "media" / digest).open("xb") as out:
            out.write(buf.getvalue())
        lengths[digest] = frames
        players.append(
            dict(
                id=i,
                name=str(i),
                role="music",
                mode="playlist",
                loop=True,
                tracks=[dict(id=1, file=digest, stream=True)],
            )
        )
    doc = Installation(
        schemaVersion=2,
        installationId="isolated",
        players=players,
        outputs=[dict(name=str(j), mute=silence) for j in range(1, 9)],
        groups=[],
        messages=[],
        routes=[dict(player=i, output=j) for i in range(1, 17) for j in range(1, 9)],
    )
    return doc.program(1, lambda digest, *_: {"frames": lengths[digest]})


def check_empty(root, state, mode):
    require(mode in ("null", "silent-null", "silent-alsa"), "MODE")
    require(
        (root / ".matrix-probe").is_file()
        and not (root / "library.db").exists()
        and not (root / "active").exists()
        and not any((root / "media").iterdir()),
        "PRIVATE_VOLUME_REQUIRED",
    )
    require(state["revision"] == 0 and not state.get("generator"), "NOT_EMPTY")
    require(state["ptp"] == ("locked" if mode == "silent-alsa" else "disabled"), "SINK")


def run(root, mode, seconds):
    require(1 <= seconds <= 14400, "DURATION")
    state = call("status")
    check_empty(root, state, mode)
    silence = mode != "null"
    config = graph(root, silence)
    call("apply", config=config)
    try:
        call(
            "command",
            revision=1,
            batch=[dict(player=i, action="play") for i in range(1, 17)],
        )
        time.sleep(0.25)
        start = last_poll = time.monotonic()
        report_at = count = workers = last = cursor = 0
        peaks = dict.fromkeys(("renderUs", "wakeUs", "sinkUs", "periodErrorUs"), 0)
        first = None
        while True:
            s = call("status", since=cursor)
            now = time.monotonic()
            elapsed = now - start
            require(now - last_poll < 3, "COVERAGE")
            last_poll = now
            timing = s["timing"]
            if os.getenv("PLAYER_RENDER_RR") == "1":
                require(timing.get("renderRR") == 1, "RR_FALLBACK")
            require(
                s["ready"]
                and not s["degraded"]
                and not s["fallback"]
                and s["engine"] == state["engine"]
                and s["ptp"] == state["ptp"]
                and s["frame"] > last
                and s["revision"] == 1,
                "RUNTIME",
            )
            require(not (s["xruns"] or s["drops"] or timing["lost"]), "DROPS")
            if mode == "silent-alsa":
                require(all(s.get(key) == 0 for key in (
                    "lostFrames", "waitTimeouts", "waitErrors", "writeErrors",
                    "recoveries", "recoveryFailures", "forcedSilenceFrames", "skippedFrames",
                )), "ALSA")
            require(
                len(s["routes"]) == 128
                and len(s["players"]) == 16
                and all(p["status"] == "playing" for p in s["players"].values()),
                "MATRIX",
            )
            require(
                len(s["outputs"]) == 8
                and all(
                    (
                        (o["post"]["peak"] == 0 and o["pre"]["peak"] == 0 and o["mute"])
                        if silence
                        else o["post"]["peak"] > 0
                    )
                    for o in s["outputs"]
                ),
                "SIGNAL",
            )
            for event in s["events"]:
                require(event["seq"] == cursor + 1, "EVENT_GAP")
                require(event["type"] != "failed", "EVENT")
                cursor = event["seq"]
            for k in peaks:
                peaks[k] = max(peaks[k], timing[k]["max"])
            workers = max(workers, s["streamWorkers"])
            last = s["frame"]
            if first is None:
                first = last
            count += 1
            if elapsed >= report_at or elapsed >= seconds or timing["renderOverruns"]:
                print(
                    json.dumps(
                        dict(
                            mode=mode,
                            time=time.time(),
                            elapsed=round(elapsed, 3),
                            checks=count,
                            workers=workers,
                            maxima=peaks,
                            frames=last - first,
                            overruns=timing["renderOverruns"],
                            incident=timing.get("lastRenderOverrun"),
                            renderRR=timing.get("renderRR"),
                            renderCpu=timing["renderCpu"],
                            renderNice=timing["renderNice"],
                        )
                    ),
                    flush=True,
                )
                report_at = elapsed + 10
            require(
                peaks["renderUs"] <= 5000 and timing["renderOverruns"] == 0, "RENDER"
            )
            if elapsed >= seconds:
                require(workers >= 16, "WORKERS")
                require(
                    abs((last - first) / 48000 - elapsed) < 1 + elapsed * 0.001, "RATE"
                )
                return
            time.sleep(0.1)
    finally:
        call("stopAll")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("null", "silent-null", "silent-alsa"))
    parser.add_argument("seconds", type=int)
    args = parser.parse_args()
    run(Path(os.environ["PLAYER_HOME"]), args.mode, args.seconds)
