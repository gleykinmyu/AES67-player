from player.ipc import call, Error
import time, pytest, subprocess, hashlib


def test_playlist_boundaries(player, tmp_path):
    _, _, key = player
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-f",
            "wav",
            "-",
        ]
    )
    short = hashlib.sha256(data).hexdigest()
    (tmp_path / "media" / short).write_bytes(data)
    block = dict(
        kind="music",
        inMs=0,
        outMs=0,
        tracks=[dict(file=f, id=i + 1) for i, f in enumerate([key, short, key])],
    )
    cfg = dict(revision=1, schemaVersion=1, blocks={"m": block}, links=[])
    call("apply", config=cfg)

    def seek(at, rev=1):
        call("command", revision=rev, block="m", action="seek", position=at)
        time.sleep(0.05)
        return call("status")["blocks"]["m"]

    for start, track in [(0, 1), (3, 2), (4, 3)]:
        s = seek(start * 48000)
        assert s["track"] == track and s["playlistDuration"] == 7
        assert start <= s["playlistPosition"] < start + 0.5 and s["position"] < 0.5
    with pytest.raises(Error, match="POSITION"):
        seek(7 * 48000)
    assert seek(7 * 48000 - 1)["status"] == "stopped"
    block["loop"] = True
    call("apply", config=cfg | dict(revision=2))
    assert seek(7 * 48000 - 1, 2)["track"] == 1
    call("command", revision=2, block="m", action="reshuffle")
    time.sleep(0.12)
    assert 0 <= call("status")["blocks"]["m"]["playlistPosition"] < 7
