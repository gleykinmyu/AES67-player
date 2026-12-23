"""Offline upgrade. Validate a private copy, then exchange directories on Linux."""

import argparse
import ctypes
import json
import math
import time
import zlib
import os
from pathlib import Path
import sqlite3
import subprocess
from contextlib import closing

from player import snapshot


def exchange(left, right):
    # renameat2(RENAME_EXCHANGE) keeps both generations even on power loss.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameat2(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        raise OSError(ctypes.get_errno(), "RENAME_EXCHANGE")
    for parent in {left.parent, right.parent}:
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def convert(data, revision, draft):
    from player import store_v2

    with closing(sqlite3.connect(data / "library.db")) as db:
        if store_v2.version(db) == 2:
            raise ValueError("ALREADY_V2")
        mapping = store_v2.migrate(db, revision, draft, media_root=data)
        issues = []
        for (report,) in db.execute("SELECT migration_report FROM v2_documents"):
            issues.extend(r["reason"] for r in json.loads(report)["review"])
        if {"unindexed-media", "missing-media"}.intersection(issues):
            raise ValueError("MISSING_MEDIA")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("DATABASE")
        print(json.dumps(dict(players=len(mapping), review=issues)))
    # Legacy startup checkpoints must never be consumed under newly assigned IDs.
    archive = data.parent / "legacy"
    archive.mkdir()
    for name in ("active", "previous", "playback"):
        if (data / name).exists():
            (data / name).rename(archive / name)


def seed_runtime(data):
    from player.control_v2 import Control, Order
    from player.store_v2 import identities
    from player.ipc import call, Error
    from common.diagnostics import Monitor

    control = Control(data)
    control.monitor = Monitor(data)
    try:
        if control.monitor.db is None:
            raise ValueError("DIAGNOSTICS_WRITE")
        for _ in range(100):
            try:
                status = control.state()
                break
            except Error as exc:
                if exc.code != "ENGINE":
                    raise
                time.sleep(0.1)
        else:
            raise ValueError("ENGINE")
        if (
            not status["ready"]
            or status["ptp"] != "disabled"
            or status["degraded"]
            or status["fallback"]
        ):
            raise ValueError("PREFLIGHT")
        old = data.parent / "legacy"
        if (old / "playback").exists():
            raw = (old / "playback").read_bytes()
            record = json.loads(raw)
            payload = raw.removeprefix(b'{"config":').rsplit(b',"crc":', 1)[0]
            if zlib.crc32(payload) != record["crc"]:
                raise ValueError("PLAYBACK")
            saved = record["config"]
            if saved["revision"] == control.rev:
                keys = sorted(
                    json.loads((old / "active").read_bytes())["config"]["blocks"]
                )
                mapping = identities(control.db)
                targets = [(i, dict(players=[mapping[k]])) for i, k in enumerate(keys)]
                targets.extend((64 + i, dict(output=i + 1)) for i in range(8))
                levels = []
                for i, target in targets:
                    gain, mute = saved["levels"][i]
                    if not (0 < gain <= 4 and type(mute) is bool):
                        raise ValueError("LEVEL")
                    db = max(-80.0, min(12.0 if i < 64 else 0.0, 20 * math.log10(gain)))
                    levels.append((target, db, mute))
                    for action, value in [("gainDb", db), ("mute", mute)]:
                        control.command(
                            Order(
                                revision=control.rev,
                                action=action,
                                value=value,
                                **target,
                            )
                        )
                deadline = time.monotonic() + 3
                while True:
                    actual = control.state()
                    for target, db, mute in levels:
                        row = (
                            actual["players"][str(target["players"][0])]
                            if "players" in target
                            else actual["outputs"][target["output"] - 1]
                        )
                        if abs(row["gainDb"] - db) > 0.01 or row["mute"] != mute:
                            break
                    else:
                        break
                    if time.monotonic() >= deadline:
                        raise ValueError("LEVEL_RESTORE")
                    time.sleep(0.02)
        if not call("stopAll").get("checkpointed"):
            raise ValueError("CHECKPOINT")
        snapshot.inspect(data)
    finally:
        if control.monitor.db is not None:
            control.monitor.db.close()
        control.db.close()


def owner(path, uid, gid):
    for item in (path, *path.rglob("*")):
        if item.is_symlink():
            raise ValueError("LINK")
        os.chown(item, uid, gid)


def run(source, work, revision, draft, *, apply=False, image=None):
    if apply:
        if not image:
            raise ValueError("PREFLIGHT")
        if os.getenv("WINDOW_CONFIRMED") != "yes":
            raise ValueError("WINDOW_REQUIRED")
        if subprocess.check_output(
            [
                "docker",
                "ps",
                "-q",
                "--filter",
                "label=com.docker.compose.project=aes67-v1",
            ]
        ).strip():
            raise ValueError("STOP_FIRST")
    if snapshot.inspect(source / "data")["schema"] == 2:
        print("База v2 уже установлена")
        return
    if work.is_relative_to(source) or source.is_relative_to(work):
        raise ValueError("DESTINATION")
    work.mkdir(mode=0o700)
    snapshot.create(source, work / "backup")
    stage = work / "candidate"
    snapshot.create(work / "backup", stage, restore=True)
    data = stage / "data"
    if image:
        uid, gid = (source / "data").stat().st_uid, (source / "data").stat().st_gid
        if not uid or not gid:
            raise ValueError("OWNER")
        owner(stage, uid, gid)
        options = [
            "docker",
            "run",
            "--rm",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{uid}:{gid}",
            "-v",
            str(stage) + ":/stage",
        ]
        cmd = options + [
            "-e",
            "PLAYER_HOME=/stage/data",
            "--entrypoint",
            "python",
            image,
            "-B",
            "-m",
            "player.upgrade_data",
            "--revision",
            str(revision),
            "--draft",
            str(draft),
        ]
        subprocess.run(cmd + ["--convert"], check=True)
        engine = image.replace("local/player-control:", "local/player-runtime:")
        container = subprocess.check_output(
            options + ["-d", "-w", "/stage/data", engine, "null"], text=True
        ).strip()
        try:
            subprocess.run(cmd + ["--seed"], check=True, timeout=180)
        finally:
            subprocess.run(["docker", "stop", "-t", "8", container], check=True)
        for name in ("runtime.sock", "stop.sock", "runtime.lock"):
            (data / name).unlink(missing_ok=True)
    else:
        convert(data, revision, draft)
    with snapshot.connection(data / "library.db") as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise ValueError("SCHEMA")
    snapshot.verify(work / "backup")
    if apply:
        if subprocess.check_output(
            [
                "docker",
                "ps",
                "-q",
                "--filter",
                "label=com.docker.compose.project=aes67-v1",
            ]
        ).strip():
            raise ValueError("STOP_FIRST")
        if source.stat().st_dev != stage.stat().st_dev:
            raise ValueError("SAME_VOLUME_REQUIRED")
        os.sync()
        exchange(source / "data", data)
        print("База переключена. Прежние данные сохранены в каталоге candidate/data")
    else:
        print("Пробная миграция завершена. Рабочие данные не изменены")


def main():
    p = argparse.ArgumentParser(description="Проверка миграции v1 на копии")
    p.add_argument("--revision", required=True, type=int)
    p.add_argument("--draft", required=True, type=int)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--seed", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--convert", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--work", type=Path)
    args = p.parse_args()
    if args.seed:
        seed_runtime(Path("/stage/data"))
        return
    if args.convert:
        convert(Path("/stage/data"), args.revision, args.draft)
        return
    if not args.work:
        p.error("Укажите --work с именем нового каталога")
    os.umask(0o077)
    run(
        Path("state/v1").resolve(),
        args.work.resolve(),
        args.revision,
        args.draft,
        apply=args.apply,
        image="local/player-control:" + os.environ.get("PLAYER_VERSION", "dev"),
    )


if __name__ == "__main__":
    main()
