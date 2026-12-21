from player.ipc import call, Error
import pytest, time


def test_runtime(player, tmp_path):
    p, start, name = player
    block = dict(kind="music", inMs=0, tracks=[dict(id=1, file=name)], loop=True)
    cfg = dict(
        schemaVersion=1,
        blocks={"a": block},
        links=[dict(block="a", output=1)],
        revision=1,
    )
    assert call("apply", config=cfg)["revision"] == 1
    cmd = dict(requestId="test-1", block="a", action="play", revision=1)
    first = call("command", **cmd)
    time.sleep(0.3)
    assert call("command", **cmd) == first
    assert call("status")["blocks"]["a"]["position"] > 0.1
    with pytest.raises(Error, match="CONFLICT"):
        call("command", **(cmd | {"action": "stop"}))
    with pytest.raises(Error):
        call("apply", config=cfg | dict(revision=2, links=[dict(block="a", output=9)]))
    assert call("status")["revision"] == 1
    before = call("status")["blocks"]["a"]["position"]
    call("apply", config=cfg | dict(revision=2, links=[dict(block="a", output=2)]))
    time.sleep(0.1)
    assert call("status")["blocks"]["a"]["position"] > before
    p.terminate()
    p.wait()
    raw = (tmp_path / "test.raw").read_bytes()
    assert any(raw) and all(not any(raw[i::24]) for i in range(6, 24))
    (tmp_path / "candidate").write_text("bad")
    p = start()
    assert call("status")["revision"] == 2
    assert call("status")["blocks"]["a"]["status"] == "stopped"
    p.terminate()
    p.wait()
    (tmp_path / "active").write_bytes(b"bad")
    start()
    assert call("status")["revision"] == 1 and call("status")["fallback"]
