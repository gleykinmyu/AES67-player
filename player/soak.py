"""Bounded sender-side trial. Write aggregates, never player data or media."""

import argparse
import json
from pathlib import Path
import time

from player.ipc import call, Error


def sample():
    s = call("status")
    m = json.loads(Path("/run/player-telemetry/status.json").read_bytes())
    return dict(
        ready=bool(s["ready"] and not s["fallback"] and not s["degraded"]),
        locked=s["ptp"] == "locked",
        rtp=m["rtp"] and 0 <= time.time() - m["timestamp"] < 4,
        engine=s["engine"],
        frame=s["frame"],
        xruns=s["xruns"],
        drops=s["drops"],
        packets=m["packets"],
        gaps=m["rtpGaps"],
        timestamps=m["rtpTimestamps"],
        wraps=m["timestampWraps"],
        streamChanges=m["streamChanges"],
        masterChanges=m["gmChanges"],
    )


def problems(prev, cur):
    errors = [key for key in ("ready", "locked", "rtp") if not cur[key]]
    if prev:
        if cur["engine"] != prev["engine"]:
            errors.append("engine")
        for key in ("frame", "packets"):
            if cur[key] <= prev[key]:
                errors.append(key)
    for key in (
        "xruns",
        "drops",
        "gaps",
        "timestamps",
        "streamChanges",
        "masterChanges",
    ):
        if cur[key] != (prev[key] if prev else 0):
            errors.append(key)
    return errors


def run(log, seconds):
    start = time.monotonic()
    prev = None
    count = failures = 0
    due = 0
    while True:
        elapsed = int(time.monotonic() - start)
        count += 1
        try:
            cur = sample()
            errors = problems(prev, cur)
            prev = cur
        except (Error, KeyError, TypeError, OSError, ValueError):
            errors = ["unavailable"]
            cur = {}
        failures += bool(errors)
        if errors or elapsed >= due or elapsed >= seconds:
            row = dict(
                time=int(time.time()),
                elapsed=elapsed,
                samples=count,
                failedSamples=failures,
                errors=errors,
                complete=elapsed >= seconds,
                **{k: v for k, v in cur.items() if k != "engine"},
            )
            print(json.dumps(row), file=log, flush=True)
            due = elapsed + 60
        if elapsed >= seconds:
            return bool(failures)
        time.sleep(min(10, seconds - elapsed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=72 * 3600)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 72 * 3600:
        parser.error("duration must be between 1 and 259200 seconds")
    with args.output.open("x", encoding="utf8") as log:
        raise SystemExit(run(log, args.seconds))
