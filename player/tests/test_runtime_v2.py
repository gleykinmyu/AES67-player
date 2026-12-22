"""Exercise the v2 graph through the real IPC server and the S24 File sink."""

import hashlib
import io
import json
import math
import struct
import time
import wave

import pytest

from player.ipc import Error, call
from player.model_v2 import Installation


def tone(root, number, level, frames=144000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", ""))
        wav.writeframes(struct.pack("<h", level) * frames)
    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    (root / "media" / digest).write_bytes(data)
    return dict(id=number, file=digest)


def installation(root):
    def player(number, role, mode, level):
        return dict(
            id=number,
            name="Источник",
            role=role,
            mode=mode,
            startup="restore" if number == 11 else "stop",
            inMs=0,
            outMs=0,
            loop=True,
            tracks=[tone(root, 31, level), tone(root, 8, -level, 12000)],
        )

    def route(number, ch, **extra):
        return dict(player=number, output=ch, **extra)

    return Installation(
        schemaVersion=2,
        installationId="example",
        players=[
            player(11, "music", "playlist", 2048),
            player(200, "music", "single", 4096),
            player(41, "messages", "single", 1024),
            player(42, "messages", "playlist", 512),
        ],
        groups=[
            dict(id=1, name="Первая", players=[11, 200, 41]),
            dict(id=2, name="Вторая", players=[11, 42]),
        ],
        messages=[dict(id=i, name="Текст") for i in [8, 31]],
        outputs=[dict(name=f"CH{i+1}") for i in range(8)],
        routes=[
            route(
                11, 1, effect="DUCK", depthDb=-20, attackMs=5, holdMs=5, releaseMs=10
            ),
            route(41, 1),
            route(42, 1),
            route(200, 2),
            route(41, 3),
            route(42, 3),
            *(route(i, 4) for i in [11, 200, 41, 42]),
            route(11, 5),
            route(41, 6),
            route(42, 7),
        ],
    )


def apply(doc, revision=1):
    config = doc.program(revision, lambda *_: {})
    assert len(config["blocks"]) == len(doc.players)
    return call("apply", config=config)


def command(player, action="play", revision=1, **kwargs):
    return call("command", revision=revision, player=player, action=action, **kwargs)


def wait_for(check):
    limit = time.monotonic() + 4
    while time.monotonic() < limit:
        state = call("status", since=0)
        if check(state["players"]):
            return state
        time.sleep(0.01)
    pytest.fail("Runtime did not reach expected state")


def test_four_voices(player, tmp_path):
    process, _, _ = player
    doc = installation(tmp_path)
    apply(doc)
    targets = doc.select(groups=[1, 2])
    assert targets == [11, 41, 42, 200]
    batch = [dict(player=i, action="play", track=31) for i in targets]
    reply = call("command", revision=1, batch=batch, relative=4800, requestId="four")
    assert reply == call(
        "command", revision=1, batch=batch, relative=4800, requestId="four"
    )
    status = wait_for(lambda ps: all(p["position"] > 0.08 for p in ps.values()))
    starts = [e for e in status["events"] if e["type"] == "started"]
    assert sorted(e["player"] for e in starts) == targets
    assert {e["track"] for e in starts} == {31}
    frames = {e["player"]: e["frame"] for e in starts}
    assert frames[11] == frames[200] == frames[41] - 240 == frames[42] - 240
    both = status["frame"] - 2400
    assert status["routes"][0]["attenuationDb"] == pytest.approx(-20, abs=0.01)
    command(41, "stop")
    time.sleep(0.08)
    status = wait_for(
        lambda ps: ps["41"]["status"] == "stopped" and ps["42"]["position"] > 0.16
    )
    second = status["frame"] - 2400
    command(42, "stop")
    time.sleep(0.08)
    status = wait_for(
        lambda ps: ps["42"]["status"] == "stopped" and ps["11"]["position"] > 0.25
    )
    music = status["frame"] - 2400
    assert status["routes"][0]["attenuationDb"] == pytest.approx(0, abs=0.01)
    assert status["drops"] == status["xruns"] == 0
    command(42, relative=4800)
    call("stopAll")
    time.sleep(0.2)
    status = call("status", since=0)
    assert all(p["status"] == "stopped" for p in status["players"].values())
    assert any(e["type"] == "cancelled" for e in status["events"])
    process.terminate()
    process.wait(timeout=5)
    raw = (tmp_path / "test.raw").read_bytes()

    def verify(frame, expected):
        # File is interleaved S24_3LE. Allow the limiter's fixed lookahead.
        for n in range(frame + 480, frame + 960):
            start = n * 24
            assert len(raw) >= start + 24
            actual = [
                int.from_bytes(raw[i : i + 3], "little", signed=True) / 256
                for i in range(start, start + 24, 3)
            ]
            assert max(abs(a - b) for a, b in zip(actual, expected)) < 0.03, (n, actual)

    verify(both, [204.8 + 1536, 4096, 1536, 7680, 2048, 1024, 512, 0])
    verify(second, [204.8 + 512, 4096, 512, 6656, 2048, 0, 512, 0])
    verify(music, [2048, 4096, 0, 6144, 2048, 0, 0, 0])
    verify(status["frame"] - 2400, [0] * 8)


@pytest.mark.parametrize("player", ["null", "file:test.raw"], indirect=True)
def test_modes_and_order(player, tmp_path):
    doc = installation(tmp_path)
    apply(doc)
    command(11, track=31)
    wait_for(lambda ps: ps["11"]["position"] > 0.05)
    command(11, track=8)
    wait_for(lambda ps: ps["11"]["track"] == 8)
    command(200, track=8)
    command(42, track=8)
    status = wait_for(
        lambda ps: ps["42"]["track"] == 31
        and ps["11"]["track"] == 31
        and ps["200"]["status"] == "stopped"
    )
    assert {e["player"] for e in status["events"] if e["type"] == "finished"} == {200}
    command(11, "pause")
    before = wait_for(lambda ps: ps["11"]["status"] == "paused")["players"]
    command(11, "gainDb", value=-9)
    doc.players[0].tracks.reverse()
    doc.players.reverse()
    doc.groups.clear()
    # Insert a player whose key moves the existing internal slots.
    doc.players.append(doc.players[0].model_copy(update={"id": 1, "tracks": []}))
    apply(doc, 2)
    after = call("status")["players"]
    assert after["1"]["status"] == "empty"
    assert after["11"]["track"] == 31
    assert after["11"]["position"] == before["11"]["position"]
    assert after["11"]["gainDb"] == pytest.approx(-9, abs=0.01)
    assert after["42"]["playbackId"] == before["42"]["playbackId"]
    assert after["42"]["position"] > before["42"]["position"]
    command(11, "resume", revision=2)
    wait_for(lambda ps: ps["11"]["position"] > before["11"]["position"])
    command(11, "seek", revision=2, track=31, position=48000)
    wait_for(lambda ps: ps["11"]["position"] >= 1)
    command(11, "restart", revision=2, track=31)
    wait_for(lambda ps: ps["11"]["position"] < 0.5)


def test_output_limiter_and_bypass(player, tmp_path):
    process, _, _ = player
    doc = installation(tmp_path)
    doc.outputs[1].ceiling = doc.outputs[3].ceiling = -24
    doc.outputs[3].bypass = True
    apply(doc)
    command(200, track=31)
    active = wait_for(lambda ps: ps["200"]["position"] > 0.18)
    limited, bypass = [active["outputs"][i] for i in (1, 3)]
    assert limited["pre"]["peak"] == pytest.approx(0.125)
    assert limited["post"]["peak"] <= 10 ** (-24 / 20) + 1e-6
    assert limited["preLimiterPeak"] == pytest.approx(0.125)
    attenuation = -20 * math.log10(1 - limited["reduction"])
    assert attenuation == pytest.approx(24 + 20 * math.log10(0.125), abs=0.15)
    assert bypass["reduction"] == 0
    call("command", revision=1, action="gainDb", output=4, value=-6)
    time.sleep(0.12)
    reduced = call("status")
    call("command", revision=1, action="mute", output=4, value=True)
    time.sleep(0.12)
    muted = call("status")
    call("command", revision=1, action="mute", output=4, value=False)
    time.sleep(0.12)
    restored = call("status")
    process.terminate()
    process.wait(timeout=5)
    raw = (tmp_path / "test.raw").read_bytes()
    for s, expected in [
        (active, 0.125),
        (reduced, 0.125 * 10**-0.3),
        (muted, 0),
        (restored, 0.125 * 10**-0.3),
    ]:
        assert s["outputs"][3]["preLimiterPeak"] == pytest.approx(expected, abs=1e-6)
        for frame in range(s["frame"] - 960, s["frame"] - 480):
            offset = frame * 24
            chunk = raw[offset : offset + 24]
            assert len(chunk) == 24
            ch2, ch4 = (
                int.from_bytes(chunk[i : i + 3], "little", signed=True) / 8388608
                for i in (3, 9)
            )
            assert 0.05 < ch2 <= 10 ** (-24 / 20) + 1e-6
            assert ch4 == pytest.approx(expected, abs=1e-6)


def test_reject_invalid(player, tmp_path):
    doc = installation(tmp_path)
    apply(doc)
    for args, code in [
        (dict(player=0), "PLAYER"),
        (dict(player=3), "PLAYER"),
        (dict(player=11.0), "PLAYER"),
        (dict(player=11, track=1), "TRACK"),
        (dict(player=11, track=True), "TRACK"),
        (dict(player=11, block="11"), "TARGET"),
        (dict(player=11, action="seek", track=8, position=12000), "POSITION"),
        (dict(player=11, revision=0), "STALE"),
    ]:
        with pytest.raises(Error, match=code):
            command(**args)
    order = dict(action="play", player=11)
    with pytest.raises(Error, match="BATCH"):
        call("command", revision=1, batch=[order, order])
    with pytest.raises(Error, match="PLAYER"):
        call("command", revision=1, batch=[order, dict(action="play", player=3)])
    assert all(p["status"] == "stopped" for p in call("status")["players"].values())


def test_recovery(player, tmp_path):
    process, start, _ = player
    doc = installation(tmp_path)
    doc.players[0].tracks.reverse()
    apply(doc)
    command(11, "seek", track=31, position=57600)
    command(41, track=31)
    command(200, track=31)
    for _ in range(80):
        path = tmp_path / "playback"
        if path.exists():
            point = json.loads(path.read_bytes())["config"]["positions"].get("11")
            if point:
                break
        time.sleep(0.025)
    else:
        pytest.fail("Missing music checkpoint")
    process.kill()
    process.wait(timeout=5)
    restored = start()
    ps = wait_for(lambda ps: ps["11"]["status"] == "playing")["players"]
    assert point["track"] == ps["11"]["track"] == 31
    assert ps["11"]["position"] >= point["frame"] / 48000 >= 1.2
    assert ps["200"]["status"] == ps["41"]["status"] == "stopped"
    call("stopAll")
    restored.kill()
    restored.wait(timeout=5)
    start()
    time.sleep(0.2)
    assert all(p["status"] == "stopped" for p in call("status")["players"].values())


def test_remove_future_track(player, tmp_path):
    doc = installation(tmp_path)
    apply(doc)
    command(11, track=31)
    command(11, "gainDb", value=-9)
    before = wait_for(lambda ps: ps["11"]["position"] > 0.05)["players"]["11"]
    doc.players[0].tracks.pop()
    apply(doc, 2)
    after = call("status")["players"]["11"]
    assert after["playbackId"] == before["playbackId"]
    assert after["position"] >= before["position"]
    assert after["gainDb"] == pytest.approx(-9, abs=0.01)


def test_remove_current_track(player, tmp_path):
    doc = installation(tmp_path)
    apply(doc)
    command(11, track=31)
    before = wait_for(lambda ps: ps["11"]["position"] > 0.05)["players"]["11"]
    doc.players[0].tracks.clear()
    apply(doc, 2)
    after = call("status")["players"]["11"]
    assert after["playbackId"] == before["playbackId"]
    assert after["track"] == 31 and after["pendingReplacement"]
    command(11, "stop", revision=2)
    wait_for(lambda ps: ps["11"]["status"] == "empty")


def test_stop_busy_ipc(player, tmp_path):
    import socket
    import os

    apply(installation(tmp_path))
    command(11)
    wait_for(lambda ps: ps["11"]["position"] > 0.1)
    if os.name == "nt":
        busy = socket.create_connection(("127.0.0.1", int(os.environ["PLAYER_PORT"])))
    else:
        busy = socket.socket(socket.AF_UNIX)
        busy.connect(str(tmp_path / "runtime.sock"))
    with busy:
        from concurrent.futures import ThreadPoolExecutor

        pool = ThreadPoolExecutor(1)
        busy.sendall(b"{")
        queued = pool.submit(command, 11)
        time.sleep(0.05)
        start = time.monotonic()
        reply = call("stopAll")
        elapsed = time.monotonic() - start
        assert elapsed <= 0.1
        assert reply["status"] == "accepted"
        late = dict(
            version=1,
            op="command",
            revision=1,
            player=11,
            action="play",
            key=os.getenv("PLAYER_KEY", ""),
        )
        busy.sendall(json.dumps(late)[1:].encode() + b"\n")
        partial = json.loads(busy.makefile("rb").readline())
        with pool, pytest.raises(Error, match="STALE"):
            queued.result(timeout=3)
        assert partial.get("error") == "STALE"
    wait_for(lambda ps: ps["11"]["status"] == "stopped")


def test_stream_playlist(player, tmp_path):
    doc = installation(tmp_path)
    one = doc.players[0].tracks[0]
    doc.players[0].tracks = [
        one.model_copy(update={"id": i, "stream": True}) for i in range(1, 101)
    ]
    doc.players[0].tracks[0].file = tone(tmp_path, 1, -2048, 12000)["file"]
    call(
        "apply",
        config=doc.program(
            1, lambda file, *_: {"frames": 144000 if file == one.file else 12000}
        ),
    )
    command(11, track=100)
    wait_for(lambda ps: ps["11"]["track"] == 100 and ps["11"]["position"] > 0.65)
    command(11, "seek", track=2, position=72000)
    wait_for(lambda ps: ps["11"]["track"] == 2 and ps["11"]["position"] > 1.55)


def test_idle_streams_do_not_reserve_voices(player, tmp_path):
    data = installation(tmp_path).model_dump()
    music = data["players"][0]
    track = dict(music["tracks"][0], stream=True)
    data.update(
        players=[dict(music, id=i, tracks=[track]) for i in range(1, 65)],
        groups=[],
        routes=[dict(player=i, output=1) for i in range(1, 65)],
    )
    config = Installation.model_validate(data).program(1, lambda *_: {"frames": 144000})
    call("apply", config=config)
    assert call("status")["streamWorkers"] == 0
    command(64)
    command(1, "seek", track=31, position=72000)
    s = wait_for(lambda ps: ps["64"]["position"] > 0.6 and ps["1"]["position"] > 1.65)
    assert s["players"]["1"]["position"] - s["players"]["64"]["position"] > 1
    assert 1 <= s["streamWorkers"] <= 4
    call("stopAll")
    time.sleep(1)
    assert call("status")["streamWorkers"] == 0


def test_missing_seek_keeps_program(player, tmp_path):
    doc = installation(tmp_path)
    target = tone(tmp_path, 8, -2048)
    doc.players[0].tracks[1].file = target["file"]
    doc.players[0].tracks[1].stream = True
    call("apply", config=doc.program(1, lambda *_: {"frames": 144000}))
    command(11, track=31)
    initial = wait_for(lambda ps: ps["11"]["position"] > 0.05)["players"]["11"]
    (tmp_path / "media" / target["file"]).unlink()
    reply = command(11, "seek", track=8, position=72000)
    time.sleep(0.4)
    state = call("status", since=0)
    current = state["players"]["11"]
    assert current["track"] == 31 and current["playbackId"] == initial["playbackId"]
    assert current["position"] > initial["position"] + 0.25
    assert any(
        e["type"] == "failed" and e["commandId"] == reply["commandId"]
        for e in state["events"]
    )
    assert tone(tmp_path, 8, -2048)["file"] == target["file"]
    command(11, "seek", track=8, position=72000)
    time.sleep(0.5)
    recovered = call("status")["players"]["11"]
    assert recovered["track"] == 8 and recovered["position"] > 1.5


def test_failed_checkpoint(player, tmp_path):
    apply(installation(tmp_path))
    command(11)
    wait_for(lambda ps: ps["11"]["position"] > 1.2)
    (tmp_path / "playback.tmp").mkdir()
    command(41, relative=24000)
    start = time.monotonic()
    stop = call("stopAll")
    ms = (time.monotonic() - start) * 1000
    assert stop["status"] == "accepted" and ms <= 100 and not stop["checkpointed"]
    time.sleep(0.7)
    status = call("status", since=0)
    assert status["checkpointError"]
    assert status["stopEpoch"] == stop["stopEpoch"]
    assert all(p["status"] == "stopped" for p in status["players"].values())
    print("ack under failed write", round(ms, 1))


def test_edit_pcm_and_cancel_target(player, tmp_path):
    process, _, _ = player
    doc = installation(tmp_path)
    music = doc.players[0]
    music.outMs = 1500
    music.tracks.append(music.tracks[0].model_copy(update={"id": 71}))
    apply(doc)
    command(11, track=31)
    first = wait_for(lambda ps: ps["11"]["position"] > 0.15)
    music.tracks.pop()
    music.tracks.reverse()
    doc.players[1].tracks.clear()
    apply(doc, 2)
    music.tracks[1].file = tone(tmp_path, 31, -2048)["file"]
    apply(doc, 3)
    time.sleep(0.12)
    last = call("status")
    live = last["players"]["11"]
    assert live["pendingReplacement"] and live["track"] == 31
    assert live["playbackId"] == first["players"]["11"]["playbackId"]
    change = command(11, "restart", revision=3, track=8)
    time.sleep(0.06)
    music.tracks.pop(0)
    apply(doc, 4)
    state = call("status", since=0)
    assert any(
        e["type"] == "cancelled"
        and e["commandId"] == change["commandId"]
        and e["player"] == 11
        and e["track"] == 8
        for e in state["events"]
    )
    command(11, "mute", revision=4, value=True)
    time.sleep(0.08)
    apply(doc, 5)
    assert call("status")["players"]["11"]["mute"]
    process.terminate()
    process.wait(timeout=5)
    raw = (tmp_path / "test.raw").read_bytes()
    assert len(raw) >= last["frame"] * 24
    for n in range(first["frame"], last["frame"]):
        i = n * 24 + 12
        assert int.from_bytes(raw[i : i + 3], "little", signed=True) == 2048 * 256, n
