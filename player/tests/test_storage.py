import pytest
import json
from pathlib import Path
from fastapi import HTTPException
from common.storage import Library, volume
from player.model import Document
from player.service import Service


def test_late_usb_checks_uuid_mount_and_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYER_USB_LATE", "1")
    monkeypatch.setenv("PLAYER_USB_UUID", "AABB")
    parent = tmp_path / "usb"
    target = parent / "volume"
    marker = parent / "device.json"
    target.mkdir(parents=True)
    dev = target.stat().st_dev
    with pytest.raises(HTTPException):
        volume(tmp_path, "usb")
    marker.write_text(json.dumps(dict(uuid="AABB", dev=dev)))
    with pytest.raises(HTTPException):
        volume(tmp_path, "usb")
    monkeypatch.setattr(Path, "is_mount", lambda self: self == target)
    assert volume(tmp_path, "usb") == target
    for data in [dict(uuid="AAAC", dev=dev), dict(uuid="AABB", dev=dev + 1), None]:
        marker.write_text(json.dumps(data))
        with pytest.raises(HTTPException):
            volume(tmp_path, "usb")


def test_no_fallback_to_empty_usb_directory(tmp_path, monkeypatch):
    import io
    from types import SimpleNamespace

    monkeypatch.setenv("PLAYER_USB_LATE", "1")
    monkeypatch.setenv("PLAYER_USB_UUID", "AABB")
    target = tmp_path / "usb" / "volume"
    target.mkdir(parents=True)
    lib = Library(SimpleNamespace(home=tmp_path))
    try:
        with pytest.raises(HTTPException):
            lib.upload("song.wav", io.BytesIO(b"data"), "usb")
        assert not list(target.iterdir())
    finally:
        lib.workers.shutdown()


def test_transfer(player, tmp_path, monkeypatch):
    _, _, h = player
    s = Service(tmp_path)
    lib = Library(s)
    ram = tmp_path / "ram"
    usb = tmp_path / "usb"
    ram.mkdir()
    usb.mkdir()
    monkeypatch.setenv("PLAYER_USB_UUID", "abcd")
    monkeypatch.setenv("PLAYER_USB_DEV", str(usb.stat().st_dev))
    with pytest.raises(HTTPException):
        volume(tmp_path, "usb")
    monkeypatch.setattr(Path, "is_mount", lambda self: self in (usb, ram))
    try:
        original = (tmp_path / "media" / h).read_bytes()
        for source, target in [("media", "ram"), ("ram", "usb")]:
            assert lib.change(h, source, "copy", "test.wav", target)["file"] == h
            assert (tmp_path / target / h).read_bytes() == original
        doc = Document()
        from player.model import Block, Track

        doc.shows["main"].blocks["m"] = Block(
            kind="music", name="Music", tracks=[Track(id=1, file=h, storage="ram")]
        )
        doc.shows["main"].assignments[1].music = "m"
        s.save(0, doc)
        s.apply(1)
        doc.shows["main"].blocks["m"].tracks[0].storage = "usb"
        s.save(1, doc)
        with pytest.raises(HTTPException, match="409"):
            lib.change(h, "ram", "delete", "", "")
        s.apply(2)
        lib.change(h, "ram", "delete", "", "")
        assert not (ram / h).exists() and (usb / h).read_bytes() == original
        monkeypatch.setenv("PLAYER_USB_DEV", "unmounted")
        with pytest.raises(HTTPException):
            volume(tmp_path, "usb")
    finally:
        lib.workers.shutdown()


def test_v2_preload_removed_file(player, tmp_path):
    """Simulate file visibility, without pretending to mount a device."""
    from player.tests.test_runtime_v2 import installation, apply, command, wait_for
    from player.ipc import Error, call

    doc = installation(tmp_path)
    track = doc.players[0].tracks[0]
    track.storage = "usb"
    track.stream = False
    original = tmp_path / "media" / track.file
    content = original.read_bytes()
    original.unlink()
    with pytest.raises(Error, match="UNAVAILABLE"):
        apply(doc)
    assert call("status")["revision"] == 0
    usb = tmp_path / "usb"
    usb.mkdir()
    source = usb / track.file
    source.write_bytes(content)
    apply(doc)
    source.unlink()
    command(11, track=31)
    status = wait_for(lambda ps: ps["11"]["position"] > 0.7)
    assert not original.exists()
    assert not status["drops"]
    player[0].terminate()
    player[0].wait(timeout=5)
    data = (tmp_path / "test.raw").read_bytes()
    i = (status["frame"] - 4800) * 24 + 12
    assert int.from_bytes(data[i : i + 3], "little", signed=True) == 2048 * 256
