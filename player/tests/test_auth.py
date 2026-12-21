import time, secrets, pytest
from common.auth import Auth
from types import SimpleNamespace
from fastapi import HTTPException
from common.auth import Scope


def test_token_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYER_PASSWORD", secrets.token_urlsafe(20))
    monkeypatch.setenv("PLAYER_TOKENS", "1")
    auth = Auth(tmp_path)
    token = auth.issue(
        Scope(name="cue", scenes={1, 2}, networks=["192.0.2.0/24"], expires=None)
    )
    assert token["secret"] not in (tmp_path / "tokens.json").read_text()
    req = SimpleNamespace(
        headers={"authorization": "Bearer " + token["secret"]},
        client=SimpleNamespace(host="192.0.2.4"),
    )
    auth = Auth(tmp_path)
    assert auth.permission(req) == {1, 2}
    with pytest.raises(HTTPException):
        auth.permission(req, True)
    req.client.host = "198.51.100.2"
    with pytest.raises(HTTPException):
        auth.permission(req)
    auth.revoke(token["id"])
    req.client.host = "192.0.2.4"
    with pytest.raises(HTTPException):
        Auth(tmp_path).permission(req)
    token = auth.issue(Scope(name="cue", scenes={1}))
    req.headers["authorization"] = "Bearer " + token["secret"]
    auth.change(secrets.token_urlsafe(20))
    with pytest.raises(HTTPException):
        Auth(tmp_path).permission(req)


def test_reject_new_database(tmp_path):
    import sqlite3
    from player.service import Service
    from player.ipc import Error

    db = sqlite3.connect(tmp_path / "library.db")
    db.execute("PRAGMA user_version=9")
    with pytest.raises(Error, match="NEWER_SCHEMA"):
        Service(tmp_path)
    assert db.execute("pragma user_version").fetchone() == (9,)
    db.close()


def test_expiry(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYER_PASSWORD", secrets.token_urlsafe(20))
    auth = Auth(tmp_path)
    req = SimpleNamespace(method="GET", cookies={"sid": "x"})
    for field, ttl in [("start", auth.absolute), ("last", auth.idle)]:
        s = auth.sessions["x"] = dict(start=time.monotonic(), last=time.monotonic())
        last = s["last"]
        for i in range(30):
            auth.session(req)
        assert last == s["last"]
        s[field] -= ttl + 1
        with pytest.raises(HTTPException) as exc:
            auth.session(req)
        assert exc.value.status_code == 401 and not auth.valid("x")
