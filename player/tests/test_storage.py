import pytest
import json
import errno
import hashlib
import io
import sqlite3
from types import SimpleNamespace
from pathlib import Path
from fastapi import HTTPException
from common.diagnostics import Monitor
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


@pytest.fixture
def library(tmp_path, monkeypatch):
    s = Service(tmp_path)
    s.monitor = Monitor(tmp_path)
    lib = Library(s)
    lib.workers.shutdown()
    monkeypatch.setattr(
        "common.storage.subprocess.run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0, stdout=b'{"streams":[{"channels":1}]}'
        ),
    )
    try:
        yield lib
    finally:
        s.monitor.db.close()
        s.db.close()


@pytest.mark.parametrize("failure", ["fsync", "sqlite_full", "rename"])
def test_failed_upload_leaves_no_orphans(library, tmp_path, monkeypatch, failure):
    db = library.s.db
    with monkeypatch.context() as patch:

        def no_space(*args):
            raise OSError(errno.ENOSPC, "no space")

        if failure == "fsync":
            patch.setattr("common.storage.os.fsync", no_space)
        elif failure == "rename":
            patch.setattr(Path, "replace", no_space)
        else:
            db.executescript("""
                CREATE TABLE padding(data BLOB);
                CREATE TRIGGER allocate BEFORE INSERT ON files BEGIN
                INSERT INTO padding VALUES (zeroblob(131072));
                END;
            """)
            pages = db.execute("pragma page_count").fetchone()[0]
            db.execute(f"pragma max_page_count={pages}")
        with pytest.raises(HTTPException) as exc:
            library.upload("song.wav", io.BytesIO(b"music"), "media")
        assert exc.value.status_code == 507
    assert not db.in_transaction
    assert not list((tmp_path / "media").iterdir())
    assert not db.execute("select * from files").fetchall()
    assert not library.jobs
    issue = library.s.monitor.summary()["issues"][0]
    assert issue["code"] == "STORAGE_WRITE_MEDIA" and issue["active"]
    db.execute("pragma max_page_count=12000")
    result = library.upload("song.wav", io.BytesIO(b"music"), "media")
    assert (tmp_path / "media" / result["file"]).read_bytes() == b"music"
    assert db.execute("select hash from files").fetchall() == [(result["file"],)]
    assert library.jobs[result["job"]]["status"] == "failed"
    assert library.s.monitor.summary()["issues"][0]["resolved"]


@pytest.mark.parametrize("existing", [True, False])
def test_commit_failure_rolls_back_only_new_file(library, tmp_path, existing):
    db = library.s.db
    folder = tmp_path / "media"
    folder.mkdir(exist_ok=True)
    data = b"existing"
    dest = folder / hashlib.sha256(data).hexdigest()
    if existing:
        dest.write_bytes(data)
        identity = dest.stat()
    seen = []

    def deny_commit(action, op, *args):
        if action == sqlite3.SQLITE_TRANSACTION and op == "COMMIT":
            seen.append(dest.read_bytes())
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    db.set_authorizer(deny_commit)
    with pytest.raises(HTTPException) as exc:
        library.upload("music.wav", io.BytesIO(data), "media")
    db.set_authorizer(None)
    assert seen == [data]
    assert exc.value.status_code == 503
    assert not db.in_transaction
    assert not db.execute("select * from files").fetchall()
    if existing:
        assert list(folder.iterdir()) == [dest] and dest.read_bytes() == data
        assert dest.stat().st_ino == identity.st_ino
    else:
        assert not list(folder.iterdir())


def test_upload_does_not_overwrite_different_bytes(library, tmp_path):
    folder = tmp_path / "media"
    folder.mkdir(exist_ok=True)
    dest = folder / hashlib.sha256(b"expected").hexdigest()
    dest.write_bytes(b"old")
    with pytest.raises(HTTPException) as exc:
        library.upload("song.wav", io.BytesIO(b"expected"), "media")
    assert exc.value.status_code == 422
    assert list(folder.iterdir()) == [dest] and dest.read_bytes() == b"old"
    assert not library.s.db.execute("select * from files").fetchall()


def test_late_usb_preserves_track_still_playing(library, tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYER_USB_LATE", "1")
    monkeypatch.setenv("PLAYER_USB_UUID", "AABB")
    folder = tmp_path / "usb" / "volume"
    folder.mkdir(parents=True)
    (folder.parent / "device.json").write_text(
        json.dumps(dict(uuid="AABB", dev=folder.stat().st_dev))
    )
    monkeypatch.setattr(Path, "is_mount", lambda self: self == folder)
    key = library.upload("song.wav", io.BytesIO(b"music"), "usb")["file"]
    monkeypatch.setattr(
        library.s,
        "state",
        lambda: {"players": {"1": {"previousMedia": "usb/volume/" + key}}},
    )
    with pytest.raises(HTTPException) as exc:
        library.change(key, "usb", "delete", "", "")
    assert exc.value.status_code == 409
    assert (folder / key).read_bytes() == b"music"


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
