"""Independent receiver. Generate local fixtures or inspect L24 RTP on an isolated host."""
import argparse
import json
import math
import socket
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
        (0 if start <= i < start + 4800 else
         round(262144 * math.sin(math.tau * freq * i / 48000))).to_bytes(3, "big", signed=True)
        for i in range(48000)
    )


def fixtures(folder):
    folder.mkdir()
    for ch in range(1, 9):
        with wave.open(str(folder / f"CH{ch}.wav"), "wb") as out:
            out.setparams((1, 3, 48000, 0, "NONE", ""))
            data = marker(ch)
            out.writeframes(b"".join(data[i:i+3][::-1] for i in range(0, len(data), 3)))


class Receiver:
    def __init__(self):
        self.reference = [marker(ch) * 2 for ch in range(1, 9)]
        self.buffers = [bytearray() for _ in range(8)]
        self.errors = [0] * 8
        self.phase = [None] * 8
        self.previous = None
        self.blocks = self.gaps = 0
        self.identity = uuid.uuid4().hex
        self.start = self.last = None

    def packet(self, data, now):
        if len(data) != 1164 or data[0] != 128 or data[1] & 127 != 98:
            self.gaps += 1
            return
        seq, ts, source = struct.unpack_from("!HII", data, 2)
        if self.previous is None:
            self.start = now
        else:
            if (seq, ts, source) != self.previous or not 0 <= now - self.last < .5:
                self.gaps += 1
        self.last = now
        self.previous = (seq + 1) % 65536, (ts + 48) % 2**32, source
        for ch, buf in enumerate(self.buffers):
            offset = 12 + 3 * ch
            for i in range(offset, offset + 1152, 24):
                buf.extend(data[i:i+3])
        if len(self.buffers[0]) < 144000:
            return
        self.blocks += 1
        for ch, buf in enumerate(self.buffers):
            # Tolerate one LSB of 24-bit conversion, including at zero.
            ref = self.reference[ch]
            if self.phase[ch] is None:
                # Locate the only long silence in the loop, even across its boundary.
                quiet = (buf + buf).find(bytes(14400))
                if quiet >= 0:
                    quiet += (-quiet) % 3
                    # A preceding zero crossing may extend the interval by one sample.
                    for d in (0, 3, -3):
                        pos = (14400 * ch - quiet + d) % 144000
                        if self.matches(buf, ref[pos:pos+144000]):
                            self.phase[ch] = pos
                            break
            pos = self.phase[ch]
            if pos is None or not self.matches(buf, ref[pos:pos+144000]):
                self.errors[ch] += 1
            buf.clear()
        return dict(observer=self.identity, start=self.start, end=now,
                    blocks=self.blocks, gaps=self.gaps, errors=self.errors.copy())

    @staticmethod
    def matches(actual, expected):
        if actual == expected:
            return True
        for i in range(0, len(actual), 3):
            a = int.from_bytes(actual[i:i+3], "big", signed=True)
            b = int.from_bytes(expected[i:i+3], "big", signed=True)
            if abs(a-b) > 1:
                return False
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--fixtures", action="store_true")
    parser.add_argument("--interface")
    parser.add_argument("--group")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.fixtures:
        return fixtures(args.path)
    if not all((args.group, args.interface, args.port)):
        parser.error("Укажите --interface, --group и --port из профиля стенда")
    receiver = Receiver()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("", args.port))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(args.group) + socket.inet_aton(args.interface))
        while True:
            report = receiver.packet(sock.recv(65535), time.time())
            if report:
                tmp = args.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(report), encoding="utf8")
                tmp.replace(args.path)


if __name__ == "__main__":
    main()
