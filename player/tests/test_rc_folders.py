"""Logical moves must not replace the inode held by a playing source."""
import sqlite3
import pytest
from fastapi import HTTPException

from common.storage import Library
from common.diagnostics import Monitor
from player.control_v2 import Control, Order
from player.tests.test_control_v2 import seed
from player.tests.test_runtime_v2 import wait_for


def test_move_while_reading(tmp_path, player):
    digest = player[2]
    seed(tmp_path, digest)
    service = Control(tmp_path)
    service.monitor = Monitor(tmp_path)
    lib = Library(service)
    lib.init_folders()
    try:
        lib.mkdir("", "Музыка")
        folder = lib.mkdir("Музыка", "Акт 1")["path"]
        with pytest.raises(HTTPException):
            lib.mkdir("Музыка", "Акт 1")
        with pytest.raises(HTTPException):
            lib.mkdir("", "../")
        service.state()
        service.command(Order(revision=1, players=[1], action="play"))
        wait_for(lambda ps: ps["1"]["status"] == "playing")
        path = tmp_path / "media" / digest
        with path.open("rb") as source:
            lib.move(digest, "media", folder)
            assert lib.list()[0]["folder"] == folder
            assert len(lib.list()[0]["used"]) == 2
            service.db.execute("INSERT INTO files VALUES(?,?,?,?)",
                               ("c"*64, "media", "Demo.wav", 100))
            with pytest.raises(HTTPException, match="409"):
                lib.move(digest, "media", "")
            service.db.executescript("""
                CREATE TRIGGER abort_move AFTER INSERT ON file_folder
                BEGIN SELECT RAISE(ABORT,'interruption'); END;
            """)
            with pytest.raises(sqlite3.IntegrityError):
                lib.move(digest, "media", "Музыка")
            assert next(f for f in lib.list() if f["file"] == digest)["folder"] == folder
            assert source.read() == path.read_bytes()
            assert service.state()["players"]["1"]["status"] == "playing"
    finally:
        lib.workers.shutdown()
        service.monitor.db.close()
        service.db.close()
