"""Sender-side RAVENNA telemetry. Inspect only outgoing RTP headers on the configured NIC."""

import ipaddress
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import time
import urllib.request


class Counters:
    def __init__(self):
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
        if self.previous:
            old, stamp, stream = self.previous
            if source != stream:
                self.restarts += 1
            else:
                if seq != (old + 1) % 65536:
                    self.gaps += 1
                if ts != (stamp + 48) % (1 << 32):
                    self.timestamps += 1
                elif ts < stamp:
                    self.wraps += 1
        self.total += 1
        self.previous = seq, ts, source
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
    capture = subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0)
    now = time.monotonic()
    start = now
    buf = bytearray()
    counts = Counters()
    last = changes = 0
    master = None
    order = None
    check = now + 15
    try:
        while capture.poll() is None:
            if select.select([capture.stdout], [], [], 0.25)[0]:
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
