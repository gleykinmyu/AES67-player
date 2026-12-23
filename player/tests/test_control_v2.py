import copy
import secrets
import time

from fastapi.testclient import TestClient

from player.model import Document
from player.service import Service
from player.store_v2 import migrate
from player.web import create


def seed(root, digest):
    service = Service(root)
    doc = Document.model_validate(
        dict(
            scenes={1: "Зал", 2: "Улица"},
            active={1: "main", 2: "main"},
            shows=dict(
                main=dict(
                    name="Демо",
                    blocks=dict(
                        a=dict(
                            name="Музыка",
                            kind="music",
                            tracks=[dict(id=22, file=digest)],
                            loop=True,
                            inMs=0,
                            outMs=0,
                        ),
                        b=dict(
                            name="Звонки",
                            kind="messages",
                            tracks=[dict(id=1, file=digest)],
                            inMs=0,
                            outMs=0,
                        ),
                    ),
                    assignments={1: dict(music="a", messages="b"), 2: dict(music="a")},
                )
            ),
            routes=dict(main=[dict(block="a", output=1), dict(block="b", output=2)]),
        )
    )
    service.db.execute("UPDATE revisions SET body=?,id=1", (doc.model_dump_json(),))
    service.db.execute("UPDATE draft SET body=?", (doc.model_dump_json(),))
    service.db.execute(
        "INSERT INTO files VALUES(?,?,?,?)",
        (digest, "media", "Demo.wav", (root / "media" / digest).stat().st_size),
    )
    migrate(service.db, 1, 0)
    service.db.close()


def test_control(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    monkeypatch.setenv("PLAYER_TOKENS", "1")
    origin = "https://localhost:8443"
    app = create(True)
    with TestClient(app, base_url=origin, headers={"origin": origin}) as c:

        def post(path, data=None, headers=None):
            return c.post("/api/v2/" + path, json=data, headers=headers)

        def get(path):
            return c.get("/api/v2/" + path).json()

        assert c.get("/api/v1/state").status_code == 404
        assert c.get("/api/v2/state").status_code == 401
        login = post("auth/login", dict(password=password))
        assert post("stopAll").status_code == 403
        c.headers["X-CSRF"] = login.json()["csrf"]
        assert get("state")["revision"] == 1
        assert len(get("files")[0]["used"]) == 2
        grant = post("auth/tokens", dict(players=[1], name="Desk", control=True)).json()
        auth = {"authorization": "Bearer " + grant["secret"]}
        order = dict(action="play", groups=[1, 2], revision=1)
        assert post("command", order, auth).status_code == 403
        assert set(c.get("/api/v2/state", headers=auth).json()["players"]) == {"1"}
        assert post("command", dict(order, groups=[2]), auth).status_code == 200
        repeated = {"Idempotency-Key": "both"}
        result = post("command", order, repeated).json()
        assert result["players"] == [1, 2]
        assert post("command", order, repeated).json() == result
        with c.websocket_connect(
            "wss://localhost:8443/ws/v2", headers={"origin": origin}
        ) as ws:
            ws.send_json(dict(action="subscribe", channels=["meters"]))
            assert ws.receive_json()["players"]["1"]["status"] == "playing"
        assert post("stopAll").is_success
        time.sleep(0.1)
        doc = get("draft")["document"]
        doc["messages"].append(dict(id=2, name="Резерв"))
        doc["players"][0]["protected"] = True
        doc["groups"].append(dict(id=3, name="Общие", players=[1, 2]))
        assert c.put("/api/v2/draft?revision=1&version=0", json=doc).is_success
        assert post("apply?revision=1&version=1").is_success
        for track, code in [(2, "MESSAGE_NOT_ASSIGNED"), (3, "MESSAGE_NOT_FOUND")]:
            r = post("command", dict(action="play", players=[2], track=track, revision=2))
            assert r.status_code == 422 and r.json()["code"] == code
        assert post("command", order).status_code == 409
        assert post("apply?revision=1&version=1").status_code == 409
        shared = post("shows/export", dict(groups=[1, 2], intersection=True)).json()
        assert [p["id"] for p in shared["players"]] == [1]
        show = post("shows/export", dict(groups=[1, 2])).json()
        for slot in show["players"]:
            assert "protected" not in slot
            slot["gainDb"] = -6

        def preview():
            res = post("shows/preview", show).json()
            assert [r["reason"] for r in res["rows"]] == ["protected", None]
            return res["ticket"]

        assert (
            post("shows/recall", dict(players=[1, 2], ticket=preview())).status_code
            == 409
        )
        ticket = preview()
        assert post("command", dict(revision=2, action="play", players=[2])).is_success
        time.sleep(0.1)
        assert post("shows/recall", dict(players=[2], ticket=ticket)).status_code == 409
        assert get("draft")["origins"] == {}
        assert post("shows/recall", dict(players=[2], ticket=preview(), sourceName="Проект.json")).is_success
        assert get("draft")["origins"] == {
            "2": {"name": "Проект.json", "revision": 3, "modified": False}
        }
        assert get("draft")["active"] == get("installation")
        assert get("state")["revision"] == 3
        assert [p["gainDb"] for p in get("installation")["players"]] == [0, -6]
        missing = copy.deepcopy(show)
        missing["players"][1]["tracks"][0]["file"] = "c" * 64
        assert post("shows/preview", missing).json()["rows"][1]["reason"] == "media"
        assert post(
            "command", dict(action="gainDb", value=-3, revision=3, output=1)
        ).is_success
        assert post(
            "command", dict(action="mute", value=True, revision=3, players=[1])
        ).is_success
        assert post("stopAll").is_success


def test_host_access_and_ambient_cookie(tmp_path, monkeypatch):
    from unittest.mock import Mock

    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_HOME", str(tmp_path))
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    monkeypatch.setenv("PLAYER_TOKENS", "1")
    mock = Mock(return_value={"ok": True})
    monkeypatch.setattr("player.web.agent", mock)
    origin = "https://localhost:8443"
    app = create()
    with TestClient(app, base_url=origin, headers={"origin": origin}) as c:
        creds = dict(password=password)
        login = c.post("/api/v2/auth/login", json=creds)
        c.headers["X-CSRF"] = login.json()["csrf"]
        url = "/api/v2/device/action?action=reboot&confirm=true"
        bearer = {"authorization": "Bearer example"}
        assert c.post("/api/v2/stopAll", headers=bearer).status_code == 403
        assert c.post(url, headers=bearer, json=creds).status_code == 403
        assert c.post(url, json={"password": "wrong"}).status_code == 403
        assert c.post(url.replace("true", "false"), json=creds).status_code == 403
        assert c.post(url.replace("reboot", "other"), json=creds).status_code == 422
        mock.assert_not_called()
        assert c.post(url, json=creds).is_success
        mock.assert_called_once_with("action", action="reboot")
        r = c.post("/api/v2/network/stage", json=dict(profile={}, credentials=creds))
        assert r.headers["connection"] == "close"
        mock.assert_called_with("stage", profile={}, peer="testclient", port=50000)
        assert c.post("/api/v2/network/confirm?name=abc").is_success
        mock.assert_called_with("confirm", name="abc", peer="testclient", port=50000)
        assert c.post("/api/v2/network/rollback?name=abc").is_success
        mock.assert_called_with("rollback", name="abc")
        monkeypatch.setenv("PLAYER_DEMO", "1")
        mock.reset_mock()
        assert c.post(url, json=creds).status_code == 403
        assert c.get("/api/v2/device").status_code == 403
        mock.assert_not_called()


def test_restore_active_after_deletion(player, tmp_path, monkeypatch):
    seed(tmp_path, player[2])
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    origin = "https://localhost:8443"
    app = create()
    with TestClient(app, base_url=origin, headers={"origin": origin}) as c:
        c.headers["X-CSRF"] = c.post(
            "/api/v2/auth/login", json={"password": password}
        ).json()["csrf"]
        export = c.get("/api/v2/backup").json()
        cleared = dict(export, players=[], routes=[], groups=[], messages=[])
        assert c.put("/api/v2/draft?revision=1&version=0", json=cleared).is_success
        url = "/api/v2/backup/restore?revision=1&version=1"
        assert c.post(url, json=dict(export, schemaVersion=1)).status_code == 422
        assert c.post(url, json=dict(export, installationId="other")).status_code == 409
        missing = copy.deepcopy(export)
        missing["players"][0]["tracks"][0]["file"] = "f" * 64
        assert c.post(url, json=missing).status_code == 422
        assert c.get("/api/v2/draft").json()["document"] == cleared
        assert c.post(url, json=export).json()["document"] == export
        assert c.post(url, json=export).status_code == 409
        assert c.get("/api/v2/state").json()["revision"] == 1
