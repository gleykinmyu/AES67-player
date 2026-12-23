import wave

import pytest

from player.tests.matrix_probe import check_empty, graph, run


def test_silent_files(tmp_path):
    (tmp_path / "media").mkdir()
    config = graph(tmp_path, True)
    assert len(config["blocks"]) == 16 and len(config["links"]) == 128
    assert all(o["mute"] for o in config["outputs"])
    assert len(list((tmp_path / "media").iterdir())) == 16
    for block in config["blocks"].values():
        (track,) = block["tracks"]
        with wave.open(str(tmp_path / "media" / track["file"])) as f:
            assert track["stream"] and track["frames"] == f.getnframes()
            assert f.readframes(f.getnframes()) == bytes(2 * f.getnframes())


def test_refuse_live_or_occupied_volume(tmp_path):
    state = dict(revision=0, ptp="locked")
    (tmp_path / "media").mkdir()
    with pytest.raises(RuntimeError, match="PRIVATE_VOLUME"):
        check_empty(tmp_path, state, "silent-alsa")
    (tmp_path / ".matrix-probe").touch()
    for mode in ("null", "silent-null"):
        with pytest.raises(RuntimeError, match="SINK"):
            check_empty(tmp_path, state, mode)
    with pytest.raises(RuntimeError, match="NOT_EMPTY"):
        check_empty(tmp_path, dict(state, revision=1), "silent-alsa")
    (tmp_path / "library.db").touch()
    with pytest.raises(RuntimeError, match="PRIVATE_VOLUME"):
        check_empty(tmp_path, state, "silent-alsa")


@pytest.mark.parametrize("mode", ["silent-null", "null"])
@pytest.mark.parametrize("player", ["null"], indirect=True)
def test_probe(player, tmp_path, mode):
    (tmp_path / "media" / player[2]).unlink()
    (tmp_path / ".matrix-probe").touch()
    run(tmp_path, mode, 1)
