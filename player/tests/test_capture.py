"""Offline Ethernet and tagged L24 fixtures, no network access."""

import subprocess, struct, sys, json


def capture(snap, declared=1172):
    eth = bytes(12) + bytes.fromhex("810000070800")
    ip = bytes.fromhex("450004a80000000040110000c0000201ef000001")
    udp = struct.pack("!HHHH", 5004, 5004, declared, 0)
    rtp = struct.pack("!BBHII", 128, 98, 100, 0, 7) + bytes(1152)
    frame = eth + ip + udp + rtp
    raw = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, snap, 1)
    return (
        raw + struct.pack("<IIII", 0, 0, len(frame[:snap]), len(frame)) + frame[:snap]
    )


def test_headers_and_pcm():
    def run(data, *args):
        p = subprocess.run(
            [sys.executable, "-m", "player.rtp", "239.0.0.1", *args],
            input=data,
            capture_output=True,
        )
        return p.returncode, json.loads(p.stdout)["pcmPeak"]

    assert run(capture(1500)) == (0, [0] * 8)
    assert run(capture(96)) == (1, None)
    assert run(capture(96), "--headers") == (0, None)
    assert run(capture(96), "--headers", "--hours", "24") == (1, None)
    assert run(capture(96, 230), "--headers") == (1, None)
