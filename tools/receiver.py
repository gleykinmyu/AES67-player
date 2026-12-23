"""Independent receiver. Generate local fixtures or inspect L24 RTP on an isolated host."""

import argparse
from collections import Counter
import json
import math
import queue
import socket
import sys
import threading
import struct
import time
import uuid
import wave
from pathlib import Path


def marker(channel):
    # A one-second loop with a unique frequency and staggered 100 ms mute.
    freq = 300 + 100 * channel
    start = 4800 * (channel - 1)
    return b"".join(
        (
            0
            if start <= i < start + 4800
            else round(262144 * math.sin(math.tau * freq * i / 48000))
        ).to_bytes(3, "big", signed=True)
        for i in range(48000)
    )


def fixtures(folder):
    folder.mkdir()
    for ch in range(1, 9):
        with wave.open(str(folder / f"CH{ch}.wav"), "wb") as out:
            out.setparams((1, 3, 48000, 0, "NONE", ""))
            data = marker(ch)
            out.writeframes(
                b"".join(data[i : i + 3][::-1] for i in range(0, len(data), 3))
            )


class Receiver:
    def __init__(self):
        self.reference = [marker(ch) * 2 for ch in range(1, 9)]
        self.payload = bytearray()
        self.errors = [0] * 8
        self.phase = None
        self.previous = None
        self.blocks = self.gaps = 0
        self.identity = uuid.uuid4().hex
        self.start = self.last = self.last_ns = None

    def packet(self, data, now, *, now_ns=None):
        if len(data) != 1164 or data[0] != 128 or data[1] & 127 != 98:
            self.gaps += 1
            return
        seq, ts, source = struct.unpack_from("!HII", data, 2)
        if self.previous is None:
            self.start = now
        else:
            timely = (
                0 <= now_ns - self.last_ns < 500_000_000
                if now_ns is not None and self.last_ns is not None
                else 0 <= now - self.last < 0.5
            )
            if (seq, ts, source) != self.previous or not timely:
                self.gaps += 1
        self.last, self.last_ns = now, now_ns
        self.previous = (seq + 1) % 65536, (ts + 48) % 2**32, source
        self.payload.extend(data[12:])
        if len(self.payload) < 1152000:
            return
        self.blocks += 1
        channels = []
        for ch in range(8):
            buf = bytearray(144000)
            for j in range(3):
                buf[j::3] = self.payload[3 * ch + j :: 24]
            channels.append(buf)
        if self.phase is None:
            # A displaced CH1 must not make seven healthy channels look bad.
            votes = Counter()
            for ch, buf in enumerate(channels):
                pos = self.locate(buf, self.reference[ch], ch)
                if pos is not None:
                    votes[pos] += 1
                    if votes[pos] > 4:
                        self.phase = pos
                        break
        pos = self.phase
        for ch, buf in enumerate(channels):
            if pos is None or not self.matches(
                buf, self.reference[ch][pos : pos + 144000]
            ):
                self.errors[ch] += 1
        self.payload.clear()
        return dict(
            observer=self.identity,
            start=self.start,
            end=now,
            blocks=self.blocks,
            gaps=self.gaps,
            errors=self.errors.copy(),
        )

    @classmethod
    def locate(cls, buf, ref, ch):
        # The eight channels share one start. Include the first zero crossing
        # after the 4800 muted samples, even when the window wraps.
        doubled = buf + buf
        quiet = doubled.find(bytes(14400))
        if quiet >= 0:
            quiet += (-quiet) % 3
            for shift in (0, 3, -3):
                pos = (14400 * ch - quiet + shift) % 144000
                if cls.matches(buf, ref[pos : pos + 144000]):
                    return pos
        run = 0
        for i in range(0, len(doubled), 3):
            if abs(int.from_bytes(doubled[i : i + 3], "big", signed=True)) <= 1:
                run += 1
            else:
                if run >= 4800:
                    pos = (14400 * ch - i + 4801 * 3) % 144000
                    if cls.matches(buf, ref[pos : pos + 144000]):
                        return pos
                run = 0
        return None

    @staticmethod
    def matches(actual, expected):
        if actual == expected:
            return True
        for i in range(0, len(actual), 3):
            a = int.from_bytes(actual[i : i + 3], "big", signed=True)
            b = int.from_bytes(expected[i : i + 3], "big", signed=True)
            if abs(a - b) > 1:
                return False
        return True


class Timing:
    """Compare Linux receive timestamps with user-space reads, without storing packets."""

    def __init__(self, sock):
        self.kernel = sys.platform.startswith("linux") and struct.calcsize("@l") == 8
        if self.kernel:
            # Linux LP64 asm-generic/socket.h. Not exposed by all Python builds.
            sock.setsockopt(socket.SOL_SOCKET, 35, 1)  # SO_TIMESTAMPNS_OLD
            sock.setsockopt(socket.SOL_SOCKET, 40, 1)  # SO_RXQ_OVFL
        self.last = None
        self.stats = dict(
            kernel=self.kernel,
            bufferBytes=sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF),
            kernelUs=0,
            readUs=0,
            queueUs=0,
            workUs=0,
            clockUs=0,
            missing=0,
            drops=0,
            violations=0,
        )

    def observe(self, before, read, wall, anc, flags):
        stamp = None
        s = self.stats
        fail = False
        if self.kernel:
            for level, kind, data in anc:
                if level != socket.SOL_SOCKET:
                    continue
                if kind == 35 and len(data) == 16:
                    sec, ns = struct.unpack("@qq", data)
                    stamp = sec * 10**9 + ns
                if kind == 40 and len(data) == 4:
                    (drops,) = struct.unpack("@I", data)
                    fail |= drops != s["drops"]
                    s["drops"] = drops
            if stamp is None or flags & getattr(socket, "MSG_CTRUNC", 8):
                s["missing"] += 1
                fail = True
        intervals = {}
        if stamp is not None:
            intervals["queueUs"] = wall - stamp
        if self.last is not None:
            last_read, last_wall, last_stamp = self.last
            intervals["readUs"] = read - last_read
            intervals["workUs"] = before - last_read
            intervals["clockUs"] = abs((wall - last_wall) - (read - last_read))
            if stamp is not None and last_stamp is not None:
                intervals["kernelUs"] = stamp - last_stamp
        for key, ns in intervals.items():
            s[key] = max(s[key], ns // 1000)
            fail |= not 0 <= ns < 500_000_000
        self.last = read, wall, stamp
        s["violations"] += int(fail)
        return fail


def write_report(path, report):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(report), encoding="utf8")
    tmp.replace(path)


class Publisher:
    """Bound pending output. A failed or stalled writer must stop the feed."""

    def __init__(self, path):
        self.path = path
        self.pending = queue.Queue(maxsize=1)
        self.failure = None
        self.max_us = 0
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, report):
        if self.failure:
            raise RuntimeError("Ошибка публикации отчёта") from self.failure
        report["timing"]["publishUs"] = self.max_us
        self.pending.put_nowait(report)

    def _run(self):
        try:
            while True:
                report = self.pending.get()
                if report is None:
                    return
                start = time.monotonic_ns()
                write_report(self.path, report)
                self.max_us = max(self.max_us, (time.monotonic_ns() - start) // 1000)
        except Exception as exc:
            self.failure = exc


def listen(sock, path, receiver, timing, source=None):
    publisher = Publisher(path)
    while True:
        before = time.monotonic_ns()
        if timing.kernel:
            data, anc, flags, addr = sock.recvmsg(65535, 128)
        else:
            data, addr = sock.recvfrom(65535)
            anc, flags = (), 0
        read, wall = time.monotonic_ns(), time.time_ns()
        violation = timing.observe(before, read, wall, anc, flags)
        if source and addr[0] != source:
            receiver.gaps += 1
            continue
        previous = receiver.gaps
        report = receiver.packet(data, wall / 1e9, now_ns=wall)
        if violation and receiver.gaps == previous:
            receiver.gaps += 1
        if report:
            report.update(gaps=receiver.gaps, timing=timing.stats.copy())
            publisher.submit(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--fixtures", action="store_true")
    parser.add_argument("--interface")
    parser.add_argument("--group")
    parser.add_argument("--source")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.fixtures:
        return fixtures(args.path)
    if not all((args.group, args.interface, args.port)):
        parser.error("Укажите --interface, --group и --port из профиля стенда")
    receiver = Receiver()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024**2)
        timing = Timing(sock)
        sock.bind(("", args.port))
        sock.setsockopt(
            socket.IPPROTO_IP,
            socket.IP_ADD_MEMBERSHIP,
            socket.inet_aton(args.group) + socket.inet_aton(args.interface),
        )
        listen(sock, args.path, receiver, timing, args.source)


if __name__ == "__main__":
    main()
