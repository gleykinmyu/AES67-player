from fastapi.testclient import TestClient
from player.web import create
import secrets, time


def test_admin(player, tmp_path, monkeypatch):
    p, start, name = player
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    monkeypatch.setenv("PLAYER_TOKENS", "1")
    origin = "https://localhost:8443"
    app = create(False)
    with TestClient(app, base_url=origin, headers={"origin": origin}) as c:

        def get(url):
            return c.get("/api/v1/" + url)

        def post(url, **kw):
            return c.post("/api/v1/" + url, **kw)

        assert get("state").status_code == 401
        res = post("auth/login", json=dict(password=password))
        assert res.status_code == 200, res.text
        assert post("stopAll").status_code == 403
        c.headers["x-csrf"] = res.json()["csrf"]
        assert post("stopAll", headers={"origin": "https://invalid"}).status_code == 403
        doc = get("draft").json()["document"]
        doc["scenes"] = {2: "A", 4: "B", 6: "C"}
        doc["active"] = {k: "main" for k in doc["scenes"]}
        doc["shows"]["main"].update(
            assignments={k: dict(music="m", messages="s") for k in doc["scenes"]},
            blocks={
                key: dict(name=kind, kind=kind, tracks=[dict(id=1, file=name)])
                for key, kind in [("m", "music"), ("s", "messages")]
            },
        )
        doc["shows"]["second"] = dict(name="Другое", assignments={2: {}})
        doc["routes"] = {"main": [dict(block="m", output=1), dict(block="s", output=1)]}
        for code in (200, 409):
            r = c.put("/api/v1/draft?version=0", json=doc)
            assert r.status_code == code, r.text
        r = post("apply?version=1")
        assert r.status_code == 200, r.text
        assert post("scenes/2/music/play").status_code == 200
        assert post("scenes/4/messages/1/play").status_code == 200
        assert post("scenes/4/messages/2/play").json()["code"] == "MESSAGE_NOT_FOUND"
        time.sleep(0.15)
        s = get("state").json()["scenes"]
        assert s["2"] == s["4"] == s["6"] and s["2"]["music"]["position"] > 0
        order = dict(scene=2, kind="music", action="gainDb", value=-10)
        bad = post("schedule", json=dict(orders=[order, dict(order, scene=4)]))
        assert bad.status_code == 422
        assert get("state").json()["scenes"]["2"]["music"]["gainDb"] == 0
        response = post(
            "schedule",
            json=dict(orders=[order, dict(order, kind="messages")], relative=1200),
        )
        assert response.status_code == 200, response.text
        time.sleep(0.12)
        pair = get("state").json()["scenes"]["2"]
        assert all(abs(x["gainDb"] + 10) < 0.01 for x in pair.values())
        token = post(
            "auth/tokens", json=dict(name="test", scenes=[2], control=True)
        ).json()
        header = {"authorization": "Bearer " + token["secret"]}
        assert post("scenes/2/music/stop", headers=header).status_code == 403
        assert post("scenes/4/music/stop", headers=header).status_code == 403
        assert list(c.get("/api/v1/state", headers=header).json()["scenes"]) == ["2"]
        c.delete("/api/v1/auth/tokens/" + token["id"])
        assert post("scenes/2/music/stop", headers=header).status_code == 401
        assert post("showfiles/second/activate?scene=2&version=1").status_code == 200
        assert (
            get("state").json()["scenes"]["4"]["music"]["position"]
            > s["4"]["music"]["position"]
        )
        assert post("files", files={"file": ("../bad", b"fake")}).status_code == 422
        assert (
            post(
                "files",
                files={"file": ("sound.wav", (tmp_path / "media" / name).read_bytes())},
            ).status_code
            == 200
        )
        assert get("files").json()[0]["used"] == ["main"]
        assert post(f"files/{name}/delete").status_code == 409
        assert (
            post("backup/restore?version=2", json=get("backup").json()).status_code
            == 200
        )
        assert get("diagnostics/export").content[:2] == b"PK"
        assert post("preflight").json()["verified"] is False
        data = get("packages?show=main&media=true")
        assert data.content[:2] == b"PK"
        res = post("packages?version=3", files={"file": ("show.zip", data.content)})
        assert res.json()["conflicts"] == ["SHOW"]
        import threading, player.packages
        from player.ipc import call

        entered, release = threading.Event(), threading.Event()
        original = player.packages.import_package

        def delayed(*args):
            entered.set()
            assert release.wait(10)
            return original(*args)

        monkeypatch.setattr(player.packages, "import_package", delayed)
        result = post(
            "packages?version=3&confirm=true&background=true&as_name=imported",
            files={"file": ("show.zip", data.content)},
        )
        job = result.json()["job"]
        assert entered.wait(3)
        try:
            with c.websocket_connect(
                "wss://localhost:8443/ws/v1", headers={"origin": origin}
            ) as ws:
                ws.send_json(dict(action="subscribe", channels=["player"]))
                before = call("status")
                time.sleep(0.5)
                after = call("status")
                assert (
                    after["frame"] > before["frame"]
                    and after["drops"] == before["drops"]
                )
            assert post("auth/logout").status_code == 200
            assert get("jobs").status_code == 401
        finally:
            release.set()
        c.headers["x-csrf"] = post("auth/login", json=dict(password=password)).json()[
            "csrf"
        ]
        for _ in range(100):
            entry = get("jobs").json()[job]
            if entry["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert entry["status"] == "completed" and entry["version"] == 4
        assert "imported" in get("draft").json()["document"]["shows"]
        assert "imported" not in get("installation").json()["shows"]
        assert sorted(get("files").json()[0]["used"]) == ["imported", "main"]
        assert post(f"files/{name}/rename?name=new.wav").status_code == 200
        assert get("files").json()[0]["name"] == "new.wav"
        assert post(f"files/{name}/delete").status_code == 409
        secret = secrets.token_hex(24)
        body = dict(
            credentials=dict(password="wrong"),
            config=dict(
                host="127.0.0.1", client="lab", username="test", password=secret
            ),
        )
        assert c.put("/api/v1/mqtt/lab", json=body).status_code == 403
        from player.mqtt import Bridge

        monkeypatch.setattr(Bridge, "start", lambda b: None)
        monkeypatch.setattr(Bridge, "close", lambda b: None)
        body["credentials"]["password"] = password
        res = c.put("/api/v1/mqtt/lab", json=body)
        assert res.status_code == 200 and secret not in res.text
        assert secret not in get("mqtt").text
        assert (tmp_path / "mqtt.json").is_file()
        body["config"] = None
        assert c.put("/api/v1/mqtt/lab", json=body).json() == []
        with c.websocket_connect(
            "wss://localhost:8443/ws/v1", headers={"origin": origin}
        ) as ws:
            ws.send_json(dict(action="subscribe", channels=["player"]))
            assert ws.receive_json()["revision"] == 2
            assert post("auth/logout").status_code == 200
            assert ws.receive()["type"] == "websocket.close"
        assert get("state").status_code == 401


def test_idle_socket(player, tmp_path, monkeypatch):
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    monkeypatch.setenv("PLAYER_IDLE", "1")
    origin = "https://localhost:8443"
    with TestClient(create(False), base_url=origin, headers={"origin": origin}) as c:
        assert (
            c.post("/api/v1/auth/login", json=dict(password=password)).status_code
            == 200
        )
        with c.websocket_connect(
            "wss://localhost:8443/ws/v1", headers={"origin": origin}
        ) as ws:
            ws.send_json(dict(action="subscribe", channels=["player"]))
            assert ws.receive_json()["revision"] == 0
            for _ in range(12):
                event = ws.receive()
                if event["type"] == "websocket.close":
                    break
            assert event["code"] == 4401


def test_installation_reset(player, tmp_path, monkeypatch):
    _, _, h = player
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    origin = "https://localhost:8443"
    with TestClient(
        create(False), base_url=origin + "/api/v1/", headers={"origin": origin}
    ) as c:
        login = c.post("auth/login", json=dict(password=password))
        c.headers["x-csrf"] = login.json()["csrf"]
        doc = c.get("draft").json()["document"]
        doc["shows"]["main"]["name"] = "До сброса"
        assert c.put("draft?version=0", json=doc).status_code == 200
        reset = "installation/reset?confirm=true&version=1&revision=1"
        assert c.post(reset, json=dict(password=password)).status_code == 409
        assert c.post("apply?version=1").status_code == 200
        assert c.post(reset, json=dict(password="wrong")).status_code == 403
        media = (tmp_path / "media" / h).read_bytes()
        assert c.post(reset, json=dict(password=password)).json() == dict(
            revision=2, previous=1
        )
        assert c.get("installation").json()["shows"]["main"]["name"] != "До сброса"
        assert (tmp_path / "media" / h).read_bytes() == media
        restored = c.post("revisions/1/restore?version=2").json()
        assert restored["document"] == doc
        assert c.post("apply?version=3").status_code == 200
        assert c.get("installation").json() == doc
