from player.ipc import call
import time, hashlib, subprocess


def test_replace_and_damage(player, tmp_path):
    p, start, h = player

    def track(key):
        return dict(kind="music", loop=True, inMs=0, tracks=[dict(id=1, file=key)])

    cfg = dict(
        schemaVersion=1,
        revision=1,
        blocks=dict(m=track(h)),
        links=[dict(block="m", output=1)],
    )
    call("apply", config=cfg)
    call("command", revision=1, action="play", block="m")
    time.sleep(0.2)
    original = call("status")["blocks"]["m"]
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=311:duration=1",
            "-f",
            "wav",
            "-",
        ]
    )
    new = hashlib.sha256(data).hexdigest()
    (tmp_path / "media" / new).write_bytes(data)
    cfg.update(revision=2, blocks=dict(m=track(new), other=track(h)))
    call("apply", config=cfg)
    cfg["revision"] = 3
    call("apply", config=cfg)
    a = call("status")["blocks"]["m"]
    assert (
        a["pendingReplacement"]
        and a["position"] > original["position"]
        and a["duration"] == 3
    )
    assert a["playbackId"] == original["playbackId"]
    call("command", revision=3, action="restart", block="m")
    for _ in range(90):
        b = call("status")["blocks"]["m"]
        if not b["pendingReplacement"]:
            break
        time.sleep(0.05)
    assert b["duration"] == 1 and b["status"] == "playing"
    p.terminate()
    p.wait()
    (tmp_path / "media" / new).write_bytes(b"damaged")
    p = start()
    s = call("status")
    assert s["degraded"] and s["revision"] == 3
    assert s["blocks"]["m"]["status"] == "error"
    call("command", revision=3, block="other", action="play")
    (tmp_path / "media" / new).write_bytes(data)
    cfg["revision"] = 4
    call("apply", config=cfg)
    s = call("status")
    assert not s["degraded"] and s["blocks"]["other"]["status"] == "playing"


def test_removable_playlist(player, tmp_path):
    p, start, h = player
    usb = tmp_path / "usb"
    usb.mkdir()
    (usb / h).write_bytes((tmp_path / "media" / h).read_bytes())
    removed = tmp_path / "disconnected"
    tracks = [dict(id=1, file=h, storage="usb"), dict(id=2, file=h)]
    config = dict(
        schemaVersion=1,
        revision=1,
        blocks=dict(m=dict(kind="music", loop=True, inMs=0, tracks=tracks)),
        links=[],
    )
    call("apply", config=config)
    p.kill()
    p.wait()
    usb.rename(removed)
    start()
    assert call("status")["degraded"]
    call("command", action="play", block="m", revision=1)
    time.sleep(0.15)
    s = call("status")["blocks"]["m"]
    assert s["track"] == 2 and s["position"] > 0 and s["playlistDuration"] == 3
    removed.rename(usb)
    config["revision"] = 2
    call("apply", config=config)
    s = call("status")
    assert not s["degraded"] and s["blocks"]["m"]["playlistDuration"] == 6
