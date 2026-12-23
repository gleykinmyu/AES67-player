"""Sender-side RAVENNA telemetry. Inspect only outgoing RTP headers on the configured NIC."""

from collections import deque
import uuid
import signal
import re
import ipaddress
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import time
import urllib.request


class CaptureStats:
    def __init__(self):
        self.tail = b""
        self.updated = None
        self.value = None

    def feed(self, chunk, now):
        lines = (self.tail + chunk).split(b"\n")
        self.tail = lines.pop()[-512:]
        for line in lines:
            match = re.search(rb"(\d+) (?:packets? )?dropped by kernel", line)
            if match:
                self.updated = now
                self.value = int(match[1])

    def drops(self, now):
        if self.updated is not None and 0 <= now - self.updated < 12:
            return self.value


class Counters:
    def __init__(self):
        self.observer = uuid.uuid4().hex
        self.before = deque(maxlen=32)
        self.incident = []
        self.recent_steps = deque(maxlen=32)
        self.forward_us = None
        self.remaining = 0
        self.priority = False
        self.duplicates = self.continuous = self.late = self.reordered = 0
        self.seen = {}
        self.missing = set()
        self.previous = None
        self.total = self.gaps = self.timestamps = self.restarts = 0
        self.first_us = self.latest_us = None
        self.window = self.wraps = 0

    def packet(self, header, captured_us=None):
        if len(header) != 54 or header[14] != 0x45:
            return
        if header[42] != 128 or header[43] & 127 != 98:
            return
        seq, ts, source = struct.unpack_from("!HII", header, 44)
        point = (seq, ts, captured_us)
        forward = True
        anomaly = priority = False
        if self.previous:
            old, stamp, stream = self.previous
            if source != stream:
                self.restarts += 1
                self.seen.clear()
                self.missing.clear()
                anomaly = True
            else:
                step = (seq - old) % 65536
                forward = 0 < step < 32768
                if not forward:
                    if seq in self.missing:
                        self.late += 1
                        self.missing.remove(seq)
                    elif seq in self.seen:
                        self.duplicates += 1
                    else:
                        self.reordered += 1
                elif step > 1:
                    self.missing.update(
                        (seq - n) % 65536 for n in range(1, min(step, 1025))
                    )
                if step != 1:
                    anomaly = True
                    self.gaps += 1
                if ts != (stamp + 48) % (1 << 32):
                    self.timestamps += 1
                    if step == 1:
                        priority = True
                        self.continuous += 1
                        # A later trigger can replace the header window before
                        # the next poll. Keep the relative steps separately.
                        self.recent_steps.append(
                            dict(
                                number=self.continuous,
                                packet=self.total + 1,
                                sampleStep=(ts - stamp + 2**31) % 2**32 - 2**31,
                                elapsedUs=(
                                    captured_us - self.forward_us
                                    if captured_us is not None and self.forward_us is not None
                                    else None
                                ),
                            )
                        )
                        anomaly = True
                elif forward and ts < stamp:
                    self.wraps += 1
        self.total += 1
        if forward:
            self.previous = seq, ts, source
            self.forward_us = captured_us
            if self.total % 512 == 0:
                self.missing = {n for n in self.missing if (seq - n) % 65536 < 1024}
        self.seen[seq] = None
        if len(self.seen) > 1024:
            del self.seen[next(iter(self.seen))]
        if anomaly and (not self.remaining or (priority and not self.priority)):
            self.priority = priority
            self.incident = list(self.before)
            self.remaining = 33
        if self.remaining:
            self.incident.append(point)
            self.remaining -= 1
        self.before.append(point)
        if self.first_us is None:
            self.first_us = captured_us
            self.window = self.total
        self.latest_us = captured_us

    def rate(self):
        # libpcap delivers batches. Use packet capture timestamps, not pipe reads.
        if self.first_us is None or self.latest_us <= self.first_us:
            return 0
        elapsed = self.latest_us - self.first_us
        rate = round((self.total - self.window) * 1_000_000 / elapsed)
        self.first_us, self.window = self.latest_us, self.total
        return rate


def daemon(path):
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with local.open("http://127.0.0.1:18067/api/" + path, timeout=0.6) as response:
        return json.load(response)


def target():
    sources = [
        s
        for s in daemon("sources")["sources"]
        if s["enabled"]
        and s["payload_type"] == 98
        and s["codec"] == "L24"
        and s["max_samples_per_packet"] == 48
        and len(s["map"]) == 8
    ]
    if len(sources) != 1:
        raise ValueError("SOURCE")
    address = ipaddress.IPv4Address(sources[0]["address"])
    if not address.is_multicast:
        raise ValueError("ADDRESS")
    return str(address)


def observe(nic, address, output):
    # Ethernet, IPv4, UDP and RTP fixed headers only. No media bytes in output.
    args = [
        "/usr/bin/tcpdump",
        "-n",
        "-p",
        "-Q",
        "out",
        "-i",
        nic,
        "-s",
        "54",
        "-w",
        "-",
        "ip and udp and dst host " + address + " and udp[4:2]=1172 and udp[9]&127=98",
    ]
    capture = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "LC_ALL": "C"},
        bufsize=0,
    )
    stats = CaptureStats()
    now = time.monotonic()
    start = now
    buf = bytearray()
    counts = Counters()
    last = changes = 0
    master = None
    order = None
    check = now + 15
    query = now + 5
    try:
        while capture.poll() is None:
            readable = select.select([capture.stdout, capture.stderr], [], [], 0.25)[0]
            if capture.stderr in readable:
                diagnostic = os.read(capture.stderr.fileno(), 4096)
                if not diagnostic:
                    break
                stats.feed(diagnostic, time.monotonic())
            if capture.stdout in readable:
                chunk = os.read(capture.stdout.fileno(), 65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if order is None and len(buf) >= 24:
                    order = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}[
                        bytes(buf[:4])
                    ]
                    if struct.unpack_from(order + "I", buf, 20)[0] != 1:
                        raise ValueError("ETHERNET")
                    del buf[:24]
                while order and len(buf) >= 16:
                    sec, usec, size = struct.unpack_from(order + "III", buf)
                    if size > 54:
                        raise ValueError("SNAPLEN")
                    if len(buf) < size + 16:
                        break
                    counts.packet(buf[16 : 16 + size], sec * 1_000_000 + usec)
                    del buf[: 16 + size]
            now = time.monotonic()
            if now - start < 1:
                continue
            if now >= query and counts.total:
                # tcpdump on Linux reports counters without interrupting capture.
                capture.send_signal(signal.SIGUSR1)
                query = now + 5
            if now >= check:
                if target() != address:
                    raise RuntimeError("SOURCE_CHANGED")
                check = now + 15
            ptp = daemon("ptp/status")
            if ptp.get("status") == "locked" and ptp.get("gmid"):
                if master and master != ptp["gmid"]:
                    changes += 1
                master = ptp["gmid"]
            delta = counts.total - last
            metrics = dict(
                timestamp=time.time(),
                rtp=delta > 0,
                packetRate=counts.rate(),
                packets=counts.total,
                observer=counts.observer,
                continuousErrors=counts.continuous,
                continuousSteps=list(counts.recent_steps),
                duplicates=counts.duplicates,
                late=counts.late,
                reordered=counts.reordered,
                captureDrops=stats.drops(now),
                incident=counts.incident,
                timestampWraps=counts.wraps,
                rtpGaps=counts.gaps,
                rtpTimestamps=counts.timestamps,
                streamChanges=counts.restarts,
                gmChanges=changes,
                jitter=ptp.get("jitter"),
            )
            tmp = output.with_suffix(".tmp")
            tmp.write_text(json.dumps(metrics))
            tmp.replace(output)
            start, last = now, counts.total
    finally:
        capture.terminate()
        capture.wait(timeout=3)


if __name__ == "__main__":
    output = Path(os.environ.get("PLAYER_METRICS", "/run/player-telemetry/status.json"))
    observe(os.environ["AUDIO_IF"], target(), output)
