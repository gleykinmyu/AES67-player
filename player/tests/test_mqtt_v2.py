"""Loopback only. Run inside the isolated integration image."""

import json
import shutil
import socket
import subprocess
import time

import pytest
from common.diagnostics import Monitor
from player.tests.test_control_v2 import seed
from player.control_v2 import Control
from player.mqtt_v2 import Broker, Bridge, mqtt, persist, load


def until(condition):
    for _ in range(140):
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_multi(player, tmp_path):
    if not shutil.which("mosquitto"):
        pytest.skip("Mosquitto")
    from player.tests.test_mqtt import local_certificate

    local_certificate(tmp_path)
    seed(tmp_path, player[2])
    service = Control(tmp_path)
    service.monitor = Monitor(tmp_path)
    assert load(service) == []
    service.state()
    bridges = []
    brokers = []
    clients = []
    events = []
    try:
        for i in range(3):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            conf = tmp_path / f"{i}.conf"
            conf.write_text(
                f"listener {port} 127.0.0.1\nallow_anonymous true\n"
                "certfile mqtt-ca.crt\nkeyfile test.key\n"
            )
            brokers.append(
                subprocess.Popen(["mosquitto", "-c", conf.name], cwd=tmp_path)
            )
            time.sleep(0.2)
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
            client.on_connect = lambda c, u, f, r, p: c.subscribe("#")
            client.on_message = lambda c, u, m, n=i: events.append(
                (n, m.topic, m.payload)
            )
            client.tls_set(ca_certs=str(tmp_path / "mqtt-ca.crt"))
            client.connect("127.0.0.1", port)
            client.loop_start()
            clients.append(client)
            cfg = Broker(
                host="127.0.0.1",
                port=port,
                client=f"bridge{i}",
                username="local",
                password="test",
                tls=True,
                commands=True,
                players=[1] if i == 1 else None,
                wb=True,
                ha=True,
            )
            bridge = Bridge(service, cfg)
            bridges.append(bridge)
            bridge.start()
            until(lambda: bridge.online)
        persist(service, [b.cfg for b in bridges])
        assert len(load(service)) == 3
        base = "aes67/player/v2/"
        until(lambda: any(e[1].startswith("homeassistant/") for e in events))
        clients[0].publish(
            base + "player/1/cmd/play", "1", retain=True
        ).wait_for_publish(2)
        clients[1].publish(base + "group/1/cmd/play", "1").wait_for_publish(2)
        until(
            lambda: any(
                i == 1 and path.endswith("event/error") for i, path, _ in events
            )
        )
        assert all(
            p["status"] == "stopped" for p in service.state()["players"].values()
        )
        assert not any(n == 1 and "/player/2/" in path for n, path, _ in events)
        brokers[2].terminate()
        until(lambda: not bridges[2].online)
        topic = base + "group/1/cmd/play"
        for _ in range(2):
            clients[0].publish(
                topic, '{"requestId":"group-start"}', qos=1
            ).wait_for_publish(2)

        def receipts():
            return [
                json.loads(payload)
                for n, path, payload in events
                if n == 0 and path.endswith("/event/accepted")
            ]

        until(lambda: len(receipts()) >= 2)
        assert len({r["commandId"] for r in receipts()}) == 1
        assert all(r["requestId"] == "group-start" for r in receipts())
        until(
            lambda: any(
                n == 0
                and path.endswith("/event/applied")
                and json.loads(payload).get("requestId") == "group-start"
                for n, path, payload in events
            )
        )
        until(
            lambda: all(
                p["status"] == "playing" for p in service.state()["players"].values()
            )
        )
        until(
            lambda: any(
                n == 1 and payload == b"playing" and path.endswith("/state/status")
                for n, path, payload in events
            )
        )
        assert not any(n == 1 and "event/accepted" in path for n, path, _ in events)
        brokers[2].wait(timeout=5)
        brokers[2] = subprocess.Popen(["mosquitto", "-c", "2.conf"], cwd=tmp_path)
        until(lambda: bridges[2].online)
        until(
            lambda: any(
                n == 2
                and path.endswith("/player/1/state/status")
                and value == b"playing"
                for n, path, value in events
            )
        )
        assert not any(n == 2 and "/event/started" in path for n, path, _ in events)
        bridge = bridges[0]

        def latest(suffix):
            path = bridge.node + "/" + suffix
            return next(
                (p for n, t, p in reversed(events) if n == 0 and t == path), None
            )

        service.monitor.flag("TEST", True)
        until(
            lambda: latest("hasProblems") == b"1"
            and latest("hasUnacknowledged") == b"1"
        )
        service.monitor.ack("TEST")
        until(lambda: latest("hasUnacknowledged") == b"0")
        assert latest("hasProblems") == b"1" and latest("hasErrors") == b"1"
        service.monitor.flag("TEST", False)
        until(lambda: latest("hasProblems") == b"0")
        assert any(n == 0 and "/output/1/state/" in path for n, path, _ in events)
        assert not any(n == 1 and "/output/" in path for n, path, _ in events)
        health = bridge.node + "/health"
        original = bridge.refresh

        def failed():
            raise RuntimeError("state unavailable")

        bridge.refresh = failed
        until(
            lambda: any(
                n == 0 and path == health and p == b"error" for n, path, p in events
            )
        )
        bridge.refresh = original
        until(lambda: bridge.error is None)
        retained = []
        late = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        late.on_connect = lambda c, *args: c.subscribe(health)
        late.on_message = lambda c, u, m: retained.append((m.retain, m.payload))
        late.tls_set(ca_certs=str(tmp_path / "mqtt-ca.crt"))
        late.connect("127.0.0.1", bridge.cfg.port)
        clients.append(late)
        late.loop_start()
        until(lambda: bool(retained))
        assert retained[0] == (True, b"ok")
        clients[1].publish("/devices/player_p1/controls/stop/on", "1")
        until(lambda: service.state()["players"]["1"]["status"] == "stopped")
        assert service.state()["players"]["2"]["status"] == "playing"

        # Drop all in-memory history and change permissions while disconnected.
        bridge.close()
        obsolete = {
            topic
            for topic in bridge.owned
            if topic.startswith(("/devices/", "homeassistant/", base))
        }
        assert any(t.startswith("/devices/") for t in obsolete)
        assert any(t.startswith("homeassistant/") for t in obsolete)
        cfg = bridge.cfg.model_copy(update={"prefix": "new", "players": set()})
        bridges[0] = fresh = Bridge(service, cfg)
        fresh.start()
        until(lambda: fresh.online and fresh.last and not (fresh.owned & obsolete))
        until(
            lambda: obsolete
            <= {path for n, path, value in events if n == 0 and value == b""}
        )
        seen = set()
        check = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        check.on_connect = lambda c, *args: c.subscribe("#")
        check.on_subscribe = lambda c, *args: c.publish("sync/barrier", "1")
        check.on_message = lambda c, u, m: seen.add(m.topic)
        check.tls_set(ca_certs=str(tmp_path / "mqtt-ca.crt"))
        check.connect("127.0.0.1", cfg.port)
        clients.append(check)
        check.loop_start()
        until(lambda: "sync/barrier" in seen)
        assert fresh.node + "/health" in seen
        assert not (obsolete & seen)
        assert base + "player/1/cmd/play" in seen
    finally:
        for b in bridges:
            b.close()
        for c in clients:
            c.disconnect()
            c.loop_stop()
        for p in brokers:
            p.terminate()
            p.wait(timeout=5)
        service.db.close()
        service.monitor.db.close()


def test_retained_after_control_restart(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from threading import RLock

    cfg = Broker(
        host="localhost",
        port=1883,
        client="test6",
        username="local",
        password="test",
        tls=False,
        commands=True,
        wb=True,
        ha=True,
    )
    doc = SimpleNamespace(
        installationId="demo", players=[SimpleNamespace(id=1, name="Demo")]
    )
    state = dict(
        ready=True,
        engine="e",
        events=[],
        seq=0,
        revision=1,
        ptp="locked",
        players={"1": {"status": "playing", "position": 1.2}},
    )
    service = SimpleNamespace(
        lock=RLock(), home=tmp_path, node="test", doc=doc, state=lambda **kw: state
    )
    old = Bridge(service, cfg)
    old.client = Mock()
    old.refresh()
    obsolete = {key for key in old.last if not key.endswith("/position")}
    changed = cfg.model_copy(update={"prefix": "other", "players": set()})
    peer = Bridge(service, cfg.model_copy(update={"client": "shared"}))
    shared = next(t for t in obsolete if t.startswith("/devices/"))
    peer.owned = {shared}
    service.mqtt_bridges = [peer]
    new = Bridge(service, changed)
    new.client = Mock()

    def negative_ack(timeout):
        new.published(None, None, 7, SimpleNamespace(is_failure=True), None)

    new.client.publish.return_value.wait_for_publish.side_effect = negative_ack
    from player.ipc import Error

    with pytest.raises(Error, match="MQTT_ACK"):
        new.refresh()
    assert obsolete <= new.owned
    new.client.reset_mock()
    new.client.publish.return_value.wait_for_publish.side_effect = None
    new.refresh()
    removed = {c.args[0] for c in new.client.publish.call_args_list if c.args[1] == b""}
    assert removed == obsolete - {shared}
    assert any(t.startswith("/devices/") for t in removed)
    assert any(t.startswith("homeassistant/") for t in removed)
    other = Bridge(service, changed.model_copy(update={"port": 1884}))
    other.client = Mock()
    other.refresh()
    assert not any(c.args[1] == b"" for c in other.client.publish.call_args_list)
