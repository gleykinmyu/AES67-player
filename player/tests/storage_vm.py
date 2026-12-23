"""Run only in a disposable ARM64 initramfs with QEMU -nic none.

Install Control dependencies, ffprobe and ffmpeg or set ANALYSE. From the
repository root inside the guest (with /proc mounted), run as root:

    mkdir /scratch
    mount -t tmpfs -o size=2m tmpfs /scratch
    touch /run/disposable-player-vm
    python3 -B -m player.tests.storage_vm
"""

from contextlib import closing
import errno
import io
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import wave

from fastapi import HTTPException

from common.diagnostics import Monitor
from common.storage import Library
from player import store_v2 as store
from player.control_v2 import Control
from player.service import Service
from player.tests.check_v2_copy import compare_v1
from player.tests.test_migration import example

ROOT = Path("/scratch")
FILL = ROOT / "fill"


def check_guest():
    if not __debug__ or not Path("/run/disposable-player-vm").is_file():
        raise RuntimeError("isolated guest and assertions required")
    if os.uname().machine != "aarch64" or set(dict(socket.if_nameindex()).values()) != {
        "lo"
    }:
        raise RuntimeError("ARM64 guest without network adapters required")
    mounts = [r.split() for r in Path("/proc/mounts").read_text().splitlines()]
    if not (
        ROOT.is_mount()
        and not ROOT.is_symlink()
        and not any(ROOT.iterdir())
        and [r[2] for r in mounts if r[1] == str(ROOT)] == ["tmpfs"]
        and shutil.disk_usage(ROOT).total == 2 * 1024**2
    ):
        raise RuntimeError("empty private 2 MiB tmpfs required")


def fill():
    with FILL.open("xb", buffering=0) as f:
        try:
            while True:
                f.write(bytes(65536))
        except OSError as e:
            if e.errno != errno.ENOSPC:
                raise
    assert shutil.disk_usage(ROOT).free == 0


def migration():
    source = ROOT / "library.db"
    candidate = ROOT / "candidate.db"
    restored = ROOT / "restored.db"
    with closing(Service(ROOT).db) as db:
        body = example().model_dump_json()
        db.execute("update revisions set body=?", (body,))
        db.execute("update draft set body=?,rev=9", (body,))
    original = source.read_bytes()

    def interrupt(db):
        # Make SQLite spill dirty pages before the last schema write.
        db.execute("pragma cache_size=2")

        def trace(sql):
            if sql == "PRAGMA user_version=2":
                assert candidate.with_name("candidate.db-journal").is_file()
                os.kill(os.getpid(), signal.SIGKILL)

        db.set_trace_callback(trace)
        store.migrate(db, 0, 9)

    pid = os.fork()
    if not pid:
        store.copy_database(source, candidate, interrupt)
        os._exit(1)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == -signal.SIGKILL
    assert candidate.with_name("candidate.db-journal").is_file()
    assert candidate.stat().st_size > len(original)
    with closing(sqlite3.connect(candidate)) as db:
        assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert store.version(db) == 1
    compare_v1(source, candidate)
    assert source.read_bytes() == original
    candidate.unlink()
    print("PASS SIGKILL during migration, journal recovery, v1 rows and schema")

    def out_of_space(db):
        fill()
        store.migrate(db, 0, 9)

    try:
        store.copy_database(source, candidate, out_of_space)
    except sqlite3.Error as exc:
        assert exc.sqlite_errorcode == sqlite3.SQLITE_FULL
    else:
        raise AssertionError("migration unexpectedly committed")
    FILL.unlink()
    assert not candidate.exists() and source.read_bytes() == original
    assert (
        store.copy_database(source, candidate, lambda db: store.migrate(db, 0, 9)) == 2
    )
    assert store.copy_database(candidate, restored, store.restore) == 1
    compare_v1(source, restored)
    assert source.read_bytes() == original
    print("PASS SQLITE_FULL during migration, retry v2 and restore v1")


def silence(frames):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 48000, frames, "NONE", ""))
        wav.writeframes(bytes(frames * 2))
    return data.getvalue()


def uploads():
    home = ROOT / "control"
    home.mkdir()
    service = Control(home)
    monitor = service.monitor = Monitor(home)
    library = Library(service)
    first, second = silence(24000), silence(48000)

    def upload(name, data):
        return library.upload(name, io.BytesIO(data), "media")

    def issues():
        return {i["code"]: i for i in monitor.summary()["issues"]}

    try:
        old = upload("old.wav", first)
        library.workers.shutdown()
        assert library.jobs[old["job"]]["status"] == "completed"
        library = Library(service)
        path = home / "media" / old["file"]
        fill()
        monitor.record("COMMAND", "ok")
        assert issues()["DIAGNOSTICS_WRITE"]["active"]
        for available in (0, 32768):
            # Exercise both a full volume and space for only part of the WAV.
            if available:
                os.truncate(FILL, FILL.stat().st_size - available)
            assert shutil.disk_usage(ROOT).free == available
            try:
                upload("new.wav", second)
            except HTTPException as exc:
                assert exc.status_code == 507 and exc.__cause__.errno == errno.ENOSPC
            else:
                raise AssertionError("upload unexpectedly committed")
            assert issues()["STORAGE_WRITE_MEDIA"]["active"]
            assert list(path.parent.iterdir()) == [path] and path.read_bytes() == first
            assert service.db.execute("select hash from files").fetchall() == [
                (old["file"],)
            ]
        FILL.unlink()
        new = upload("new.wav", second)
        library.workers.shutdown()
        assert library.jobs[new["job"]]["status"] == "completed"
        assert (path.parent / new["file"]).read_bytes() == second
        assert path.read_bytes() == first
        assert issues()["STORAGE_WRITE_MEDIA"]["resolved"]
        assert issues()["DIAGNOSTICS_WRITE"]["resolved"]
        assert monitor.db.execute(
            "select status from events where code='COMMAND'"
        ).fetchall() == [("ok",)]
        for db in (service.db, monitor.db):
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
        print(
            "PASS ENOSPC HTTP 507, old bytes intact, no orphan, upload and diagnostics recovered"
        )
    finally:
        library.workers.shutdown()
        service.db.close()
        monitor.db.close()


if __name__ == "__main__":
    check_guest()
    migration()
    uploads()
