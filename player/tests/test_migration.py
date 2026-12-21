import json
import subprocess
import sys

from player.migration import preview
from player.model import Document


def example():
    def block(kind, empty=False):
        tracks = [] if empty else [dict(id=1, file="a" * 64)]
        return dict(kind=kind, name="Общий", tracks=tracks)

    return Document.model_validate(
        dict(
            scenes={1: "Зал", 2: "Фойе", 3: "Улица", 4: "Резерв", 5: "Пустая"},
            active={3: "b", 1: "a", 2: "a", 5: "a"},
            shows=dict(
                a=dict(
                    name="A",
                    blocks=dict(
                        bg=block("music"),
                        bell=block("messages"),
                        empty=block("messages", empty=True),
                        old=block("messages"),
                    ),
                    assignments={
                        1: dict(music="bg", messages="bell"),
                        2: dict(music="bg", messages="empty"),
                        3: dict(messages="old"),
                        5: {},
                    },
                ),
                b=dict(
                    name="B",
                    blocks=dict(bell=block("messages")),
                    assignments={3: dict(messages="bell")},
                ),
            ),
            routes=dict(
                a=[
                    dict(block="bg", output=1, effect="DUCK", depthDb=-18),
                    dict(block="bell", output=1),
                    dict(block="old", output=1),
                    dict(
                        block="bg", output=2, effect="MUTE", trigger="MANUAL",
                        sources=["empty", "old", "bell"],
                    ),
                    dict(block="bg", output=3, effect="DUCK"),
                ],
                b=[dict(block="bell", output=1)],
            ),
        )
    )


def test_identity_and_unused():
    doc = example()
    before = doc.model_dump_json()
    report = preview(doc)
    assert doc.model_dump_json() == before
    assert report["previewOnly"]
    assert [p["source"] for p in report["players"]] == [
        "a:bell", "a:bg", "a:empty", "b:bell"
    ]
    assert [g["players"] for g in report["groups"]] == [[1, 2], [2, 3], [4], [], []]
    assert report["players"][1]["mode"] == "playlist"
    assert report["players"][2]["mode"] == "single"
    assert report["inactiveBlocks"] == ["a:old"]
    assert report["inactiveAssignments"] == [
        dict(scene=3, show="a", music=None, messages="old")
    ]
    doc.active = dict(reversed(doc.active.items()))
    assert preview(doc) == report


def test_ducking_and_review():
    report = preview(example())
    auto, _, manual, missing, _ = report["routes"]
    assert auto["triggers"] == [1, 4] and auto["depthDb"] == -18
    assert manual["triggers"] == [1] and manual["effect"] == "MUTE"
    assert missing["triggers"] == []
    assert [r["reason"] for r in report["review"]] == [
        "inactive-route", "inactive-trigger", "inactive-trigger",
        "no-triggers", "shared-output",
    ]


def test_preview_cli(tmp_path):
    path = tmp_path / "document.json"
    command = [sys.executable, "-m", "player.migration", str(path)]
    original = Document().model_dump_json().encode()
    path.write_bytes(original)
    assert json.loads(subprocess.check_output(command))["players"] == []
    assert path.read_bytes() == original
    path.write_bytes(b'{"private":"do-not-echo"}')
    result = subprocess.run(command, capture_output=True)
    assert result.returncode == 2
    assert b"do-not-echo" not in result.stderr
    assert not result.stdout
