"""RC1 Control regressions using isolated File output and local command sources."""

import json
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from common.diagnostics import Monitor
from player.control_v2 import Control, Order
from player.ipc import Error, call
from player.model_v2 import Installation
from player.mqtt_v2 import Bridge, Broker
from player.tests.test_control_v2 import seed
from player.tests.test_mqtt_v2 import until
from player.web import create


def broker(client, **kwargs):
    return Broker(
        host="127.0.0.1", client=client, username="local", password="demo",
        tls=False, commands=True, **kwargs
    )


def test_stop_at_ingress(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    app = create()
    s = app.state.service
    origin = "https://localhost:8443"
    with TestClient(app, base_url=origin, headers={"origin": origin}) as c:
        c.headers["X-CSRF"] = c.post("/api/v2/auth/login", json=dict(password=password)).json()["csrf"]
        s.state()
        pending = [Bridge(s, broker(client)) for client in ("first", "second")]
        responses = []
        for b in pending:
            b.event = lambda path, payload: responses.append((path, payload))

        def send(b):
            msg = SimpleNamespace(
                topic=b.base + "/player/2/cmd/play", retain=False, dup=False,
                payload=b'{"track":1,"requestId":"speech"}',
            )
            b.receive(None, None, msg)

        gate = threading.Barrier(3)
        lock = s.lock

        class Witness:
            def __enter__(self):
                if not release.is_set() and threading.current_thread().name.startswith("blocked"):
                    gate.wait(3)
                lock.acquire()

            def __exit__(self, *args):
                lock.release()

        auth = app.state.auth.permission
        waiting = threading.Event()
        release = threading.Event()

        def delayed(*args):
            waiting.set()
            assert release.wait(5)
            return auth(*args)

        with ThreadPoolExecutor(3, thread_name_prefix="blocked") as pool:
            with monkeypatch.context() as patch:
                patch.setattr(s, "lock", Witness())
                patch.setattr(app.state.auth, "permission", delayed)
                with lock:
                    old = [pool.submit(send, b) for b in pending]
                    http = pool.submit(c.post, "/api/v2/command",
                                       json=dict(action="play", revision=1, players=[2], track=1))
                    gate.wait(3)
                    assert waiting.wait(3)
                    ack = c.post("/api/v2/stopAll").json()
                    release.set()
                for item in old:
                    item.result(4)
                result = http.result(4)
        time.sleep(.15)
        state = s.state(since=0)
        assert state["stopEpoch"] == ack["stopEpoch"]
        assert not any(e["type"] == "started" for e in state["events"]), responses
        assert state["players"]["2"]["status"] == "stopped"
        assert result.status_code == 409 and result.json()["code"] == "STALE"
        assert [p["code"] for t,p in responses if t.endswith("/rejected")] == ["STALE"] * 2
        path = tmp_path / "test.raw"
        raw = path.read_bytes()
        assert raw and not any(raw[3::24] + raw[4::24] + raw[5::24])
        send(pending[0])
        send(pending[0])
        accepted = [p["commandId"] for t,p in responses if t.endswith("/accepted")]
        assert len(accepted) == 2 and accepted[0] == accepted[1]
        until(lambda: s.state()["players"]["2"]["status"] == "playing")
        until(lambda: any(path.read_bytes()[4::24]))
    s.db.close()
    s.monitor.db.close()
