"""Verify an offline snapshot without disclosing document contents."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from player.model import Document
from player.tests.test_migration import example
from player.store_v2 import (
    copy_database,
    high_water,
    identities,
    migrate,
    read,
    restore,
    save_draft,
    source_documents,
    version,
)


def require(ok):
    if not ok:
        raise RuntimeError("CHECK_FAILED")


def compare_v1(original, restored):
    with closing(sqlite3.connect(restored.resolve().as_uri(), uri=True)) as db:
        db.execute(
            "ATTACH DATABASE ? AS original", (original.resolve().as_uri() + "?mode=ro",)
        )
        require(version(db) == 1)
        tables = db.execute(
            "SELECT name FROM original.sqlite_master WHERE type='table'"
        )
        names = ["sqlite_master"] + [row[0] for row in tables]
        for table in names:
            quoted = table.replace('"', '""')
            fields = "type,name,tbl_name,sql" if table == "sqlite_master" else "rowid,*"
            for first, second in (("main", "original"), ("original", "main")):
                diff = db.execute(
                    f'SELECT {fields} FROM {first}."{quoted}" EXCEPT '
                    f'SELECT {fields} FROM {second}."{quoted}" LIMIT 1'
                ).fetchone()
                require(diff is None)


def verify_variants(source, revision, draft, root):
    # Exercise edge cases on private in-memory clones of the same SQLite schema.
    for doc in (Document(scenes={}, messages={}, active={}, shows={}), example()):
        with closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src, closing(sqlite3.connect(":memory:")) as db:
            src.backup(db)
            db.execute(
                "UPDATE revisions SET body=? WHERE id=?",
                (doc.model_dump_json(), revision),
            )
            db.execute("UPDATE draft SET body=?", (doc.model_dump_json(),))
            db.execute(
                "INSERT OR REPLACE INTO files VALUES(?,?,?,?)",
                ("a" * 64, "media", "demo", 1),
            )
            db.commit()
            ids = migrate(db, revision, draft, media_root=root)
            _, converted = read(db, "active")
            if doc.shows:
                require(ids["a:bell"] != ids["b:bell"])
                require(
                    converted.select(groups=[1, 2], intersection=True) == [ids["a:bg"]]
                )
                report = db.execute(
                    "SELECT migration_report FROM v2_documents WHERE slot='active'"
                ).fetchone()
                missing = [
                    r
                    for r in json.loads(report[0])["review"]
                    if r["reason"] == "missing-media"
                ]
                require(len(missing) == 3)
                require(sum(len(p.tracks) for p in converted.players) == 3)
            else:
                require(not ids and not converted.groups and not converted.players)
            restore(db)
            require(source_documents(db, revision, draft) == (doc, doc))


def verify(source, revision, draft):
    with TemporaryDirectory() as tmp:
        converted = Path(tmp) / "converted.db"
        back = Path(tmp) / "restored.db"
        copy_database(source, converted, lambda db: migrate(db, revision, draft))
        result = {}
        with closing(sqlite3.connect(converted)) as db:
            before = list(db.iterdump())
            mapping = identities(db)
            require(migrate(db, revision, draft) == mapping)
            require(before == list(db.iterdump()))
            docs = source_documents(db, revision, draft)
            for slot, old in zip(("active", "draft"), docs):
                _, new = read(db, slot)
                require(
                    {p.id for p in new.players} == {mapping[k] for k in old.users()}
                )
                require({g.id for g in new.groups} == set(old.scenes))
                for group in new.groups:
                    expected = {
                        mapping[k]
                        for k, users in old.users().items()
                        if group.id in users
                    }
                    require(set(group.players) == expected)
                (body,) = db.execute(
                    "SELECT migration_report FROM v2_documents WHERE slot=?", (slot,)
                ).fetchone()
                report = json.loads(body)
                result[slot] = dict(
                    players=len(new.players),
                    groups=len(new.groups),
                    routes=len(new.routes),
                    inactive=len(report["inactiveBlocks"]),
                    unindexed=sum(
                        r["reason"] == "unindexed-media" for r in report["review"]
                    ),
                    inactiveOutputs=[
                        r["output"]
                        for r in report["review"]
                        if r["reason"] == "inactive-route"
                    ],
                )
            marks = high_water(db)
            require(marks["players"] == len(mapping))
            save_draft(db, revision, draft, new)
            try:
                save_draft(db, revision, draft, new)
            except ValueError as exc:
                require(str(exc) == "REVISION_CONFLICT")
            else:
                raise RuntimeError("STALE_WRITE")
            require(migrate(db, revision, draft) == mapping)
            require(read(db, "draft") == (draft + 1, new))
        copy_database(converted, back, restore)
        compare_v1(source, back)
        verify_variants(source, revision, draft, Path(tmp))
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка копии базы v1")
    parser.add_argument("source", type=Path)
    parser.add_argument("--revision", type=int, required=True)
    parser.add_argument("--draft", type=int, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.source, args.revision, args.draft)))
    except Exception as exc:
        raise SystemExit(type(exc).__name__) from None
