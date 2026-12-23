from contextlib import closing
import json
import sqlite3

import pytest

from player import store_v2 as store
from player.model import Document
from player.model_v2 import Group, Message
from player.service import Service
from player.tests.check_v2_copy import verify
from player.tests.test_migration import example


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr("player.service.call", lambda op: {"revision": 0})
    service = Service(tmp_path)
    active = example()
    staged = example()
    staged.shows["a"].blocks["aaa"] = (
        staged.shows["a"].blocks["bg"].model_copy(deep=True)
    )
    staged.shows["a"].assignments[2].music = "aaa"
    staged.shows["a"].blocks["bg"].name = "Другое имя"
    with closing(service.db) as db:
        db.execute("UPDATE revisions SET body=?", (active.model_dump_json(),))
        db.execute("INSERT INTO revisions VALUES(1,'{}',0)")
        db.execute("UPDATE draft SET rev=9,body=?", (staged.model_dump_json(),))
        db.execute("UPDATE scene_sequence SET highest=100")
        db.execute("UPDATE message_sequence SET highest=200")
    return tmp_path / "library.db"


def test_copy_and_restore(source, tmp_path):
    before = source.read_bytes()
    summary = verify(source, 0, 9)
    assert summary["active"]["players"] == 4
    assert summary["draft"]["players"] == 5
    assert summary["active"]["unindexed"] == 3
    assert source.read_bytes() == before
    with pytest.raises(FileExistsError):
        store.copy_database(source, source, store.restore)
    target = tmp_path / "rejected.db"
    with pytest.raises(ValueError, match="REVISION_CONFLICT"):
        store.copy_database(source, target, lambda db: store.migrate(db, 1, 9))
    assert not target.exists()


def test_mapping(source):
    with closing(sqlite3.connect(source)) as db:
        ids = store.migrate(db, 0, 9)
        assert ids == {
            "a:bell": 1,
            "a:bg": 2,
            "a:empty": 3,
            "b:bell": 4,
            "a:aaa": 5,
            "a:old": 6,
        }
        _, active = store.read(db, "active")
        _, draft = store.read(db, "draft")
        assert active.select(groups=[1, 2], intersection=True) == [2]
        assert draft.select(groups=[2]) == [3, 5]
        assert draft.players[0].id == 5
        assert active.groups[-1].players == []
        assert active.routes[0].depthDb == -18
        assert active.routes[2].sources == [3, 1]
        assert active.routes[2].trigger == "MANUAL"
        assert active.players[0].tracks[0].file == "a" * 64
        audit = json.loads(
            db.execute(
                "SELECT migration_report FROM v2_documents WHERE slot='active'"
            ).fetchone()[0]
        )
        assert audit["inactiveBlocks"] == ["a:old"]
        assert audit["inactiveAssignments"][0]["show"] == "a"
        assert any(r["reason"] == "inactive-trigger" for r in audit["review"])


def test_allocations_and_stale_writers(source):
    with closing(sqlite3.connect(source)) as db:
        ids = store.migrate(db, 0, 9)
        active = store.read(db, "active")
        _, doc = store.read(db, "draft")
        doc.players.reverse()
        doc.players[0].name = "Переназначенный"
        doc.players.append(doc.players[0].model_copy(update={"id": 7}))
        doc.messages.append(Message(id=201, name="Объявление"))
        doc.groups.append(Group(id=101, name="Вместе", players=[1, 2, 4, 7]))
        doc.groups[0].players.append(7)
        for rev, draft in [(0, 8), (1, 9)]:
            with pytest.raises(ValueError, match="REVISION_CONFLICT"):
                store.save_draft(db, rev, draft, doc)
        assert store.save_draft(db, 0, 9, doc) == 10
    with closing(sqlite3.connect(source)) as db:
        assert store.migrate(db, 0, 9) == ids
        assert store.read(db, "active") == active
        assert store.read(db, "draft") == (10, doc)
        with pytest.raises(ValueError, match="REVISION_CONFLICT"):
            store.save_draft(db, 0, 9, doc)
        removed = doc.model_copy(deep=True)
        removed.groups.pop()
        removed.groups[0].players.remove(7)
        removed.players.pop()
        removed.messages.pop()
        store.save_draft(db, 0, 10, removed)
        for field in ("players", "groups", "messages"):
            attempt = removed.model_copy(deep=True)
            item = getattr(doc, field)[-1]
            if field == "groups":
                item = item.model_copy(update={"players": []})
            getattr(attempt, field).append(item)
            with pytest.raises(ValueError, match="RESERVED_ID"):
                store.save_draft(db, 0, 11, attempt)
        assert store.high_water(db) == dict(players=7, groups=101, messages=201)
        assert store.read(db, "draft") == (11, removed)


def test_atomic_failure(source, monkeypatch):
    with closing(sqlite3.connect(source)) as db:
        before = list(db.iterdump())

        def fail(*args):
            raise RuntimeError("INTERRUPTED")

        monkeypatch.setattr(store, "convert", fail)
        with pytest.raises(RuntimeError, match="INTERRUPTED"):
            store.migrate(db, 0, 9)
        assert store.version(db) == 1
        assert list(db.iterdump()) == before


def test_empty_and_conflicts(source):
    with closing(sqlite3.connect(source)) as db:
        doc = Document(scenes={}, messages={}, active={}, shows={})
        db.execute("UPDATE revisions SET body=?", (doc.model_dump_json(),))
        doc.nodeId = "B"
        db.execute("UPDATE draft SET body=?", (doc.model_dump_json(),))
        db.commit()
        with pytest.raises(ValueError, match="IDENTITY_CONFLICT"):
            store.migrate(db, 0, 9)
        doc.nodeId = "A"
        db.execute("UPDATE draft SET body=?", (doc.model_dump_json(),))
        db.commit()
        assert store.migrate(db, 0, 9) == {}
        assert not store.read(db, "active")[1].groups
        assert store.high_water(db)["players"] == 0


def test_empty_installation_survives_restart(tmp_path):
    from player.control_v2 import Control

    first = Control(tmp_path)
    with closing(first.db):
        assert not first.doc.players and not first.doc.groups and not first.doc.messages
        assert len(first.doc.outputs) == 8
        assert first.draft()["nextId"] == dict(players=1, groups=1, messages=1)
        identity = first.node, first.doc.installationId
        doc = first.doc.model_copy(deep=True)
        doc.outputs[0].name = "Проверка"
        store.save_draft(first.db, 1, 0, doc)
    second = Control(tmp_path)
    with closing(second.db):
        assert (second.node, second.doc.installationId) == identity
        assert second.draft()["document"]["outputs"][0]["name"] == "Проверка"
        assert second.doc.outputs[0].name == "CH1"


def test_no_silent_replacement(source, tmp_path):
    from player.control_v2 import Control
    from player.ipc import Error

    before = source.read_bytes()
    with pytest.raises(Error, match="MIGRATION_REQUIRED"):
        Control(tmp_path)
    assert source.read_bytes() == before
    source.rename(tmp_path / "old.db")
    (tmp_path / "active").write_bytes(b"old")
    with pytest.raises(ValueError, match="DATABASE_MISSING"):
        Control(tmp_path)
    assert not source.exists()
