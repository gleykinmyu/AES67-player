"""ID reservations and provenance across schema upgrades and interrupted recalls."""

from contextlib import closing
import sqlite3

import pytest

from player import store_v2 as store
from player.model_v2 import Group, Message, Route
from player.tests.test_store_v2 import source


def test_local_id_gap(source):
    with closing(sqlite3.connect(source)) as db:
        store.migrate(db, 0, 9)
        _, doc = store.read(db, "draft")
        marks = store.high_water(db)
        survivor = marks["players"] + 2
        msg = marks["messages"] + 2
        group = marks["groups"] + 2
        doc.messages.append(Message(id=msg, name="Звонок"))
        doc.groups.append(Group(id=group, name="Общие", players=[survivor]))
        voice = next(p for p in doc.players if p.role == "messages" and p.tracks)
        new = voice.model_copy(deep=True, update={"id": survivor})
        new.tracks[0].id = msg
        doc.players.append(new)
        doc.routes.append(Route(player=survivor, output=7))
        music = next(p for p in doc.players if p.role == "music")
        route = Route(player=music.id, output=7)
        doc.routes.append(route)
        route.trigger = "MANUAL"
        route.sources = [survivor]
        assert store.save_draft(db, 0, 9, doc) == 10
        assert store.read(db, "draft") == (10, doc)
        with pytest.raises(ValueError, match="REVISION_CONFLICT"):
            store.save_draft(db, 0, 9, doc)
        for kind in marks:
            collision = doc.model_copy(deep=True)
            values = getattr(collision, kind)
            values.append(values[-1].model_copy(update={"id": marks[kind] + 1}))
            with pytest.raises(ValueError, match="RESERVED_ID"):
                store.save_draft(db, 0, 10, collision)
        assert store.read(db, "draft") == (10, doc)
        assert store.high_water(db) == {key: n + 2 for key, n in marks.items()}


def test_origins_survive_restart(source):
    with closing(sqlite3.connect(source)) as db:
        store.migrate(db, 0, 9)
        store.init_origins(db)
        _, doc = store.read(db, "active")
        assert store.origins(db, doc) == {}
        first, second = doc.players[:2]
        with store.writing(db):
            store.stage_origins(db, 1, "Первое шоу", [first.id])
    with closing(sqlite3.connect(source)) as db:
        store.init_origins(db)
        assert store.origins(db, doc) == {}
        with store.writing(db):
            store.commit_origins(db, 1, doc)
        assert store.origins(db, doc) == {
            str(first.id): dict(name="Первое шоу", revision=1, modified=False)
        }
        with store.writing(db):
            store.stage_origins(db, 2, "Не подтверждено", [first.id])
        first.mute = not first.mute
        with store.writing(db):
            store.stage_origins(db, 2, "Второе шоу", [second.id])
            store.commit_origins(db, 2, doc)
        second.name = "Зал"
        assert store.origins(db, doc) == {
            str(first.id): dict(name="Первое шоу", revision=1, modified=True),
            str(second.id): dict(name="Второе шоу", revision=2, modified=False),
        }
        store.restore(db)
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'v2_%origins'"
        ).fetchall()

