"""Exercise the demo wizard against v2 Control and a silent Runtime."""

import hashlib
import secrets
import subprocess
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from deploy.install import wizard_demo as wizard
from player.web import create


@pytest.mark.parametrize("player", ["null"], indirect=True)
@pytest.mark.parametrize("autoplay,channel", [(False, 1), (True, 8)])
def test_configure_demo(player, tmp_path, monkeypatch, autoplay, channel):
    origin = "https://localhost:8443"
    password = secrets.token_hex(16)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    with TestClient(create(True), base_url=origin, headers={"Origin": origin}) as api:
        conn = Mock()

        def send(method, path, payload, headers):
            response = api.request(method, path, content=payload, headers=headers)
            conn.getresponse.return_value = Mock(
                status=response.status_code,
                read=lambda: response.content,
                getheader=response.headers.get,
            )

        conn.request.side_effect = send
        monkeypatch.setattr(wizard.http.client, "HTTPSConnection", lambda *a, **k: conn)
        monkeypatch.setattr(wizard.ssl, "create_default_context", lambda **k: None)
        monkeypatch.chdir(tmp_path)
        track = tmp_path / "music/foyer.flac"
        track.parent.mkdir()
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-i",
                tmp_path / "media" / player[2],
                "-ac",
                "1",
                "-ar",
                "48000",
                track,
            ],
            check=True,
        )
        original = track.read_bytes()

        def configure():
            return wizard.configure_demo(
                origin, tmp_path / "test.crt", password, channel, autoplay
            )

        with pytest.raises(ValueError, match="медиатеке"):
            configure()
        # The fixture supplies a short generated tone, never an actual output.
        login = api.post("/api/v2/auth/login", json={"password": password})
        auth = {"X-CSRF": login.json()["csrf"]}
        upload = api.post(
            "/api/v2/files",
            headers=auth,
            files={"file": ("Вечер в фойе.flac", track.read_bytes(), "audio/flac")},
        )
        assert upload.status_code == 200
        track.write_bytes(b"wrong file")
        with pytest.raises(ValueError, match="медиатеке"):
            configure()
        track.write_bytes(original)
        assert not any(c.args[0] == "PUT" for c in conn.request.call_args_list)
        assert configure() == 2
        with pytest.raises(ValueError, match="пустой"):
            configure()
        assert all("/command" not in c.args[1] for c in conn.request.call_args_list)
        api.post("/api/v2/auth/login", json={"password": password})
        draft = api.get("/api/v2/draft").json()
        assert draft["activeRevision"] == 2
        (item,) = draft["active"]["players"]
        (route,) = draft["active"]["routes"]
        assert (route["player"], route["output"]) == (item["id"], channel)
        assert item["startup"] == ("always" if autoplay else "stop")
        assert item["loop"] and item["gainDb"] == -30
        assert item["tracks"][0]["file"] == hashlib.sha256(original).hexdigest()
        assert api.get("/api/v2/state").json()["players"]["1"]["status"] == "stopped"


@pytest.mark.parametrize(
    "channel,autoplay", [(0, True), (9, False), (True, False), (2, 1)]
)
def test_invalid_demo_arguments(channel, autoplay):
    with pytest.raises(ValueError):
        wizard.configure_demo("https://localhost", None, "", channel, autoplay)
