"""Private local backup. Runs on the host with the Python standard library."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zlib
from contextlib import closing
from pathlib import Path


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(root):
    entries = {}
    for item in sorted(root.rglob("*")):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("SPECIAL_FILE")
        if item.is_file() and item != root / "snapshot.json":
            entries[item.relative_to(root).as_posix()] = digest(item)
    return entries


def connection(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def inspect(data):
    with connection(data / "library.db") as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("DATABASE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 2:
            if (
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='v2_pending'"
                ).fetchone()
                and db.execute("SELECT 1 FROM v2_pending").fetchone()
            ):
                raise ValueError("PENDING")
            rev, body = db.execute(
                "SELECT rev,body FROM v2_documents WHERE slot='active'"
            ).fetchone()
            installation = json.loads(body)["installationId"]
        elif version == 1:
            rev = db.execute(
                "SELECT max(id) FROM revisions WHERE confirmed=1"
            ).fetchone()[0]
        else:
            raise ValueError("SCHEMA")
        for key, size in db.execute(
            "SELECT hash,size FROM files WHERE storage='media'"
        ):
            if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                raise ValueError("MEDIA_KEY")
            path = data / "media" / key
            if path.is_symlink() or path.stat().st_size != size or digest(path) != key:
                raise ValueError("MEDIA")
    if (data / "events.db").exists():
        with connection(data / "events.db") as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("EVENTS")
    if rev:
        raw = (data / "active").read_bytes()
        doc = json.loads(raw)
        payload = raw.removeprefix(b'{"config":').rsplit(b',"crc":', 1)[0]
        if zlib.crc32(payload) != doc["crc"] or json.loads(payload) != doc["config"]:
            raise ValueError("CRC")
        if doc["config"]["revision"] != rev or (
            version == 2 and doc["config"].get("installationId") != installation
        ):
            raise ValueError("REVISION")
    return dict(schema=version, revision=rev)


def verify(root):
    record = json.loads((root / "snapshot.json").read_bytes())
    if (
        record["format"] != 1
        or record["files"] != manifest(root)
        or inspect(root / "data") != record["library"]
    ):
        raise ValueError("INTEGRITY")
    return record["library"]


def copy_tree(source, target):
    target.mkdir(mode=0o700)
    for item in source.iterdir():
        if item.is_symlink():
            raise ValueError("LINK")
        out = target / item.name
        if item.is_dir():
            copy_tree(item, out)
        elif item.is_file():
            shutil.copy2(item, out)
        else:
            raise ValueError("SPECIAL_FILE")


def create(source, target, *, restore=False):
    source, target = source.resolve(), target.resolve()
    if target.exists() or target.is_relative_to(source):
        raise FileExistsError(target)
    if restore:
        verify(source)
    elif (source / "data/bootstrap.json").exists():
        raise ValueError("EXTERNAL_CONFIGURATION")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir(mode=0o700)
        data = stage / "data"
        data.mkdir(mode=0o700)
        for item in (source / "data").iterdir():
            if item.name in (
                "usb",
                "ram",
                "transport",
                "runtime.sock",
                "stop.sock",
                "runtime.lock",
                "candidate",
                "backup.tmp",
            ) or item.name.endswith(("-wal", "-shm", "-journal", ".tmp", ".port")):
                continue
            if item.is_symlink():
                raise ValueError("LINK")
            dest = data / item.name
            if item.is_dir():
                copy_tree(item, dest)
            elif item.name.endswith(".db"):
                with connection(item) as src, closing(sqlite3.connect(dest)) as dst:
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=DELETE")
            elif item.is_file():
                shutil.copy2(item, dest)
            else:
                raise ValueError("SPECIAL_FILE")
        for name in ("cert", "broker", "daemon.conf", "status.json"):
            item = source / name
            if item.is_symlink():
                raise ValueError("LINK")
            if item.is_dir():
                copy_tree(item, stage / name)
            elif item.exists():
                shutil.copy2(item, stage / name)
        result = inspect(data)
        if restore:
            if verify(source) != result:
                raise ValueError("CHANGED")
        else:
            record = dict(format=1, library=result, files=manifest(stage))
            (stage / "snapshot.json").write_text(
                json.dumps(record, sort_keys=True), encoding="utf8"
            )
            verify(stage)
        if target.exists():
            raise FileExistsError(target)
        stage.rename(target)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Резерв приложения на внутреннем диске и восстановление в новый каталог"
    )
    parser.add_argument("action", choices=["backup", "verify", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    args = parser.parse_args()
    if (args.action == "verify") != (args.destination is None):
        parser.error("Для копирования укажите новый каталог назначения")
    os.umask(0o077)
    print(
        verify(args.source)
        if args.action == "verify"
        else create(args.source, args.destination, restore=args.action == "restore")
    )
