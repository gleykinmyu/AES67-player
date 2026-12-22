import struct

from player.observe import Counters


def test_sender_headers():
    counters = Counters()

    def header(seq, ts, stream=1):
        data = bytearray(54)
        data[14] = 0x45
        struct.pack_into("!BBHII", data, 42, 128, 98, seq, ts, stream)
        return data

    counters.packet(b"short")
    counters.packet(header(65535, 2**32 - 48), 12000)
    counters.packet(header(0, 0), 13000)
    assert counters.wraps == 1 and counters.rate() == 1000
    assert counters.rate() == 0
    assert counters.total == 2 and counters.gaps == counters.timestamps == 0
    counters.packet(header(2, 96))
    counters.packet(header(1, 4800, 2))
    assert counters.total == 4
    assert counters.gaps == counters.timestamps == counters.restarts == 1


def test_soak_detects_stalls_and_resets():
    from player.soak import problems

    first = dict(
        ready=True,
        locked=True,
        rtp=True,
        engine="a",
        frame=1,
        packets=1,
        xruns=0,
        drops=0,
        gaps=0,
        timestamps=0,
        streamChanges=0,
        masterChanges=0,
    )
    second = dict(first, frame=2, packets=2, wraps=1)
    assert problems(None, first) == problems(first, second) == []
    assert problems(first, first) == ["frame", "packets"]
    assert problems(first, dict(second, locked=False, gaps=1, engine="b")) == [
        "locked",
        "engine",
        "gaps",
    ]
