import pytest
from pathlib import Path
from fastapi import HTTPException
from common.storage import Library, volume
from player.model import Document
from player.service import Service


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
