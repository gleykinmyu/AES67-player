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
    baseline = dict(first, timing={"renderOverruns": 3})
    for count in (4, 0, None):
        later = dict(second, timing={"renderOverruns": count, "renderUs": {"max": 180}})
        assert problems(baseline, later) == ["renderOverruns"]
    assert problems(baseline, dict(second, timing={"renderOverruns": 3})) == []
    for extra in ([], ["timingLost"]):
        assert problems(dict(first, timing={"lost": 0}),
                        dict(second, timing={"lost": 1}, programErrors=extra)) == ["timingLost"]
    assert problems(first, first) == ["frame", "packets"]
    assert problems(first, dict(second, locked=False, gaps=1, engine="b")) == [
        "locked",
        "engine",
        "gaps",
    ]


def test_unknown_coverage_is_not_success(monkeypatch):
    import io
    import json
    from player import soak

    for missing in ("observer", "captureDrops", "continuousErrors", None):
        row = dict(
            ready=True,
            locked=True,
            rtp=True,
            engine="e",
            observer="o",
            frame=1,
            packets=1,
            xruns=0,
            drops=0,
            gaps=0,
            timestamps=0,
            streamChanges=0,
            masterChanges=0,
            continuousErrors=0,
            captureDrops=0,
        )
        if missing:
            row[missing] = None
        monkeypatch.setattr(soak, "sample", lambda: row)
        log = io.StringIO()
        assert soak.run(log, 0) == (2 if missing else 0)
        assert json.loads(log.getvalue())["passed"] is (None if missing else True)


def test_music_coverage():
    from player.soak import program_metrics

    state = {
        "players": {"7": {"status": "playing", "mute": False}},
        "outputs": [{"post": {"peak": 0.0}}, {"post": {"peak": 0.3}}],
        "timing": {"lost": 0, "renderUs": {"max": 5000}},
    }
    assert program_metrics(state, 7, (2,))["programErrors"] == []
    assert program_metrics(state, 7, (1,))["programErrors"] == ["noSignal"]
    state["players"]["7"]["status"] = "stopped"
    state["timing"]["renderUs"]["max"] += 1
    state["timing"]["lost"] = 1
    assert program_metrics(state, 7, (2,))["programErrors"] == [
        "program",
        "timingLost",
        "render",
    ]


def test_delayed_pair_and_reordered_headers():
    from player.soak import timing_anomalies

    # Synthetic counters with the measured intervals of the pilot incident.
    c = Counters()
    for i, (offset, us) in enumerate([(0, 0), (96, 2076), (96, 2092), (144, 2812)]):
        data = bytearray(54)
        data[14] = 0x45
        struct.pack_into(
            "!BBHII", data, 42, 128, 98, (65535+i) % 65536, (offset-48) % 2**32, 1
        )
        c.packet(data, us)
    assert c.continuous == c.timestamps == 2 and c.gaps == 0
    assert timing_anomalies(c.incident) == [
        dict(seqStep=1, sampleStep=96, errorSamples=48, elapsedUs=2076),
        dict(seqStep=1, sampleStep=0, errorSamples=-48, elapsedUs=16),
    ]
    rows = timing_anomalies([(1, 48, 0), (3, 144, 1), (2, 96, 2), (2, 96, 3)])
    assert [x["seqStep"] for x in rows] == [2, -1, 0]
    assert all(x["errorSamples"] == 0 for x in rows)
    assert timing_anomalies([(65535, 2**32 - 48, 1), (0, 0, 2)]) == []


def test_separate_timestamp_errors_survive_window_replacement():
    c = Counters()
    stamp = 2**32 - 48
    for i in range(100):
        data = bytearray(54)
        data[14] = 0x45
        if i:
            stamp += 96 if i == 12 else 0 if i == 85 else 48
        struct.pack_into("!BBHII", data, 42, 128, 98, i, stamp % 2**32, 1)
        c.packet(data, i * 1000)
    assert c.continuous == 2 and c.gaps == 0
    assert [v["sampleStep"] for v in c.recent_steps] == [96, 0]
    assert [v["packet"] for v in c.recent_steps] == [13, 86]
    assert all(v["elapsedUs"] == 1000 for v in c.recent_steps)
    for i in range(100, 150):
        struct.pack_into("!H", data, 44, i)
        c.packet(data, i * 1000)
    assert len(c.recent_steps) == 32
    assert c.recent_steps[-1]["number"] == c.continuous == 52
