from player.tests.test_runtime_v2 import installation, apply, command, wait_for, call
import time


def check_stop_pcm(raw, frame, latency):
    # Use channel 5, which carries the constant music marker alone.
    assert all(any(raw[i * 24 + 12 : i * 24 + 15]) for i in range(frame - 480, frame))
    end = max(
        i
        for i in range(frame - 480, len(raw) // 24)
        if any(raw[i * 24 + 12 : i * 24 + 15])
    )
    print(
        "StopAll ack ms",
        round(latency * 1000, 2),
        "File upper bound ms",
        (end - frame + 1) / 48,
    )
    assert end - frame + 1 <= 4800


def test_stop_during_prepare(player, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    doc = installation(tmp_path)
    apply(doc)
    command(11)
    wait_for(lambda ps: ps["11"]["position"] > 0.15)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(apply, doc, 2)
        time.sleep(0.25)
        assert not pending.done()
        path = tmp_path / "test.raw"
        frame = path.stat().st_size // 24
        start = time.monotonic()
        reply = call("stopAll")
        latency = time.monotonic() - start
        assert reply["status"] == "accepted" and latency <= 0.1
        assert not pending.done()
        pending.result(timeout=8)
        assert time.monotonic() - start >= 4.5
    time.sleep(0.25)
    raw = path.read_bytes()
    assert len(raw) > (frame + 48000 * 4) * 24
    check_stop_pcm(raw, frame, latency)
    assert call("status")["players"]["11"]["status"] == "stopped"


def test_stalled_output(player, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from player.ipc import Error
    import pytest

    doc = installation(tmp_path)
    apply(doc)
    command(11)
    wait_for(lambda ps: ps["11"]["position"] > 0.1)
    command(41, relative=24000)
    flag = tmp_path / "stall-output"
    flag.touch()
    for _ in range(100):
        if (tmp_path / "output-blocked").exists():
            break
        time.sleep(0.01)
    assert (tmp_path / "output-blocked").exists()
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(apply, doc, 2)
        time.sleep(0.1)
        try:
            start = time.monotonic()
            receipt = call("stopAll")
            assert time.monotonic() - start <= 0.1
            assert not receipt["checkpointed"]
            with pytest.raises(Error, match="OUTPUT_STALLED"):
                pending.result(timeout=2)
        finally:
            flag.unlink()
    time.sleep(0.65)
    state = call("status", since=0)
    assert state["revision"] == 1 and state["stopEpoch"] == receipt["stopEpoch"]
    assert all(p["status"] == "stopped" for p in state["players"].values())
    apply(doc, 2)


def test_full_schedule_stop(player, tmp_path):
    apply(installation(tmp_path))
    command(11)
    wait_for(lambda ps: ps["11"]["position"] > 0.15)
    future = [command(41, relative=48000 * 60)["commandId"] for _ in range(1025)]
    time.sleep(0.15)
    state = call("status", since=0)
    assert any(
        e["commandId"] == future[-1] and e["type"] == "rejected"
        for e in state["events"]
    )
    path = tmp_path / "test.raw"
    frame = path.stat().st_size // 24
    start = time.monotonic()
    reply = call("stopAll")
    latency = time.monotonic() - start
    assert reply["status"] == "accepted" and latency <= 0.1
    time.sleep(0.3)
    raw = path.read_bytes()
    assert len(raw) > (frame + 9600) * 24
    check_stop_pcm(raw, frame, latency)
    state = call("status", since=0)
    assert {e["commandId"] for e in state["events"] if e["type"] == "cancelled"} == set(
        future[:-1]
    )
    assert all(p["status"] == "stopped" for p in state["players"].values())
