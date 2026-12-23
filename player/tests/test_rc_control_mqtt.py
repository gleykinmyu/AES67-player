"""Real MQTT 5 loopback and Runtime File. No external broker or audio output."""

import json
import secrets
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from player.mqtt_v2 import mqtt
from player.tests.test_control_v2 import seed
from player.tests.test_mqtt_v2 import until
from player.web import create


@pytest.fixture
def local_broker(player, tmp_path, monkeypatch):
    if not shutil.which("mosquitto"):
        pytest.skip("Mosquitto")
    seed(tmp_path, player[2])
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    with broker_process(tmp_path) as (port, connect):
        yield password, port, connect


@contextmanager
def broker_process(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    conf = tmp_path / f"local-{port}.conf"
    conf.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\n")
    p = subprocess.Popen(["mosquitto", "-c", conf.name], cwd=tmp_path)
    clients = []

    def client():
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        seen = {}
        c.on_connect = lambda c, *_: c.subscribe("#")
        c.on_message = lambda c, u, m: seen.update({m.topic: m.payload})
        c.on_subscribe = lambda c, *_: c.publish("sync/barrier", "1")
        c.connect("127.0.0.1", port)
        clients.append(c)
        c.loop_start()
        until(lambda: "sync/barrier" in seen)
        return c, seen

    try:
        time.sleep(0.25)
        yield port, client
    finally:
        for c in clients:
            c.disconnect()
            c.loop_stop()
        p.terminate()
        p.wait(timeout=5)


def login(app, password):
    origin = "https://localhost:8443"
    c = TestClient(app, base_url=origin, headers={"origin": origin})
    c.headers["X-CSRF"] = c.post(
        "/api/v2/auth/login", json=dict(password=password)
    ).json()["csrf"]
    return c


def config(port, client, **fields):
    return dict(
        host="127.0.0.1",
        port=port,
        client=client,
        username="demo",
        password="demo",
        tls=False,
        commands=True,
        **fields,
    )


def change(c, pw, name, config):
    result = c.put(
        "/api/v2/mqtt/" + name, json=dict(credentials=dict(password=pw), config=config)
    )
    assert result.status_code == 200, result.text


def test_two_brokers_blocked_before_stop(local_broker, tmp_path, monkeypatch):
    pw, first, connect = local_broker
    app = create()
    s = app.state.service
    with broker_process(tmp_path) as (second, other), login(app, pw) as c:
        s.state()
        clients = [connect(), other()]
        change(c, pw, "first", config(first, "first"))
        change(c, pw, "second", config(second, "second"))
        until(lambda: all(b.last for b in s.mqtt_bridges))
        waiting = threading.Barrier(3)
        lock = s.lock
        released = threading.Event()

        class Witness:
            def __enter__(self):
                if not released.is_set() and threading.current_thread().name in (
                    "paho-mqtt-client-first",
                    "paho-mqtt-client-second",
                ):
                    waiting.wait(4)
                lock.acquire()

            def __exit__(self, *args):
                lock.release()

        base = s.mqtt_bridges[0].base
        play = base + "/player/2/cmd/play"
        with monkeypatch.context() as patch, lock:
            patch.setattr(s, "lock", Witness())
            for pub, seen in clients:
                pub.publish(
                    play, '{"track":1,"requestId":"old"}', qos=1
                ).wait_for_publish(2)
            waiting.wait(4)
            ack = c.post("/api/v2/stopAll").json()
            released.set()
        event = base + "/event/rejected"
        until(lambda: all(event in seen for _, seen in clients))
        assert all(
            json.loads(seen[event]) == {"requestId": "old", "code": "STALE"}
            for _, seen in clients
        )
        state = s.state(since=0)
        assert state["stopEpoch"] == ack["stopEpoch"]
        assert not any(e["type"] == "started" for e in state["events"])
        raw = (tmp_path / "test.raw").read_bytes()
        assert raw and not any(raw[3::24] + raw[4::24] + raw[5::24])
        clients[0][0].publish(play, '{"track":1,"requestId":"fresh"}', qos=1)
        until(lambda: s.state()["players"]["2"]["status"] == "playing")
    s.db.close()
    s.monitor.db.close()


def test_pause_resume(local_broker):
    pw, port, connect = local_broker
    app = create()
    with login(app, pw) as c:
        s = app.state.service
        s.state()
        draft = s.draft()
        draft["document"]["players"][0].update(outMs=1000, inMs=100)
        result = c.put("/api/v2/draft?revision=1&version=0", json=draft["document"])
        assert result.is_success, result.text
        assert c.post("/api/v2/apply?revision=1&version=1").is_success
        pub, seen = connect()
        change(c, pw, "first", config(port, "first"))
        path = "aes67/player/v2/player/1/"
        until(lambda: path + "state/status" in seen)

        def send(action):
            pub.publish(
                path + "cmd/" + action, json.dumps(dict(requestId=action)), qos=1
            ).wait_for_publish(2)

        send("play")
        until(lambda: s.state()["players"]["1"]["position"] > 0.3)
        send("pause")
        until(lambda: any(e[1] == "V2_PAUSE" for e in s.monitor.events))
        time.sleep(0.12)
        send("resume")
        until(lambda: any(e[1] == "V2_RESUME" for e in s.monitor.events))
        time.sleep(1.2)
        state = s.state()["players"]["1"]
        assert state["status"] == "playing" and state["position"] > 1.5
    s.db.close()
    s.monitor.db.close()


def test_retire_and_restart(local_broker, monkeypatch):
    pw, port, connect = local_broker
    app = create()
    with login(app, pw) as c:
        s = app.state.service
        s.state()
        first = config(port, "first", wb=True, ha=True)
        peer = config(port, "peer", players=[1], ha=True)
        change(c, pw, "first", first)
        change(c, pw, "peer", peer)
        a, b = s.mqtt_bridges
        until(lambda: a.last and b.last)
        owned = a.owned - b.owned
        shared = a.owned & b.owned
        assert shared and any(x.startswith("homeassistant/") for x in owned)
        change(c, pw, "first", None)
        _, seen = connect()
        assert not owned.intersection(seen)
        assert shared <= seen.keys()
        assert seen[b.will] == b"online"
        previous = set(b.owned)
        change(
            c,
            pw,
            "peer",
            dict(peer, client="renamed", username="second", prefix="other", ha=False),
        )
        new = s.mqtt_bridges[0]
        until(lambda: new.last)
        _, seen = connect()
        assert not previous.intersection(seen)
        assert new.owned <= seen.keys()
        # Interrupt before the first tombstone is sent. No retry can succeed while
        # the original client cannot send and the broker never accepts a PUBACK.
        original = new.client.publish

        def drop(topic, payload, *args, **kw):
            if payload == b"":
                new.client.disconnect()
                raise RuntimeError("no acknowledgement")
            return original(topic, payload, *args, **kw)

        monkeypatch.setattr(new.client, "publish", drop)
        change(c, pw, "renamed", None)
        assert new.owned
        assert s.monitor.summary()["hasUnacknowledged"]
    s.db.close()
    s.monitor.db.close()
    restarted = create()
    with login(restarted, pw):
        s = restarted.state.service
        assert not s.mqtt_bridges
        until(
            lambda: not app.state.service.home.joinpath("mqtt-retiring.json").exists()
        )
        _, seen = connect()
        assert not new.owned.intersection(seen)
    s.db.close()
    s.monitor.db.close()


def test_shared_discovery_rebinds(local_broker):
    pw, port, connect = local_broker
    app = create()
    with login(app, pw) as c:
        s = app.state.service
        s.state()
        topic = "homeassistant/button/player_p1/play/config"
        for client in ("keep", "retire"):
            change(c, pw, client, config(port, client, prefix=client, ha=True))
            until(lambda: topic in s.mqtt_bridges[-1].last)
        _, before = connect()
        assert json.loads(before[topic])["command_topic"].startswith("retire/")
        change(c, pw, "retire", None)
        _, after = connect()
        discovery = json.loads(after[topic])
        assert discovery["command_topic"].startswith("keep/")
        assert discovery["availability_topic"] == s.mqtt_bridges[0].will
    s.db.close()
    s.monitor.db.close()
