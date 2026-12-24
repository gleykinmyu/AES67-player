"""Independent engineering monitor for eight-channel L24 with P2 on CH2."""
import argparse
import json
import math
from pathlib import Path
import socket
import struct
import time


class Stream:
    def __init__(self):
        self.previous = None
        self.stamp = None
        self.count = self.seq = self.ts = self.changes = 0
        self.missing = self.drops = self.invalid = self.timeouts = 0
        self.early = self.late = self.longest = 0
        self.active = [0] * 8
        self.incidents = []

    def add(self, data, stamp, drops):
        if drops is not None:
            self.drops = drops
        if len(data) != 1164 or data[0] != 128 or data[1] & 127 != 98:
            self.invalid += 1
            return
        if stamp is None:
            self.missing += 1
        elif self.stamp is not None:
            dt = stamp - self.stamp
            self.longest = max(dt, self.longest)
            self.early += dt < 100000
            self.late += dt > 2000000
        self.stamp = stamp
        seq, ts, src = struct.unpack_from("!HII", data, 2)
        self.count += 1
        if self.previous is not None:
            a, b, c = self.previous
            ds = (seq - a) % 65536
            step = (ts - b + 2**31) % 2**32 - 2**31
            self.seq += ds != 1
            self.ts += step != 48
            self.changes += src != c
            if (ds != 1 or step != 48 or src != c) and len(self.incidents) < 64:
                self.incidents.append((self.count, ds, step, src != c))
        self.previous = seq, ts, src
        for ch in range(8):
            pos = 12 + ch * 3
            if any(data[pos::24]) or any(data[pos+1::24]) or any(data[pos+2::24]):
                self.active[ch] += 1

    def report(self, start, elapsed, done, quiet):
        keys = ("count", "seq", "ts", "changes", "missing", "drops", "invalid",
                "timeouts", "early", "late", "longest", "active", "incidents")
        return dict(start=start, utc=time.time(), elapsed=round(elapsed, 3),
                    complete=done, quietWindows=quiet,
                    **{k: getattr(self, k) for k in keys})


def run(args):
    stream = Stream()
    with args.log.open("x") as log, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024**2)
        sock.setsockopt(socket.SOL_SOCKET, 35, 1)  # SO_TIMESTAMPNS on Linux LP64
        sock.setsockopt(socket.SOL_SOCKET, 40, 1)  # SO_RXQ_OVFL
        sock.bind(("", args.port))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(args.group) + socket.inet_aton(args.interface))
        sock.settimeout(1)
        start, origin = time.time(), time.monotonic()
        next_report = 5
        previous = quiet = 0
        while True:
            try:
                data, ancillary, flags, source = sock.recvmsg(2048, 128)
            except socket.timeout:
                stream.timeouts += 1
            else:
                if source[0] != args.source or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                    stream.invalid += 1
                else:
                    stamp = drops = None
                    for level, kind, value in ancillary:
                        if level == socket.SOL_SOCKET and kind == 35:
                            sec, ns = struct.unpack("@qq", value)
                            stamp = sec * 10**9 + ns
                        if level == socket.SOL_SOCKET and kind == 40:
                            drops, = struct.unpack("@I", value)
                    stream.add(data, stamp, drops)
            elapsed = time.monotonic() - origin
            done = elapsed >= args.seconds
            if elapsed >= next_report or done:
                quiet += previous == stream.active[1] and not done
                previous = stream.active[1]
                print(json.dumps(stream.report(start, elapsed, done, quiet)), file=log, flush=True)
                if done:
                    break
                next_report = (math.floor(elapsed / 30) + 1) * 30
    return int(bool(stream.seq or stream.ts or stream.changes or stream.missing
                    or stream.drops or stream.invalid or stream.timeouts
                    or not stream.active[1] or any(stream.active[:1] + stream.active[2:])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("group", "source", "interface"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--seconds", required=True, type=int)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    if args.seconds <= 0 or struct.calcsize("@l") != 8:
        parser.error("Positive duration and Linux LP64 required")
    raise SystemExit(run(args))
