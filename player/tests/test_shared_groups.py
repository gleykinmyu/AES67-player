from player.control_v2 import Control, Order
from player.model_v2 import Installation
from common.diagnostics import Monitor
from player.tests.test_runtime_v2 import wait_for


def test_three_groups(player, tmp_path):
    c = Control(tmp_path)
    c.monitor = Monitor(tmp_path)
    doc = c.draft()["document"]
    file = player[2]
    c.db.execute(
        "INSERT INTO files VALUES(?,?,?,?)",
        (file, "media", "example.wav", (tmp_path / "media" / file).stat().st_size),
    )
    doc.update(
        players=[
            dict(
                id=i,
                name=f"P{i}",
                role="music" if i in (1, 5) else "messages",
                mode="playlist" if i in (1, 5) else "single",
                tracks=[dict(id=1, file=file)],
                inMs=0,
                outMs=0,
                loop=True,
            )
            for i in range(1, 6)
        ],
        groups=[dict(id=i, name=f"G{i}", players=[1, i + 1]) for i in range(1, 4)],
        messages=[dict(id=1, name="A")],
        routes=[dict(player=i, output=i) for i in range(1, 6)],
    )

    def apply():
        d = c.save(c.rev, c.draft()["version"], Installation.model_validate(doc))
        c.apply(c.rev, d["version"])

    def cmd(**kw):
        return c.command(Order(action="play", revision=c.rev, track=1, **kw))

    apply()
    assert cmd(groups=[1, 2, 3])["players"] == [1, 2, 3, 4]
    s = wait_for(lambda ps: all(ps[str(i)]["position"] > 0.1 for i in range(1, 5)))
    a = s["players"]["1"]
    assert len([e for e in s["events"] if e["type"] == "started"]) == 4
    for g in range(1, 4):
        cmd(groups=[g])
    assert cmd(players=[5])["players"] == [5]
    t = wait_for(lambda ps: ps["5"]["position"] > 0.05)
    assert t["players"]["1"]["playbackId"] == a["playbackId"]
    assert t["players"]["1"]["position"] > t["players"]["5"]["position"] + 0.07
    assert len([e for e in t["events"] if e["type"] == "started"]) == 5
    for g in doc["groups"]:
        g["players"] = [1, 2]
    apply()
    assert cmd(groups=[1, 2, 3])["players"] == [1, 2]
    last = c.state(since=0)
    assert last["players"]["2"]["playbackId"] == t["players"]["2"]["playbackId"]
    assert last["players"]["1"]["playbackId"] == a["playbackId"]
    assert len([e for e in last["events"] if e["type"] == "started"]) == 5
    c.db.close()
    c.monitor.db.close()
