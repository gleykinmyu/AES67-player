import struct
from player.observe import Counters
from player.soak import problems


def test_anomaly_context():
    c = Counters()

    def feed(n, t):
        h = bytearray(54)
        h[14] = 69
        struct.pack_into("!BBHII", h, 42, 128, 98, n, t, 12345678)
        c.packet(h, 1000 * c.total)

    feed(65535, 2**32 - 48)
    feed(0, 0)
    feed(2, 96)
    feed(1, 48)
    feed(2, 96)
    feed(3, 145)
    for i in range(4, 100):
        feed(i, 48 * i + 1)
    assert c.continuous == c.duplicates == c.late == c.wraps == 1
    assert len(c.incident) <= 65 and c.incident[-1][0] == 35
    assert "12345678" not in str(c.incident)


def test_reset():
    s = dict(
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
        wraps=2,
        observer="a",
        sampleTime=1,
    )
    assert set(
        problems(s, dict(s, frame=2, packets=2, wraps=0, observer="b", sampleTime=25))
    ) == {"observer", "wraps", "interval"}
