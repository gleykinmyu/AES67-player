from player import clock_start
from player.clock_start import settled


def run(n, drift=0, gap=1_000_000_000):
    return [(i * gap, i * (gap + drift)) for i in range(n)]


def test_cold_clock():
    assert not settled([None] * 100)
    assert not settled(run(5))
    assert settled(run(6))
    assert not settled(run(5) + [None] + run(5))


def test_rate_and_missing_samples():
    assert settled(run(6, 100_000))
    assert not settled(run(60, 100_001))
    assert not settled(run(60, -4_900_000))
    assert not settled(run(6, gap=2_000_000_000))
    assert settled(run(20, -4_900_000) + run(6))


def test_unsynchronized_or_delayed_read(monkeypatch):
    ticks = iter([0, 2, 0, 50_001, 0, 4])
    monkeypatch.setattr(clock_start.time, "CLOCK_MONOTONIC_RAW", 4, raising=False)
    monkeypatch.setattr(clock_start.time, "clock_gettime_ns", lambda _: next(ticks), raising=False)
    monkeypatch.setattr(clock_start.time, "monotonic_ns", lambda: 7)
    monkeypatch.setattr(clock_start, "synchronized", lambda: False)
    assert clock_start.sample() is None
    monkeypatch.setattr(clock_start, "synchronized", lambda: True)
    assert clock_start.sample() is None
    assert clock_start.sample() == (2, 7)
