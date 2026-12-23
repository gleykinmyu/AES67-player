import shutil

import pytest

from player import snapshot
from player.control_v2 import Control
from player.tests.test_control_v2 import seed


def test_backup_verify_restore(player, tmp_path):
    seed(tmp_path, player[2])
    s = Control(tmp_path)
    s.state()
    s.db.close()
    source = tmp_path.parent / (tmp_path.name + "-live")
    source.mkdir()
    shutil.copytree(
        tmp_path,
        source / "data",
        ignore=shutil.ignore_patterns("*.sock", "*.raw", "runtime.lock"),
    )
    backup = source.parent / (tmp_path.name + "-backup")
    restored = source.parent / (tmp_path.name + "-restored")
    assert snapshot.create(source, backup) == dict(schema=2, revision=1)
    with pytest.raises(FileExistsError):
        snapshot.create(source, backup)
    assert snapshot.create(backup, restored, restore=True) == dict(schema=2, revision=1)
    assert (restored / "data/media" / player[2]).read_bytes() == (
        tmp_path / "media" / player[2]
    ).read_bytes()
    (backup / "data/media" / player[2]).write_bytes(b"bad")
    with pytest.raises(ValueError, match="INTEGRITY"):
        snapshot.create(backup, source.parent / "never", restore=True)
