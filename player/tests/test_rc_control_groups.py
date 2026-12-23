"""One Runtime transaction per selection even when 64 players participate."""

import pytest

from common.diagnostics import Monitor
from player.control_v2 import Control, Order
from player.ipc import Error
from player.model_v2 import Installation
from player.tests.test_runtime_v2 import wait_for


def test_atomic_groups(player, tmp_path):
    c = Control(tmp_path)
    c.monitor = Monitor(tmp_path)
    doc = c.draft()["document"]
    digest = player[2]
    sizes = [16, 17, 32, 64, 0]
    doc.update(
        players=[
            dict(
                id=i,
                name=f"P{i}",
                role="music",
                mode="playlist",
                loop=True,
                inMs=0,
                outMs=0,
                tracks=[dict(id=1, file=digest)],
            )
            for i in range(1, 65)
        ],
        groups=[
            dict(id=i, name=f"G{i}", players=list(range(1, n + 1)))
            for i, n in enumerate(sizes, 1)
        ],
        routes=[dict(player=i, output=1) for i in range(1, 65)],
    )
    try:
        d = c.save(c.rev, c.draft()["version"], Installation.model_validate(doc))
        c.apply(c.rev, d["version"])

        def command(action, *, revision=None, allowed=None, **kw):
            return c.command(
                Order(action=action, revision=revision or c.rev, **kw), allowed
            )

        with pytest.raises(Error, match="STALE"):
            command("stop", groups=[1], revision=c.rev - 1)
        with pytest.raises(Error, match="BATCH"):
            command("stop", groups=[5])
        command("play", players=[1, 64])
        wait_for(lambda ps: all(ps[i]["status"] == "playing" for i in ("1", "64")))
        with pytest.raises(Error, match="FORBIDDEN"):
            command("stop", groups=[4], allowed={1})
        with pytest.raises(Error, match="RESOURCES"):
            command("play", groups=[4])
        for i, n in enumerate(sizes[:-1], 1):
            selected = [1, i, i]
            before = c.state()["players"]
            assert all(before[str(k)]["status"] == "stopped" for k in range(2, 64))
            assert before["64"]["status"] == "playing"
            assert before["1"]["status"] == "playing"
            assert command("mute", groups=selected, players=[1, 1], value=True)[
                "players"
            ] == list(range(1, n + 1))
            wait_for(
                lambda ps: all(ps[str(j)]["mute"] == (j <= n) for j in range(1, 65))
            )
            assert command("stop", groups=selected)["players"] == list(range(1, n + 1))
            wait_for(
                lambda ps: ps["1"]["status"] == "stopped"
                and ps["64"]["status"] == ("stopped" if n == 64 else "playing")
            )
            if n < 64:
                command("play", players=[1])
                wait_for(lambda ps: ps["1"]["status"] == "playing")
    finally:
        c.db.close()
        c.monitor.db.close()
