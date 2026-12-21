import zipfile, io, struct
from common.diagnostics import Monitor
from player.rtp import Monitor as RTP


def test_issues(tmp_path):
    m = Monitor(tmp_path)
    m.flag("PTP", True)
    m.flag("PTP", False)
    assert m.summary()["hasUnacknowledged"]
    m.ack("PTP")
    m.flag("PTP", True)
    assert m.summary()["hasUnacknowledged"]
    m.ack("PTP")
    assert m.summary()["health"] == "error" and not m.summary()["hasUnacknowledged"]
    assert m.summary()["issues"][0]["count"] == 2
    assert set(zipfile.ZipFile(io.BytesIO(m.archive())).namelist()) == {
        "metrics.json",
        "events.csv",
        "health.json",
    }


def test_rtp():
    def packet(i, source=1, offset=0):
        return (
            struct.pack(
                "!BBHII",
                128,
                98,
                (65534 + i) % 65536,
                (2**32 - 48 + i * 48 + offset) % 2**32,
                source,
            )
            + b"\x80"
            + bytes(1151)
        )

    m = RTP()
    for i in [0, 1, 3, 3, 2, 104]:
        m.packet(packet(i))
    assert (
        m.stats["timestamp"] == 0
        and m.stats["gaps"] == 100
        and m.stats["duplicate"] == 1
        and m.stats["late"] == 1
    )
    m.packet(packet(105, offset=1))
    m.packet(packet(106, 2))
    assert m.stats["ssrc"] == 1 and m.stats["timestamp"] == 1
    assert m.report()["pcmPeak"] == [1] + [0] * 7
