"""Offline SQLite v2 migration and draft storage. Never started by Control v1."""

import argparse
import hashlib
import json
import os
import sqlite3
import secrets
from contextlib import closing, contextmanager
from pathlib import Path

from player.migration import report
from player.model import Document
from player.model_v2 import Device, Installation


@contextmanager
def writing(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def source_documents(db, revision, draft):
    current = db.execute(
        "SELECT id,body FROM revisions WHERE confirmed=1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    pending = db.execute("SELECT rev,body FROM draft WHERE id=1").fetchone()
    if not current or not pending or (current[0], pending[0]) != (revision, draft):
        raise ValueError("REVISION_CONFLICT")
    documents = []
    for _, body in (current, pending):
        raw = json.loads(body)
        if not isinstance(raw, dict) or not Document.model_fields.keys() <= raw.keys():
            raise ValueError("INCOMPLETE_DOCUMENT")
        documents.append(Document.model_validate(raw))
    active, staged = documents
    if (active.playerId, active.nodeId) != (staged.playerId, staged.nodeId):
        raise ValueError("IDENTITY_CONFLICT")
    return active, staged


def convert(doc, mapping, catalog, media_root=None):
    ids = {uid: mapping[uid] for uid in doc.users()}
    summary = report(doc, ids)
    review = summary["review"]
    players, routes = [], []
    for entry in summary["players"]:
        show, key = entry["source"].split(":")
        block = doc.shows[show].blocks[key]
        players.append(
            dict(
                id=entry["id"],
                role=block.kind,
                mode=entry["mode"],
                **block.model_dump(exclude={"kind"}),
            )
        )
        for t in block.tracks:
            if (t.file, t.storage) not in catalog:
                review.append(
                    dict(reason="unindexed-media", player=entry["id"], track=t.id)
                )
            elif media_root is not None:
                path = media_root / t.storage / t.file
                if path.is_symlink() or not path.is_file():
                    review.append(
                        dict(reason="missing-media", player=entry["id"], track=t.id)
                    )

    # Preserve settings for assigned empty players. Never enable an unassigned route.
    for show, links in sorted(doc.routes.items()):
        for link in links:
            uid = f"{show}:{link.block}"
            if uid not in ids:
                continue
            sources = []
            if link.trigger == "MANUAL":
                for key in link.sources:
                    source = f"{show}:{key}"
                    if source in ids and ids[source] not in sources:
                        sources.append(ids[source])
            routes.append(
                dict(
                    player=ids[uid],
                    sources=sources,
                    **link.model_dump(exclude={"block", "sources"}),
                )
            )
    installation = Installation(
        schemaVersion=2,
        installationId=doc.playerId,
        players=players,
        groups=[
            dict(id=g["id"], name=g["name"], players=g["players"])
            for g in summary["groups"]
        ],
        messages=[dict(id=i, name=name) for i, name in sorted(doc.messages.items())],
        outputs=[o.model_dump() for o in doc.outputs],
        routes=routes,
    )
    audit = {k: summary[k] for k in ("inactiveBlocks", "inactiveAssignments", "review")}
    return installation, audit


def read(db, slot):
    row = db.execute(
        "SELECT rev,body FROM v2_documents WHERE slot=?", (slot,)
    ).fetchone()
    if not row:
        raise ValueError("MISSING_DOCUMENT")
    return row[0], Installation.model_validate_json(row[1])


def identities(db):
    return dict(db.execute("SELECT legacy,id FROM v2_players WHERE legacy IS NOT NULL"))


def high_water(db):
    return dict(db.execute("SELECT kind,highest FROM v2_sequence"))


def _legacy_ids(active, staged):
    # Keep preview numbers for active players. Draft-only and dormant keys follow.
    live = set(active.users())
    pending = set(staged.users()) - live
    all_keys = {
        f"{show}:{key}"
        for doc in (active, staged)
        for show, data in doc.shows.items()
        for key in data.blocks
    }
    if len(all_keys) > 65535:
        raise ValueError("PLAYER_ID_LIMIT")
    ordered = sorted(live) + sorted(pending) + sorted(all_keys - live - pending)
    return {key: n for n, key in enumerate(ordered, 1)}


def initialize(home):
    """Create a silent installation once, without opening a legacy service."""
    path = home / "library.db"
    if path.exists():
        return
    if any(
        (home / name).exists()
        for name in (
            "active",
            "previous",
            "playback",
            "library.db-wal",
            "library.db-shm",
        )
    ):
        raise ValueError("DATABASE_MISSING")
    empty = Document(
        playerId="player-" + secrets.token_hex(8),
        nodeId="node-" + secrets.token_hex(8),
        scenes={},
        messages={},
        shows={},
        active={},
        routes={},
    )
    # SQLite commits all tables together. Publish without replacing a concurrent writer.
    tmp = home / (".library-" + secrets.token_hex(12))
    try:
        with closing(sqlite3.connect(tmp)) as db, writing(db):
            db.execute(
                "CREATE TABLE files(hash TEXT,storage TEXT,name TEXT,size INTEGER,PRIMARY KEY(hash,storage))"
            )
            db.execute(
                "CREATE TABLE analysis(hash TEXT,mode TEXT,body TEXT,PRIMARY KEY(hash,mode))"
            )
            _create(db, empty, empty, 1, 0, None, fresh=True)
        tmp.chmod(0o600)
        try:
            if os.name == "nt":
                tmp.rename(path)  # Windows rename refuses an existing destination.
            else:
                os.link(tmp, path)
        except FileExistsError:
            pass
    finally:
        tmp.unlink(missing_ok=True)


def _create(db, active, staged, revision, draft, media_root, *, fresh=False):
    mapping = _legacy_ids(active, staged)
    device = Device(schemaVersion=2, nodeId=active.nodeId)
    # Do not use executescript: its implicit commit would split this migration.
    db.execute("""CREATE TABLE v2_origin(
        id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
        draft INTEGER NOT NULL, device TEXT NOT NULL)""")
    db.execute(
        "INSERT INTO v2_origin VALUES(1,?,?,?)",
        (revision, draft, device.model_dump_json()),
    )
    db.execute("""CREATE TABLE v2_players(
        id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 65535), legacy TEXT UNIQUE)""")
    db.executemany("INSERT INTO v2_players(legacy,id) VALUES(?,?)", mapping.items())
    db.execute(
        """CREATE TABLE v2_sequence(
        kind TEXT PRIMARY KEY, highest INTEGER NOT NULL CHECK(highest BETWEEN 0 AND 65535))"""
    )
    marks = {"players": len(mapping)}
    for kind, field, table in (
        ("groups", "scenes", "scene_sequence"),
        ("messages", "messages", "message_sequence"),
    ):
        old = (
            None
            if fresh
            else db.execute(f"SELECT highest FROM {table} WHERE id=1").fetchone()
        )
        marks[kind] = max(
            old[0] if old else 0,
            max(getattr(active, field), default=0),
            max(getattr(staged, field), default=0),
        )
    db.executemany("INSERT INTO v2_sequence VALUES(?,?)", marks.items())
    db.execute("""CREATE TABLE v2_documents(
        slot TEXT PRIMARY KEY CHECK(slot IN ('active','draft')),
        rev INTEGER NOT NULL, body TEXT NOT NULL, migration_report TEXT NOT NULL)""")
    catalog = set(db.execute("SELECT hash,storage FROM files"))
    for slot, number, doc in (("active", revision, active), ("draft", draft, staged)):
        result, audit = convert(doc, mapping, catalog, media_root)
        db.execute(
            "INSERT INTO v2_documents VALUES(?,?,?,?)",
            (slot, number, result.model_dump_json(), json.dumps(audit)),
        )
    db.execute("PRAGMA user_version=2")


def migrate(db, revision, draft, *, media_root=None):
    """Upgrade a private copy. Repeating the original request preserves v2 edits."""
    with writing(db):
        schema = version(db)
        if schema not in (1, 2):
            raise ValueError("SCHEMA")
        active, staged = source_documents(db, revision, draft)
        if schema == 1:
            _create(db, active, staged, revision, draft, media_root)
        origin = db.execute(
            "SELECT revision,draft,device FROM v2_origin WHERE id=1"
        ).fetchone()
        if not origin or origin[:2] != (revision, draft):
            raise ValueError("REVISION_CONFLICT")
        if Device.model_validate_json(origin[2]).nodeId != active.nodeId:
            raise ValueError("IDENTITY_CONFLICT")
        current, doc = read(db, "active")
        pending, proposed = read(db, "draft")
        if current != revision or pending < draft:
            raise ValueError("REVISION_CONFLICT")
        if (
            doc.installationId != active.playerId
            or proposed.installationId != active.playerId
        ):
            raise ValueError("IDENTITY_CONFLICT")
        registered = {i for (i,) in db.execute("SELECT id FROM v2_players")}
        marks = high_water(db)
        if marks["players"] != max(registered, default=0) or identities(
            db
        ) != _legacy_ids(active, staged):
            raise ValueError("PLAYER_MAP")
        for item in (doc, proposed):
            if any(p.id not in registered for p in item.players):
                raise ValueError("PLAYER_MAP")
            for kind in ("groups", "messages"):
                if any(p.id > marks[kind] for p in getattr(item, kind)):
                    raise ValueError("SEQUENCE")
        return identities(db)


def save_draft(db, revision, draft, document):
    """Reserve IDs and replace the draft atomically, with optimistic concurrency."""
    candidate = Installation.model_validate(document.model_dump())
    with writing(db):
        if version(db) != 2:
            raise ValueError("SCHEMA")
        current, active = read(db, "active")
        pending, previous = read(db, "draft")
        if (current, pending) != (revision, draft):
            raise ValueError("REVISION_CONFLICT")
        if candidate.installationId != previous.installationId:
            raise ValueError("IDENTITY_CONFLICT")
        marks = high_water(db)
        for kind in ("players", "groups", "messages"):
            highest = marks[kind]
            # Discarding an edit may restore live IDs, never a retired ID.
            existing = {
                item.id for doc in (previous, active) for item in getattr(doc, kind)
            }
            added = sorted({item.id for item in getattr(candidate, kind)} - existing)
            if not added:
                continue
            # A local edit may remove an unsaved predecessor. Retire the gap
            # with the same high-water mark, preserving every surviving link.
            if added[0] <= highest:
                raise ValueError("RESERVED_ID")
            if kind == "players":
                db.executemany(
                    "INSERT INTO v2_players(id) VALUES(?)", [(n,) for n in added]
                )
            db.execute(
                "UPDATE v2_sequence SET highest=? WHERE kind=?", (added[-1], kind)
            )
        db.execute(
            "UPDATE v2_documents SET rev=rev+1,body=? WHERE slot='draft'",
            (candidate.model_dump_json(),),
        )
        return draft + 1


def init_origins(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS v2_origins(
            player INTEGER PRIMARY KEY, rev INTEGER, name TEXT, digest TEXT
        );
        CREATE TABLE IF NOT EXISTS v2_pending_origins(
            player INTEGER PRIMARY KEY, rev INTEGER, name TEXT
        );
    """)


def stage_origins(db, rev, source_name, selected_ids):
    """Persist recall metadata in the same transaction as v2_pending."""
    db.execute("DELETE FROM v2_pending_origins")
    db.executemany(
        "INSERT INTO v2_pending_origins VALUES(?,?,?)",
        [(i, rev, source_name) for i in selected_ids],
    )


def _slot_digest(player):
    # Names, routes and access flags are outside the show slot.
    data = player.model_dump_json(exclude={"name", "protected"})
    return hashlib.sha256(data.encode()).hexdigest()


def commit_origins(db, rev, doc):
    """Called only after Runtime confirms the pending revision."""
    players = {p.id: p for p in doc.players}
    for i, name in db.execute(
        "SELECT player,name FROM v2_pending_origins WHERE rev=?", (rev,)
    ):
        db.execute(
            "INSERT OR REPLACE INTO v2_origins VALUES(?,?,?,?)",
            (i, rev, name, _slot_digest(players[i])),
        )
    db.execute("DELETE FROM v2_pending_origins")
    removed = {i for (i,) in db.execute("SELECT player FROM v2_origins")} - players.keys()
    db.executemany("DELETE FROM v2_origins WHERE player=?", [(i,) for i in removed])


def origins(db, doc):
    players = {p.id: p for p in doc.players}
    return {
        str(i): dict(name=name, revision=rev, modified=digest != _slot_digest(players[i]))
        for i, rev, name, digest in db.execute("SELECT player,rev,name,digest FROM v2_origins")
        if i in players
    }


def restore(db):
    """Remove only the v2 overlay on a disposable copy, preserving all v1 rows."""
    with writing(db):
        if version(db) != 2:
            raise ValueError("SCHEMA")
        origin = db.execute(
            "SELECT revision,draft FROM v2_origin WHERE id=1"
        ).fetchone()
        if not origin:
            raise ValueError("SCHEMA")
        source_documents(db, *origin)
        db.execute("DROP TABLE IF EXISTS v2_pending")
        db.execute("DROP TABLE IF EXISTS v2_history")
        db.execute("DROP TABLE IF EXISTS v2_pending_origins")
        db.execute("DROP TABLE IF EXISTS v2_origins")
        for table in ("v2_documents", "v2_players", "v2_sequence", "v2_origin"):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=1")


def copy_database(source: Path, destination: Path, operation):
    """Open the input read-only. Reserve a new destination without overwriting files."""
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as src:
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(destination)) as db:
                src.backup(db)
                db.execute("PRAGMA journal_mode=DELETE")
                operation(db)
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("INTEGRITY")
                return version(db)
        except BaseException:
            destination.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description="Миграция SQLite только в новый файл")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("migrate", "restore"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        command.add_argument("destination", type=Path)
        if name == "migrate":
            command.add_argument("--revision", required=True, type=int)
            command.add_argument("--draft", required=True, type=int)
            command.add_argument(
                "--media-root", type=Path, help="Корень каталогов media, usb и ram"
            )
    args = parser.parse_args()
    operation = restore
    if args.action == "migrate":

        def operation(db):
            migrate(db, args.revision, args.draft, media_root=args.media_root)

    try:
        schema = copy_database(args.source, args.destination, operation)
    except FileExistsError:
        parser.error("Файл назначения уже существует")
    except (OSError, sqlite3.Error, ValueError):
        parser.error(
            "Проверьте базу, версии активной редакции и черновика, путь назначения"
        )
    print(f"Проверена новая копия SQLite v{schema}")


if __name__ == "__main__":
    main()
