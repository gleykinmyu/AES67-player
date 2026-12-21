from player.service import Service
from player.packages import export_package, import_package
from player.model import Document
from player.ipc import Error
from common.storage import Library
import pytest, zipfile


def test_package(player, tmp_path):
    _, _, h = player
    s = Service(tmp_path)
    lib = Library(s)
    doc = Document.model_validate(
        dict(
            shows=dict(
                main=dict(
                    name="main",
                    blocks=dict(
                        m=dict(
                            name="m",
                            kind="music",
                            tracks=[dict(file=h, id=1), dict(file=h, id=2)],
                        )
                    ),
                    assignments={1: dict(music="m")},
                )
            )
        )
    )
    s.save(0, doc)
    s.apply(1)
    package = export_package(s, "main", True)
    assert len(zipfile.ZipFile(package).namelist()) == 2
    assert import_package(s, lib, package, 1)["conflicts"] == ["SHOW"]
    assert import_package(s, lib, package, 1, True, "copy")["version"] == 2
    assert "copy" not in s.doc.shows
    with zipfile.ZipFile(package, "a") as z:
        z.writestr("../outside", "payload")
    with pytest.raises(Error):
        import_package(s, lib, package, 2, True, "other")
    assert not (tmp_path.parent / "outside").exists()
    lib.workers.shutdown()
