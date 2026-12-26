"""Bounded sender-side trial. Write aggregates, never player data or media."""

import argparse
import json
from pathlib import Path
import time

from player.ipc import call, Error


def program_metrics(state, player, outputs):
    voice = state["players"][str(player[0] if isinstance(player, tuple) else player)]
    playing = voice["status"] == "playing" and not voice["mute"]
    signal = any(state["outputs"][n - 1]["post"]["peak"] > 0 for n in outputs)
    timing = state["timing"]
    errors = []
    if not playing:
        errors.append("program")
    if isinstance(player, tuple):
        playing = all(
            state["players"][str(i)]["status"] == "playing"
            and not state["players"][str(i)]["mute"]
            for i in player
        )
        if not playing and "program" not in errors:
            errors.append("program")
    if not signal:
        errors.append("noSignal")
    if timing["lost"]:
        errors.append("timingLost")
    if timing["renderUs"]["max"] > 5000:
        errors.append("render")
    return dict(programActive=playing, signal=signal, programErrors=errors)


def timing_anomalies(window):
    """Only relative deltas. Never export raw identifiers or packet headers."""
    result = []
    for left, right in zip(window, window[1:]):
        seq = (right[0] - left[0] + 32768) % 65536 - 32768
        delta = (right[1] - left[1] + 2**31) % 2**32 - 2**31
        if seq != 1 or delta != 48:
            result.append(
                dict(
                    seqStep=seq,
                    sampleStep=delta,
                    errorSamples=delta - 48 * seq,
                    elapsedUs=right[2] - left[2],
                )
            )
    return result


def sample(player=None, outputs=()):
    s = call("status")
    m = json.loads(Path("/run/player-telemetry/status.json").read_bytes())
    fresh = 0 <= time.time() - m["timestamp"] < 4
    return dict(
        ready=bool(s["ready"] and not s["fallback"] and not s["degraded"]),
        locked=s["ptp"] == "locked",
        rtp=m["rtp"] and fresh,
        telemetryFresh=fresh,
        engine=s["engine"],
        revision=s["revision"],
        observer=m.get("observer"),
        sampleTime=time.monotonic(),
        continuousErrors=m.get("continuousErrors"),
        incidentSteps=timing_anomalies(m.get("incident", [])),
        continuousSteps=m.get("continuousSteps", []),
        captureDrops=m.get("captureDrops"),
        timing=s.get("timing"),
        frame=s["frame"],
        sink={k: s.get(k) for k in (
            "writtenFrames", "lostFrames", "waitTimeouts", "waitErrors", "writeErrors",
            "recoveries", "recoveryFailures", "forcedSilenceFrames", "skippedFrames",
        )},
        xruns=s["xruns"],
        drops=s["drops"],
        packets=m["packets"],
        gaps=m["rtpGaps"],
        timestamps=m["rtpTimestamps"],
        wraps=m["timestampWraps"],
        streamChanges=m["streamChanges"],
        masterChanges=m["gmChanges"],
        **(
            dict(
                music=all(s["players"][str(i)].get("role") == "music" for i in (player if isinstance(player, tuple) else (player,))),
                assigned=all(
                    any(r["player"] == (player[n-1] if isinstance(player, tuple) else player) and r["output"] == n for r in s["routes"])
                    for n in outputs
                ),
            )
            if player is not None
            else {}
        ),
        **(program_metrics(s, player, outputs) if player is not None else {}),
    )


def problems(prev, cur):
    errors = [key for key in ("ready", "locked", "rtp") if not cur[key]]
    if prev:
        if cur.get("observer") != prev.get("observer"):
            errors.append("observer")
        if cur.get("wraps", 0) < prev.get("wraps", 0):
            errors.append("wraps")
        if (
            "sampleTime" in prev
            and not 0 < cur["sampleTime"] - prev["sampleTime"] <= 15
        ):
            errors.append("interval")
        if cur["engine"] != prev["engine"]:
            errors.append("engine")
        # The 2000-period window can roll past an overrun between polls.
        # Compare cumulative counters even outside the qualification guard.
        old = (prev.get("timing") or {}).get("renderOverruns")
        new = (cur.get("timing") or {}).get("renderOverruns")
        if old != new:
            errors.append("renderOverruns")
        if (prev.get("timing") or {}).get("lost") != (cur.get("timing") or {}).get("lost"):
            errors.append("timingLost")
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
    for key in ("continuousErrors", "captureDrops"):
        if cur.get(key) != (prev.get(key) if prev else 0) and (prev or cur.get(key)):
            errors.append(key)
    errors.extend(key for key in cur.get("programErrors", []) if key not in errors)
    return errors


def run(log, seconds, *, player=None, outputs=(), guard=None):
    start = time.monotonic()
    prev = None
    count = failures = 0
    coverage = True
    due = 0
    while True:
        elapsed = int(time.monotonic() - start)
        count += 1
        try:
            cur = sample() if player is None else sample(player, outputs)
            errors = problems(prev, cur)
            if guard is not None:
                errors.extend(key for key in guard(cur) if key not in errors)
                coverage &= cur["telemetryFresh"] is True and not any(
                    k in errors for k in ("interval", "coverageGap")
                )
                for key in ("music", "assigned"):
                    if not cur[key]:
                        errors.append(key)
            coverage &= bool(cur["observer"]) and all(
                type(cur.get(k)) is int and cur[k] >= 0
                for k in ("captureDrops", "continuousErrors")
            )
            prev = cur
        except (Error, KeyError, IndexError, TypeError, OSError, ValueError):
            if guard is not None:
                coverage = False
            errors = ["unavailable"]
            cur = {}
        failures += bool(errors)
        if guard is not None or errors or elapsed >= due or elapsed >= seconds:
            row = dict(
                time=int(time.time()),
                elapsed=elapsed,
                samples=count,
                failedSamples=failures,
                errors=errors,
                complete=elapsed >= seconds,
                passed=(
                    False
                    if failures
                    else True if elapsed >= seconds and coverage else None
                ),
                **{
                    k: v
                    for k, v in cur.items()
                    if k not in ("engine", "observer", "sampleTime")
                    and (k not in ("incidentSteps", "continuousSteps") or v)
                },
            )
            if guard is not None:
                row.update(qualification=1, coverage=coverage)
                if not coverage:
                    row["passed"] = None
            print(json.dumps(row), file=log, flush=True)
            due = elapsed + 60
        if guard is not None:
            if not coverage:
                return 2
            if failures:
                return 1
        if elapsed >= seconds:
            return 1 if failures else 0 if coverage else 2
        if guard is not None:
            # Schedule from the start, so IPC and inspection time don't accumulate.
            target = min(seconds, 10 * count)
            time.sleep(max(0, start + target - time.monotonic()))
        else:
            time.sleep(min(10, seconds - elapsed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=72 * 3600)
    parser.add_argument("--player", type=int)
    parser.add_argument(
        "--output-channel", type=int, choices=range(1, 9), action="append"
    )
    args = parser.parse_args()
    if (args.player is None) != (args.output_channel is None):
        parser.error("specify both --player and --output-channel")
    if not 1 <= args.seconds <= 72 * 3600:
        parser.error("duration must be between 1 and 259200 seconds")
    with args.output.open("x", encoding="utf8") as log:
        raise SystemExit(
            run(log, args.seconds, player=args.player, outputs=args.output_channel)
        )
