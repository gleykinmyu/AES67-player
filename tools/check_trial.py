"""Read-only second opinion for stage 6 music logs. No device or network access."""
import argparse
import json
from pathlib import Path

COUNTERS = ("xruns", "drops", "gaps", "timestamps", "streamChanges",
            "masterChanges", "continuousErrors", "captureDrops", "failedSamples")


SINK = ("writtenFrames", "lostFrames", "waitTimeouts", "waitErrors", "writeErrors",
        "recoveries", "recoveryFailures", "forcedSilenceFrames", "skippedFrames")


def sink_error(before, current):
    if not isinstance(current, dict) or any(
        type(current.get(k)) is not int or current[k] < 0 for k in SINK
    ):
        return "coverageGap"
    if isinstance(before, dict) and all(type(before.get(k)) is int for k in SINK) and (current["writtenFrames"] <= before["writtenFrames"] or
                   any(current[k] != before[k] for k in SINK[1:])):
        return "sinkDiscontinuity"


def check(lines, hours, *, qualification=False):
    first = prev = initial_overruns = None
    bad, review = set(), set()
    for number, line in enumerate(lines, 1):
        if not line.endswith("\n"):
            review.add("partial last line")
            break
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError
            if qualification or row.get("qualification"):
                if (row.get("qualification") != 1 or row.get("coverage") is not True
                        or row.get("telemetryFresh") is not True):
                    review.add("missing qualification coverage")
                    continue
                if not all(row.get(k) is True for k in ("music", "assigned")):
                    review.add("unknown source or route")
                if type(row.get("revision")) is not int or row["revision"] <= 0:
                    review.add("missing revision")
                elif first and row["revision"] != first.get("revision"):
                    bad.add("revision changed")
                if row.get("errors") != [] or row.get("programErrors") != []:
                    review.add("missing clean sample")
                error = sink_error(prev.get("sink") if prev else None, row.get("sink"))
                if error:
                    (review if error == "coverageGap" else bad).add(error)
                timing = row.get("timing")
                render = timing.get("renderUs") if isinstance(timing, dict) else None
                if not isinstance(render, dict) or type(render.get("max")) is not int:
                    review.add("missing render time")
                elif render["max"] > 5000 or timing.get("lost") != 0:
                    bad.add("render")
                elif type(timing.get("renderOverruns")) is not int or timing["renderOverruns"] < 0:
                    review.add("missing cumulative render count")
                elif initial_overruns is None:
                    initial_overruns = timing["renderOverruns"]
                elif timing["renderOverruns"] != initial_overruns:
                    bad.add("render overrun count changed")
            for k in (*COUNTERS, "elapsed", "samples", "packets", "frame", "wraps", "time"):
                if type(row.get(k)) is not int or row[k] < 0:
                    review.add(f"invalid {k}")
            if any(type(row.get(k)) is not int for k in
                   ("elapsed", "samples", "packets", "frame", "wraps", "time")):
                if row.get("failedSamples") or row.get("errors"):
                    bad.add("monitor failure")
                continue
        except ValueError:
            review.add(f"malformed line {number}")
            continue
        if any(row.get(k) for k in COUNTERS) or row.get("errors") or row.get("passed") is False:
            bad.add("monitor failure or nonzero counters")
        for k in ("locked", "ready", "rtp", "programActive", "signal"):
            if row.get(k) is False:
                bad.add(k)
            elif row.get(k) is not True:
                review.add(f"unknown {k}")
        if row.get("programErrors"):
            bad.add("program")
        if not first:
            first = row
            if number != 1 or row["elapsed"] or row["samples"] != 1:
                review.add("missing start")
        if prev:
            dt = row["elapsed"] - prev["elapsed"]
            if prev.get("complete") or dt <= 0 or dt > 85:
                review.add("log interval")
            if qualification or row.get("qualification"):
                if dt > 15 or row["samples"] != prev["samples"] + 1:
                    review.add("qualification interval")
            if abs(row["time"] - prev["time"] - dt) > 3:
                review.add("clock discontinuity")
            if row["wraps"] < prev["wraps"] or row["samples"] <= prev["samples"]:
                bad.add("counter reset")
            for k, hz in (("frame", 48000), ("packets", 1000)):
                delta = row[k] - prev[k]
                if delta <= 0:
                    bad.add(k + " stalled")
                # Integer seconds and asynchronous observer snapshots.
                if abs(delta / hz - dt) > 4:
                    review.add(k + " interval rate")
        prev = row
    summary = {}
    if prev:
        sec = prev["elapsed"]
        packets = prev["packets"] - first["packets"]
        wraps = prev["wraps"] - first["wraps"]
        low, remainder = divmod(packets * 48, 2**32)
        if wraps not in (low, low + bool(remainder)):
            bad.add("timestamp wraps inconsistent with packet count")
        if sec >= 60:
            for k, hz in (("frame", 48000), ("packets", 1000)):
                delta = prev[k] - first[k]
                if abs(delta / hz - sec) > 4 + sec * 0.001:
                    bad.add(k + " aggregate rate")
        if prev.get("complete") is not True or prev.get("passed") is not True:
            review.add("no successful final record")
        if not hours * 3600 <= sec <= hours * 3600 + 15:
            review.add("duration")
        if not 0.95 * sec / 10 <= prev["samples"] <= sec / 10 + 2:
            review.add("sample count")
        summary.update(elapsed=sec, packetsDelta=packets, wrapsDelta=wraps,
                       lastUnix=prev["time"], samples=prev["samples"])
    else:
        review.add("no usable records")
    return dict(summary, result="FAIL" if bad else "REVIEW" if review else "PASS",
                failures=sorted(bad), review=sorted(review))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("log", type=Path)
    p.add_argument("hours", type=int, choices=(24, 72))
    p.add_argument("--qualification", action="store_true")
    args = p.parse_args()
    with args.log.open(encoding="utf-8-sig") as source:
        result = check(source, args.hours, qualification=args.qualification)
    print(json.dumps(result, indent=2))
    raise SystemExit({"PASS": 0, "FAIL": 1, "REVIEW": 2}[result["result"]])
