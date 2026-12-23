import os
import shutil
import time

import pytest

from player import snapshot, upgrade_data
from player.ipc import call
from player.model import Document
from player.service import Service


def test_legacy_copy_and_levels(player, tmp_path, monkeypatch):
    engine, start, digest = player
    service = Service(tmp_path)
    doc = Document.model_validate(
        dict(
            shows=dict(
                main=dict(
                    name="Шоу",
                    blocks=dict(
                        bg=dict(
                            name="Музыка",
                            kind="music",
                            tracks=[dict(id=1, file=digest)],
                        )
                    ),
                    assignments={1: dict(music="bg")},
                )
            ),
            routes=dict(main=[dict(block="bg", output=1)]),
        )
    )
    service.db.execute(
        "insert into files values(?,?,?,?)",
        (digest, "media", "test.wav", (tmp_path / "media" / digest).stat().st_size),
    )
    service.save(0, doc)
    service.apply(1)
    service.command(1, "music", "gainDb", -7)
    time.sleep(1.1)
    assert call("stopAll")["checkpointed"]
    engine.terminate()
    engine.wait()
    service.db.close()
    source = tmp_path.parent / "v1-src"
    source.mkdir()
    shutil.copytree(
        tmp_path,
        source / "data",
        ignore=shutil.ignore_patterns("*.raw", "*.sock", "runtime.lock"),
    )
    work = tmp_path.parent / "v2-work"
    before = snapshot.digest(source / "data/library.db")
    upgrade_data.run(source, work, 1, 1)
    assert snapshot.digest(source / "data/library.db") == before
    assert snapshot.verify(work / "backup")["schema"] == 1
    data = work / "candidate/data"
    for name in ("active", "playback", "library.db"):
        (tmp_path / name).rename(tmp_path / ("v1-" + name))
    (work / "candidate/legacy").rename(tmp_path.parent / "legacy")
    shutil.copyfile(data / "library.db", tmp_path / "library.db")
    process = start()
    upgrade_data.seed_runtime(tmp_path)
    process.terminate()
    process.wait()
    start()
    status = call("status")
    assert status["revision"] == 1 and status["players"]["1"][
        "gainDb"
    ] == pytest.approx(-7, abs=0.01)
    assert status["players"]["1"]["status"] == "stopped"
    assert snapshot.digest(source / "data/library.db") == before


@pytest.mark.skipif(not hasattr(os, "O_DIRECTORY"), reason="Linux")
def test_exchange(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "old").touch()
    (right / "new").touch()
    upgrade_data.exchange(left, right)
    assert (right / "old").exists() and (left / "new").exists()
    upgrade_data.exchange(left, right)
    assert (left / "old").exists() and (right / "new").exists()


def test_seed_rejects_inaccessible_journal(tmp_path):
    (tmp_path / "events.db").mkdir()
    with pytest.raises(ValueError, match="DIAGNOSTICS_WRITE"):
        upgrade_data.seed_runtime(tmp_path)
