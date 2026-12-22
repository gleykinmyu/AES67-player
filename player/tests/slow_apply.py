from player.tests.test_runtime_v2 import installation, apply, command, wait_for, call
import time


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
    # Use channel 5, which carries the constant music marker alone.
    assert all(any(raw[i*24+12:i*24+15]) for i in range(frame-480, frame))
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
    assert call("status")["players"]["11"]["status"] == "stopped"
