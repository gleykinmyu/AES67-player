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
            conf.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\n")
            brokers.append(subprocess.Popen(["mosquitto", "-c", str(conf)]))
            time.sleep(0.2)
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
            client.on_connect = lambda c, u, f, r, p: c.subscribe("#")
            client.on_message = lambda c, u, m, n=i: events.append(
                (n, m.topic, m.payload)
            )
            client.connect("127.0.0.1", port)
            client.loop_start()
            clients.append(client)
            cfg = Broker(
                host="127.0.0.1",
                port=port,
                client=f"bridge{i}",
                username="local",
                password="test",
                tls=False,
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
        clients[0].publish(base + "group/1/cmd/play", "1").wait_for_publish(2)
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
        clients[1].publish("/devices/player_p1/controls/stop/on", "1")
        until(lambda: service.state()["players"]["1"]["status"] == "stopped")
        assert service.state()["players"]["2"]["status"] == "playing"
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
