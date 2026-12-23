import struct
from player.observe import Counters
from player.soak import problems


def test_anomaly_context():
    c = Counters()

    def feed(n, t):
        h = bytearray(54)
        h[14] = 69
        struct.pack_into("!BBHII", h, 42, 128, 98, n, t, 12345678)
        c.packet(h, 1000 * c.total)

    feed(65535, 2**32 - 48)
    feed(0, 0)
    feed(2, 96)
    feed(1, 48)
    feed(2, 96)
    feed(3, 145)
    for i in range(4, 100):
        feed(i, 48 * i + 1)
    assert c.continuous == c.duplicates == c.late == c.wraps == 1
    assert len(c.incident) <= 65 and c.incident[-1][0] == 35
    assert "12345678" not in str(c.incident)


def test_reset():
    s = dict(
        ready=True,
        locked=True,
        rtp=True,
        engine="a",
        frame=1,
        packets=1,
        xruns=0,
        drops=0,
        gaps=0,
        timestamps=0,
        streamChanges=0,
        masterChanges=0,
        wraps=2,
        observer="a",
        sampleTime=1,
    )
    assert set(
        problems(s, dict(s, frame=2, packets=2, wraps=0, observer="b", sampleTime=25))
    ) == {"observer", "wraps", "interval"}


def test_preflight(tmp_path):
    from player.tests.test_runtime_v2 import installation
    from player.control_v2 import Control
    from types import SimpleNamespace
    from threading import RLock

    (tmp_path / "media").mkdir()
    doc = installation(tmp_path)
    s = dict(ready=True, revision=1, ptp="locked", degraded=False, rtp=False)
    c = SimpleNamespace(doc=doc, state=lambda: s, rev=1, lock=RLock())
    report = Control.preflight(c)
    assert report["local"] and not report["ready"] and report["transmission"] == "FAIL"
    del s["rtp"]
    assert Control.preflight(c)["transmission"] == "UNKNOWN"
    s["rtp"] = True
    doc.players[-1].tracks.clear()
    assert Control.preflight(c)["ready"]
    doc.players[0].mute = True
    assert not Control.preflight(c)["ready"]


def test_capacity(tmp_path):
    from player.tests.test_runtime_v2 import installation
    from player.model_v2 import Installation
    import pytest

    (tmp_path / "media").mkdir()
    doc = installation(tmp_path).model_dump()
    doc["players"] += [
        dict(doc["players"][0], id=i, tracks=[]) for i in range(300, 361)
    ]
    with pytest.raises(ValueError, match="64"):
        Installation.model_validate(doc)


def test_shared():
    import asyncio
    from player.web import Snapshots
    from unittest.mock import Mock

    async def run():
        read = Mock(return_value={"seq": 1})
        snapshots = Snapshots(read)
        rows = await asyncio.gather(*(snapshots.get() for _ in range(20)))
        assert read.call_count == 1
        rows[0]["jobs"] = {}
        assert "jobs" not in rows[1]
        await asyncio.sleep(0.06)
        await snapshots.get()
        assert read.call_count == 2

    asyncio.run(run())


def test_reconnect():
    from player.mqtt_v2 import Bridge, Broker
    from types import SimpleNamespace
    from threading import RLock
    from unittest.mock import Mock

    cfg = Broker(
        host="localhost",
        port=1883,
        client="test6",
        username="local",
        password="test",
        tls=False,
        commands=False,
    )
    doc = SimpleNamespace(installationId="demo", players=[])
    s = SimpleNamespace(
        lock=RLock(),
        node="test",
        doc=doc,
        state=lambda **kw: dict(
            ready=True, events=[], engine="e", seq=1, revision=1, ptp="locked"
        ),
    )
    b = Bridge(s, cfg)
    b.client = Mock()
    old = b.base + "/player/12/state/status"
    b.last = {old: "stopped"}
    b.connected(b.client, None, None, SimpleNamespace(is_failure=False), None)
    b.refresh()
    b.client.publish.assert_any_call(old, b"", qos=1, retain=True)
    assert b.last[b.node + "/health"] == "ok"
    b.error = "STATE"
    b.client.reset_mock()
    b.refresh()
    b.client.publish.assert_any_call(b.node + "/health", "ok", retain=True)


def test_timing_window(player):
    import time
    from player.ipc import call

    time.sleep(0.12)
    s = call("status")
    window = s["timing"]
    assert window["samples"] >= 10
    assert window["renderCpu"] >= -1 and window["renderOverruns"] >= 0
    assert -20 <= window["renderNice"] <= 19
    for key in ("renderUs", "wakeUs", "sinkUs", "periodErrorUs"):
        assert sum(window[key]["bins"]) == window["samples"]
        assert window[key]["max"] >= 0


def test_mqtt_correlation():
    from player.mqtt_v2 import Bridge, Broker
    from types import SimpleNamespace
    from threading import RLock
    from unittest.mock import Mock
    import json

    cfg = Broker(
        host="localhost",
        client="test6",
        username="local",
        password="test",
        tls=False,
        commands=True,
    )
    status = dict(ready=True, engine="e", events=[], seq=1, revision=1, ptp="locked")
    service = SimpleNamespace(
        lock=RLock(),
        rev=1,
        node="test",
        doc=SimpleNamespace(installationId="demo", players=[]),
        state=lambda **kw: status,
        command=Mock(return_value=dict(engine="e", commandId=7)),
    )
    bridge = Bridge(service, cfg)
    bridge.online = True
    bridge.client = Mock()
    bridge.refresh()
    message = SimpleNamespace(
        topic=bridge.base + "/group/1/cmd/play",
        payload=b'{"requestId":"x"}',
        retain=False,
        dup=False,
    )
    bridge.receive(None, None, message)
    status.update(seq=2, events=[dict(commandId=7, type="cancelled", seq=2)])
    bridge.refresh()
    for name in ("accepted", "cancelled"):
        assert any(
            c.args[0] == bridge.base + "/event/" + name
            and json.loads(c.args[1])["requestId"] == "x"
            for c in bridge.client.publish.call_args_list
        )
    assert bridge.journal()[-1]["type"] == "cancelled"
    assert "requestId" not in str(bridge.journal())


def test_ipc_size(monkeypatch):
    from player.ipc import call, Error
    import pytest

    monkeypatch.delenv("PLAYER_PORT", raising=False)
    with pytest.raises(Error, match="IPC_SIZE"):
        call("apply", config={"field": "x" * (2**21)})


def test_event_replay():
    from player.web import Snapshots
    import asyncio

    def read(since=None):
        return dict(
            engine="test",
            seq=3,
            events=[
                dict(seq=i) for i in range(1, 4) if since is not None and i > since
            ],
        )

    async def run():
        snapshots = Snapshots(read, events=True)
        a, b = await asyncio.gather(
            snapshots.get(("test", 1)), snapshots.get(("test", 2))
        )
        assert [e["seq"] for e in a["events"]] == [2, 3]
        assert [e["seq"] for e in b["events"]] == [3]
        assert (await snapshots.get(("old", 99)))["resync"]

    asyncio.run(run())


def test_pending_recovery(player, tmp_path):
    from player.tests.test_control_v2 import seed
    from player.control_v2 import Control
    from player.ipc import call

    seed(tmp_path, player[2])
    c = Control(tmp_path)
    c.state()
    baseline = c.rev
    for committed in [False] + [True] * 12:
        candidate = c.doc.model_copy(deep=True)
        candidate.players[0].name = "Версия " + str(c.rev + 1)
        rev = c.rev + 1
        c.db.execute(
            "INSERT INTO v2_pending VALUES(1,?,?,1)", (rev, candidate.model_dump_json())
        )
        if committed:
            call("apply", config=candidate.program(rev, c.metadata))
        c.db.close()
        c = Control(tmp_path)
        c.state()
        assert c.rev == rev if committed else c.rev == baseline
        assert not c.db.execute("SELECT * FROM v2_pending").fetchall()
    assert c.db.execute("SELECT count(*) FROM v2_history").fetchone()[0] == 10
    c.db.close()


def test_drop_statistics():
    from player.observe import CaptureStats

    stats = CaptureStats()
    assert stats.drops(0) is None
    stats.feed(b"100 packets captured, 101 received, 2 packets dropped ", 1)
    assert stats.drops(1) is None
    stats.feed(b"by kernel\n", 2)
    assert stats.drops(3) == 2
    assert stats.drops(20) is None


def test_reconfigure_retained():
    from player.mqtt_v2 import Bridge, Broker
    from types import SimpleNamespace

    cfg = Broker(
        host="localhost", client="test6", username="local", password="test", tls=False
    )
    s = SimpleNamespace(node="test", doc=SimpleNamespace(installationId="demo"))
    old = Bridge(s, cfg)
    old.last = {"own": "value"}
    new = Bridge(s, cfg.model_copy(update={"prefix": "other"}))
    new.inherit_topics(old)
    assert new.last == old.last
    unrelated = Bridge(s, cfg.model_copy(update={"port": 1234}))
    unrelated.inherit_topics(old)
    assert not unrelated.last


def test_panel_manifest():
    from pathlib import Path
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    entries = (root / "player/ui2.sha256").read_text().splitlines()
    files = {name: digest for digest, name in (line.split() for line in entries)}
    assert set(files) == {
        "common/ui2/" + name
        for name in ("index.html", "mixer.css", "mixer.js", "panel.css", "panel.js")
    }
    for name, digest in files.items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest
    control = (root / "player/Dockerfile").read_text().split(" AS control")[-1]
    assert "COPY player player" not in control
    assert "sha256sum -c player/ui2.sha256" in control
