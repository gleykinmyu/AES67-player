from player.ipc import call, Error
import time, pytest


def test_restore(player, tmp_path):
    p, start, name = player
    blocks = {
        k: dict(
            kind="messages" if k == "speech" else "music",
            startup=k if k != "speech" else "stop",
            loop=True,
            tracks=[dict(id=1, file=name)],
        )
        for k in ("always", "stop", "restore", "random", "speech")
    }
    config = dict(revision=1, schemaVersion=1, blocks=blocks, links=[])
    call("apply", config=config)
    for b in ("stop", "restore", "random", "speech"):
        call("command", action="play", block=b, message=1, revision=1)
    call("command", action="mute", block="random", value=True, revision=1)
    call("command", action="gainDb", block="restore", value=-12, revision=1)
    call("generator", channel=8, seconds=10, hz=400, kind=0, gainDb=-40)
    time.sleep(1.2)
    prior = call("status")
    assert prior["generator"] == 8
    assert (tmp_path / "playback").exists()
    p.kill()
    p.wait()
    p = start()
    # The v1 restore policy starts at frame zero. Wait for actual progress.
    deadline = time.monotonic() + 3
    while True:
        status = call("status")["blocks"]
        if status["restore"]["position"] > 1 or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    for name in ("restore", "random", "always"):
        assert status[name]["status"] == "playing"
    assert not call("status")["generator"]
    assert status["restore"]["gainDb"] == pytest.approx(-12, abs=0.01)
    assert status["restore"]["position"] > 1
    assert status["random"]["mute"]
    for name in ("speech", "stop"):
        assert status[name]["status"] == "stopped"
    call("stopAll")
    time.sleep(0.8)
    assert all(b["status"] == "stopped" for b in call("status")["blocks"].values())
