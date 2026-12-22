from player.tests.test_runtime_v2 import installation, tone, command, call, wait_for
from player.ipc import encode, Error
import time
from player.model_v2 import Installation


def test_size():
    overhead = len(encode(dict(key="", config="")))
    assert len(encode(dict(key="", config="a" * (2097152 - overhead)))) == 2097152
    try:
        encode(dict(key="", config="a" * (2097153 - overhead)))
    except Error as exc:
        assert exc.code == "IPC_SIZE"
    else:
        assert False


def test_distinct(player, tmp_path):
    doc = installation(tmp_path)
    track = doc.players[0].tracks[0]
    doc.players[0].tracks = [
        track.model_copy(update=dict(tone(tmp_path, i, 200 + i, 72000), stream=True))
        for i in range(1, 101)
    ]
    start = time.monotonic()
    call("apply", config=doc.program(1, lambda *_: {"frames": 72000}))
    print("apply", time.monotonic() - start)
    command(11, track=99)
    wait_for(lambda ps: ps["11"]["track"] == 99 and ps["11"]["position"] > 0.7)
    wait_for(lambda ps: ps["11"]["track"] == 100 and ps["11"]["position"] > 0.8)
    wait_for(lambda ps: ps["11"]["track"] == 1 and ps["11"]["position"] > 0.6)
    assert not call("status")["drops"]


def test_32_streams(player, tmp_path):
    doc = installation(tmp_path).model_dump()
    music, _, _, speech = doc["players"]
    doc.update(
        players=[
            dict(
                music if i <= 24 else speech,
                id=i,
                tracks=[dict(music["tracks"][0], stream=True)],
            )
            for i in range(1, 33)
        ],
        routes=[dict(player=i, output=j) for i in range(1, 33) for j in range(1, 9)],
        groups=[],
    )
    config = Installation.model_validate(doc).program(1, lambda *_: {"frames": 144000})
    call("apply", config=config)
    for first in (1, 17):
        call(
            "command",
            revision=1,
            batch=[dict(player=i, action="play") for i in range(first, first + 16)],
        )
        time.sleep(0.05)
    peak = 0
    start = time.monotonic()
    while time.monotonic() - start < 7:
        status = call("status", since=0)
        peak = max(peak, status["streamWorkers"])
        assert not status["drops"] and not status["xruns"]
        assert all(row["status"] == "playing" for row in status["players"].values())
        assert all(e["type"] != "failed" for e in status["events"])
        time.sleep(0.05)
    print("peak workers", peak)
    assert 32 <= peak <= 64
    call("stopAll")
