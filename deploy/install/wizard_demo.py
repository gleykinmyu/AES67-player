"""Configure a single demo route on a new v2 installation via its HTTPS API."""

import hashlib
import http.client
import json
from pathlib import Path
import ssl
from urllib.parse import urlsplit

from deploy.install.verify import require


def _configure(request, channel, autoplay, digest):
    draft = request("GET", "draft")
    doc = draft["document"]
    outputs = [
        dict(name=f"CH{i}", gainDb=0, mute=False, bypass=False, ceiling=-1)
        for i in range(1, 9)
    ]
    require(
        draft["activeRevision"] == 1
        and draft["version"] == 0
        and draft["active"] == doc
        and doc["schemaVersion"] == 2
        and doc["outputs"] == outputs
        and all(doc[k] == [] for k in ("players", "routes", "groups", "messages"))
        and draft["nextId"]["players"] == 1,
        "Настройка демо доступна только в новой пустой конфигурации",
    )
    files = request("GET", "files")
    require(
        len(files) == 1
        and files[0]["file"] == digest
        and files[0]["storage"] == "media"
        and files[0]["name"] == "Вечер в фойе.flac"
        and not files[0]["folder"]
        and not files[0]["used"]
        and request("GET", "folders") == [""],
        "В медиатеке должен быть только исходный трек «Вечер в фойе»",
    )
    player = dict(
        id=1,
        name="Вечер в фойе",
        role="music",
        mode="playlist",
        loop=True,
        tracks=[dict(id=1, file=digest, storage="media")],
        gainDb=-30,
        startup="always" if autoplay else "stop",
    )
    doc = dict(doc, players=[player], routes=[dict(player=1, output=channel)])
    saved = request("PUT", "draft?revision=1&version=0", doc)
    require(saved["version"] == 1, "Не подтверждена версия черновика демо")
    result = request("POST", "apply?revision=1&version=1")
    require(
        result["activeRevision"] == 2 and result["active"] == saved["document"],
        "Не подтверждено применение демо",
    )
    return result["activeRevision"]


def configure_demo(url, cert, password, channel, autoplay):
    require(type(channel) is int and 1 <= channel <= 8, "Укажите выход 1–8")
    require(type(autoplay) is bool, "Укажите режим запуска демо")
    target = urlsplit(url)
    require(target.scheme == "https" and target.hostname, "Нужен HTTPS-адрес панели")
    with Path("music/foyer.flac").open("rb") as track:
        digest = hashlib.file_digest(track, "sha256").hexdigest()
    conn = http.client.HTTPSConnection(
        target.hostname,
        target.port,
        context=ssl.create_default_context(cafile=cert),
        timeout=90,
    )
    headers = {"Origin": url, "Content-Type": "application/json"}

    def request(method, path, body=None):
        payload = None if body is None else json.dumps(body)
        conn.request(method, "/api/v2/" + path, payload, headers)
        response = conn.getresponse()
        data = response.read()
        require(
            response.status == 200, f"Настройка демо, {path}, HTTP {response.status}"
        )
        if path == "auth/login":
            headers["Cookie"] = response.getheader("Set-Cookie").split(";", 1)[0]
        return json.loads(data) if data else None

    try:
        login = request("POST", "auth/login", {"password": password})
        headers["X-CSRF"] = login["csrf"]
        try:
            return _configure(request, channel, autoplay, digest)
        finally:
            request("POST", "auth/logout", {})
    finally:
        conn.close()
