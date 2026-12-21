import time
import pytest
from player.ipc import call, Error
from player.model import Document
from player.service import Service
from player.packages import export_package, import_package
from common.storage import Library


def test_inactive_conflict_and_switch(player, tmp_path):
    _, _, h = player
    service = Service(tmp_path)
    lib = Library(service)
    doc = Document.model_validate(
        dict(
            shows=dict(
                main=dict(
                    name="A",
                    blocks=dict(
                        m=dict(
                            kind="music",
                            name="M",
                            loop=True,
                            tracks=[dict(id=1, file=h)],
                        )
                    ),
                    assignments={1: dict(music="m")},
                ),
                alt=dict(
                    name="B",
                    blocks=dict(
                        s=dict(kind="messages", name="S", tracks=[dict(id=1, file=h)])
                    ),
                    assignments={1: dict(messages="s")},
                ),
            )
        )
    )
    service.save(0, doc)
    service.apply(1)
    call("command", action="play", revision=1, block="main:m")
    time.sleep(0.15)
    before = call("status")["blocks"]["main:m"]
    with (tmp_path / "media" / h).open("rb") as f:
        lib.upload("file.wav", f, "media")
    lib.change(h, "media", "rename", "playing.wav", "")
    archive = export_package(service, "alt", True)
    doc.messages[1] = "B"
    service.save(1, doc)
    assert import_package(service, lib, archive, 2, False, "copy")["conflicts"] == [
        "messages/1"
    ]
    with pytest.raises(Error):
        import_package(service, lib, archive, 2, True, "copy")
    assert (
        service.doc.messages[1] != "B"
        and "copy" not in service.draft()["document"]["shows"]
    )
    doc.shows["alt"].blocks["s"].tracks[0].file = "f" * 64
    service.save(2, doc)
    service.apply(3)
    with pytest.raises(Error):
        service.activate("alt", 1, 3, False)
    assert service.doc.active == {1: "main"}
    after = call("status")["blocks"]
    assert list(after) == ["main:m"]
    assert after["main:m"]["playbackId"] == before["playbackId"]
    assert after["main:m"]["position"] > before["position"]
    doc.shows["alt"].blocks["s"].tracks[0].file = h
    service.save(4, doc)
    service.apply(5)
    service.activate("alt", 1, 5, False)
    assert list(call("status")["blocks"]) == ["alt:s"]
    lib.workers.shutdown()


def test_normalization_and_seek(player, tmp_path):
    _, _, h = player
    path = tmp_path / "media" / h
    original = path.read_bytes()
    peaks = []
    for revision, enabled in enumerate([False, True, False], 1):
        track = dict(id=1, file=h, lufs=-29.0, truePeak=0.13)
        block = dict(kind="music", normalize=enabled, inMs=0, outMs=5, tracks=[track])
        call(
            "apply",
            config=dict(
                schemaVersion=1,
                revision=revision,
                blocks=dict(m=block),
                links=[dict(block="m", output=1)],
            ),
        )
        call("command", revision=revision, block="m", action="restart")
        call("command", revision=revision, block="m", action="seek", position=48000)
        time.sleep(0.25)
        s = call("status")["blocks"]["m"]
        assert 1.1 < s["position"] < 1.9
        peaks.append(s["meter"]["peak"])
        call("stopAll")
        time.sleep(0.2)
    assert peaks[0] > 0 and peaks[1] / peaks[0] == pytest.approx(10**0.3, rel=0.03)
    assert peaks[2] == pytest.approx(peaks[0], rel=0.03)
    assert path.read_bytes() == original


def test_scene_id_survives_deletion_and_restart(player, tmp_path):
    s = Service(tmp_path)
    d = Document()
    d.scenes[42] = "Balcony"
    assert s.save(0, d)["nextSceneId"] == 43
    del d.scenes[42]
    s.save(1, d)
    d.scenes[43] = "Conflict"
    with pytest.raises(Error, match="CONFLICT"):
        s.save(1, d)
    s.db.close()
    s = Service(tmp_path)
    assert s.draft()["nextSceneId"] == 43
    d.scenes[65535] = "Last"
    assert s.save(2, d)["nextSceneId"] is None
    s.db.close()


def test_empty_message_block_and_ids(player, tmp_path):
    from pydantic import ValidationError

    s = Service(tmp_path)
    doc = Document.model_validate(
        dict(
            messages={11: "Bell"},
            shows=dict(
                main=dict(
                    name="Main",
                    blocks=dict(cue=dict(kind="messages", name="Bell", tracks=[])),
                    assignments={1: dict(messages="cue")},
                )
            ),
            routes={"main": [dict(block="cue", output=1)]},
        )
    )
    s.save(0, doc)
    s.apply(1)
    assert not call("status")["blocks"] and not s.preflight()["checks"]["routes"]
    with pytest.raises(Error, match="MESSAGE_NOT_ASSIGNED"):
        s.command(1, "messages", "play", 11)
    doc.messages.clear()
    s.save(1, doc)
    s.db.close()
    s = Service(tmp_path)
    assert s.draft()["nextMessageId"] == 12
    doc.shows["main"].blocks["cue"].kind = "music"
    with pytest.raises(ValidationError):
        Document.model_validate(doc.model_dump())
    s.db.close()
