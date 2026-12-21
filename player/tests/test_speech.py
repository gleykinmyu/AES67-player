"""Measure speech replacement and event boundaries on an isolated File sink."""

import hashlib, io, struct, time, wave
from player.ipc import call


def test_replacement(player, tmp_path):
    process, _, _ = player
    tracks = []
    for number, level in enumerate([8192, -8192], 1):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(struct.pack("<h", level) * 144000)
        data = buf.getvalue()
        h = hashlib.sha256(data).hexdigest()
        (tmp_path / "media" / h).write_bytes(data)
        tracks.append(dict(id=number, file=h))
    block = dict(kind="messages", tracks=tracks, inMs=10, outMs=10)
    call(
        "apply",
        config=dict(
            schemaVersion=1,
            revision=1,
            blocks={"s": block},
            links=[dict(block="s", output=1)],
        ),
    )

    def play(i):
        reply = call("command", action="play", block="s", message=i, revision=1)
        time.sleep(0.12)
        return reply["commandId"]

    first = play(1)
    repeat = play(1)
    second = play(2)
    call("command", action="stop", block="s", revision=1)
    time.sleep(0.2)
    s = call("status", since=0)
    assert not s["drops"]
    assert s["blocks"]["s"]["status"] == "stopped"
    events = s["events"]
    assert [e["commandId"] for e in events if e["type"] == "started"] == [first, second]

    def frame(number, kind):
        (one,) = [
            e["frame"] for e in events if e["commandId"] == number and e["type"] == kind
        ]
        return one + 240

    mid = frame(second, "started")
    assert frame(first, "interrupted") == mid
    assert frame(first, "started") < frame(repeat, "ignored") < mid
    end = frame(second, "stopped")
    process.terminate()
    process.wait()
    raw = (tmp_path / "test.raw").read_bytes()

    def sample(i):
        return int.from_bytes(raw[24 * i : 24 * i + 3], "little", signed=True)

    before = sample(mid - 481)
    after = sample(mid + 480)
    assert before > 2000000 and abs(before + after) < 3
    for i in range(480):
        assert abs(sample(mid - 480 + i) - before * (479 - i) / 480) < 5
        assert abs(sample(mid + i) - after * (i + 1) / 480) < 5
    assert len(raw) > 24 * (end + 480)
    assert all(sample(n) == 0 for n in range(end, end + 480))
