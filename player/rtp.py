"""Independent offline L24 checks, no multicast subscription."""

import struct, sys, json, argparse
from collections import Counter
from pathlib import Path


class Monitor:
    def __init__(self):
        self.last = None
        self.stats = Counter()
        self.peaks = [0] * 8
        self.seen = set()
        self.missing = set()

        self.previous_us = None
        self.intervals = self.elapsed = 0
        self.min_interval = self.max_interval = None

    def arrival(self, us):
        if self.previous_us is not None:
            delta = us - self.previous_us
            if delta < 0:
                self.stats["clockBackwards"] += 1
            else:
                self.min_interval = (
                    delta
                    if self.min_interval is None
                    else min(delta, self.min_interval)
                )
                self.max_interval = (
                    delta
                    if self.max_interval is None
                    else max(delta, self.max_interval)
                )
                self.elapsed += delta
                self.intervals += 1
        self.previous_us = us

    def packet(self, p):
        if len(p) < 12:
            self.stats["short"] += 1
            return
        v, pt, seq, ts, ssrc = struct.unpack_from("!BBHII", p)
        if v != 128 or pt & 127 != 98:
            self.stats["format"] += 1
            return
        self.stats["packets"] += 1
        if len(p) == 1164:
            self.stats["pcm"] += 1
            for i in range(12, 1164, 3):
                c = (i - 12) // 3 % 8
                self.peaks[c] = max(
                    self.peaks[c], abs(int.from_bytes(p[i : i + 3], "big", signed=True))
                )
        elif len(p) < 1164:
            self.stats["truncated"] += 1
        else:
            self.stats["payload"] += 1
        if self.last:
            s, t, src = self.last
            step = (seq - s) % 65536
            if ssrc != src:
                self.stats["ssrc"] += 1
                self.missing.clear()
                self.seen.clear()
            elif step == 0 or step >= 32768:
                if seq in self.missing:
                    self.stats["late"] += 1
                    self.stats["gaps"] -= 1
                    self.missing.remove(seq)
                    if (ts - t) % 2**32 != ((step - 65536) * 48) % 2**32:
                        self.stats["timestamp"] += 1
                elif seq in self.seen:
                    self.stats["duplicate"] += 1
                else:
                    self.stats["reorder"] += 1
                self.seen.add(seq)
                return
            else:
                if (ts - t) % 2**32 != 48 * step:
                    self.stats["timestamp"] += 1
                if step > 1:
                    self.stats["gaps"] += step - 1
                    self.missing.update(
                        (s + i) % 65536 for i in range(max(1, step - 1024), step)
                    )
        self.last = (seq, ts, ssrc)
        self.seen.add(seq)
        if len(self.seen) > 2048:
            self.seen = {n for n in self.seen if (seq - n) % 65536 < 1024}
        if self.missing and self.stats["packets"] % 512 == 0:
            self.missing = {n for n in self.missing if (seq - n) % 65536 < 1024}

    def report(self):
        return dict(
            counters=dict(self.stats),
            arrivalUs=dict(
                min=self.min_interval,
                max=self.max_interval,
                mean=self.elapsed / self.intervals if self.intervals else None,
            ),
            pcmPeak=(
                [round(x / 8388608, 6) for x in self.peaks]
                if self.stats["pcm"]
                else None
            ),
        )


def packets(stream):
    header = stream.read(24)
    endian = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}[header[:4]]
    if struct.unpack(endian + "I", header[20:])[0] != 1:
        raise ValueError("Ethernet")
    while rec := stream.read(16):
        sec, usec, size, _ = struct.unpack(endian + "IIII", rec)
        if size > 65536:
            raise ValueError("size")
        frame = stream.read(size)
        if len(frame) != size:
            raise EOFError
        i = 14
        while frame[i - 2 : i] in (b"\x81\x00", b"\x88\xa8"):
            i += 4
        if frame[i - 2 : i] != b"\x08\x00" or len(frame) < i + 20 or frame[i + 9] != 17:
            continue
        start = i + 4 * (frame[i] & 15)
        if len(frame) < start + 8:
            continue
        _, port, length, _ = struct.unpack_from("!HHHH", frame, start)
        yield ".".join(map(str, frame[i + 16 : i + 20])), port, frame[
            start + 8 : start + length
        ], length - 8, sec * 1000000 + usec


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("group")
    a.add_argument("--port", type=int, default=5004)
    a.add_argument("--headers", action="store_true")
    a.add_argument("--hours", type=float, choices=(0.5, 1, 8, 24, 26, 72))
    args = a.parse_args()
    m = Monitor()
    try:
        for dst, port, p, size, us in packets(sys.stdin.buffer):
            if (dst, port) == (args.group, args.port):
                if size != 1164:
                    m.stats["invalidLength"] += 1
                m.arrival(us)
                m.packet(p)
                if m.stats["packets"] % 60000 == 0:
                    print(json.dumps(m.report()), flush=True)
    finally:
        print(json.dumps(m.report()))
    if (not args.headers and m.stats["truncated"]) or (
        args.hours and m.stats["packets"] < args.hours * 3600000 - 2000
    ):
        sys.exit(1)
    if not m.stats["packets"] or any(
        m.stats[k]
        for k in (
            "timestamp",
            "gaps",
            "ssrc",
            "format",
            "payload",
            "invalidLength",
            "short",
            "duplicate",
            "late",
            "reorder",
        )
    ):
        sys.exit(1)
