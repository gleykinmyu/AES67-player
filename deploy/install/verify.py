"""Read-only host preflight and HTTPS smoke check for one installed build."""

import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

from player.ipc import Error, call


def require(condition, message):
    if not condition:
        raise ValueError(message)


def origin(url, bind):
    parsed = urlsplit(url)
    address = ipaddress.IPv4Address(bind)
    require(
        parsed.scheme == "https"
        and parsed.port == 8443
        and parsed.hostname
        and url == f"https://{parsed.hostname}:8443"
        and (
            parsed.hostname == bind
            or (parsed.hostname == "localhost" and address.is_loopback)
        )
        and not address.is_unspecified
        and not address.is_multicast,
        "Для первичной установки укажите конкретный IPv4 и соответствующий HTTPS Origin на порту 8443",
    )
    return parsed.hostname


def assets(manifest):
    names = {}
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  common/ui2/([A-Za-z0-9_.-]+)", line)
        require(match and match[2] not in names, "Ошибка манифеста панели")
        names[match[2]] = match[1]
    require("index.html" in names and "panel.js" in names, "Неполный манифест панели")
    return names


def check_https(url, cert, manifest, password=""):
    target = urlsplit(url)
    ctx = ssl.create_default_context(cafile=cert)
    conn = http.client.HTTPSConnection(
        target.hostname, target.port, context=ctx, timeout=4
    )
    headers = {"Origin": url, "Content-Type": "application/json"}

    def request(path, status=200, body=None):
        conn.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            headers=headers,
        )
        response = conn.getresponse()
        data = response.read()
        require(
            response.status == status, f"HTTP {response.status} при проверке {path}"
        )
        return data, response

    try:
        request("/api/v2/state", 401)
        for name, expected in assets(manifest).items():
            data, _ = request("/" if name == "index.html" else "/" + name)
            require(hashlib.sha256(data).hexdigest() == expected, "Различается " + name)
        if password:
            body, response = request("/api/v2/auth/login", body={"password": password})
            headers["Cookie"] = response.getheader("Set-Cookie").split(";", 1)[0]
            headers["X-CSRF"] = json.loads(body)["csrf"]
            try:
                request("/api/v2/state")
                if os.getenv("PLAYER_AGENT") == "1":
                    body, _ = request("/api/v2/device")
                    require(
                        json.loads(body)["version"] == 1,
                        "Несовместимая версия Host Agent",
                    )
            finally:
                request("/api/v2/auth/logout", body={})
    finally:
        conn.close()


def smoke(url, home, manifest, password):
    os.environ["PLAYER_HOME"] = str(home / "data")
    deadline = time.monotonic() + 60
    while True:
        try:
            first = call("status")["frame"]
            time.sleep(0.2)
            require(call("status")["frame"] > first, "Счётчик Runtime остановлен")
            check_https(url, home / "cert/server.crt", manifest, password)
            return
        except (OSError, Error, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


if __name__ == "__main__":
    url = os.environ["PLAYER_ORIGIN"]
    bind = os.environ["PLAYER_BIND"]
    origin(url, bind)
    if sys.argv[1] == "preflight":
        with socket.socket() as test:
            test.bind((bind, 8443))
    elif sys.argv[1] == "smoke":
        smoke(
            url,
            Path("state/v1"),
            Path(sys.argv[2] if len(sys.argv) > 2 else "player/ui2.sha256"),
            sys.stdin.readline().strip(),
        )
        print("Проверены HTTPS, авторизация API, панель и продвижение Runtime")
    else:
        raise SystemExit(2)
