import time, secrets, pytest
from common.auth import Auth
from types import SimpleNamespace
from fastapi import HTTPException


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
