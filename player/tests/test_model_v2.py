import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from player.model_v2 import Device, Installation, Showfile


def fixture():
    return json.loads(
        (Path(__file__).parent / "fixtures/installation-v2.json").read_text(
            encoding="utf-8"
        )
    )


def test_groups_and_portability():
    doc = Installation.model_validate(fixture())
    assert doc.select(groups=[1, 2, 1]) == [1, 2, 3, 4]
    assert doc.select(groups=[1, 2], intersection=True) == [1, 4]
    assert doc.select(players=[3, 1], groups=[1]) == [1, 2, 3, 4]
    assert doc.select(groups=[3]) == []
    with pytest.raises(ValueError, match="UNKNOWN_TARGET"):
        doc.select(groups=[99])
    show = doc.showfile(groups=[1, 2])
    assert [slot.id for slot in show.players] == [1, 2, 3, 4]
    assert Showfile.model_validate_json(show.model_dump_json()) == show
    data = show.model_dump()
    assert set(data) == {"schemaVersion", "installationId", "players"}
    assert all("protected" not in p and "name" not in p for p in data["players"])
    data["players"][0]["protected"] = False
    with pytest.raises(ValidationError):
        Showfile.model_validate(data)
    data["players"][0] = data["players"][1]
    with pytest.raises(ValidationError, match="PLAYER_ID"):
        Showfile.model_validate(data)
    with pytest.raises(ValidationError):
        Device(schemaVersion=2, nodeId="A", password="test")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(schemaVersion=1),
        lambda d: d["players"][0].update(id=True),
        lambda d: d["players"][0].update(id=65536),
        lambda d: d["players"].append(d["players"][0]),
        lambda d: d["groups"].append(d["groups"][0]),
        lambda d: d["groups"][0]["players"].append(1),
        lambda d: d["groups"][0]["players"].append(12),
        lambda d: d["messages"].clear(),
        lambda d: d["players"][2].update(startup="always"),
        lambda d: d["players"][2]["tracks"].append(d["players"][2]["tracks"][0]),
        lambda d: d["routes"][0].update(sources=[1]),
        lambda d: d["routes"][0].update(player=4),
        lambda d: d["routes"][0].update(output=9),
        lambda d: d["routes"].append(d["routes"][0]),
    ],
)
def test_invalid_document(change):
    data = fixture()
    change(data)
    with pytest.raises(ValidationError):
        Installation.model_validate(data)
