"""Read-only host preflight and HTTPS smoke check for one installed build."""

import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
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


def import_foyer(conn, headers, path):
    # Use the normal Control upload, including analysis and content addressing.
    data = path.read_bytes()
    name = "Вечер в фойе.flac"
    boundary = secrets.token_hex(24)
    prefix = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{name}"\r\nContent-Type: audio/flac\r\n\r\n'
    ).encode()
    body = prefix + data + f"\r\n--{boundary}--\r\n".encode()
    conn.timeout = 60
    if conn.sock:
        conn.sock.settimeout(60)
    conn.request("POST", "/api/v2/files", body, headers={
        **headers, "Content-Type": f"multipart/form-data; boundary={boundary}"
    })
    response = conn.getresponse()
    raw = response.read()
    require(response.status == 200, f"Ошибка импорта FLAC, HTTP {response.status}")
    result = json.loads(raw)
    require(result["file"] == hashlib.sha256(data).hexdigest()
            and result["storage"] == "media" and result["name"] == name,
            "Не подтверждена запись трека в медиатеку")
    print("Добавлен трек «Вечер в фойе», выходы не назначены")


def check_https(url, cert, manifest, password="", demo=None):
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
                if demo is not None:
                    import_foyer(conn, headers, demo)
            finally:
                request("/api/v2/auth/logout", body={})
    finally:
        conn.close()


def smoke(url, home, manifest, password, demo=None):
    os.environ["PLAYER_HOME"] = str(home / "data")
    deadline = time.monotonic() + 60
    while True:
        try:
            first = call("status")["frame"]
            time.sleep(0.2)
            require(call("status")["frame"] > first, "Счётчик Runtime остановлен")
            check_https(url, home / "cert/server.crt", manifest, password, demo)
            return
        except (OSError, Error, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


def fc21(home, module=Path("/sys/module/MergingRavennaALSA")):
    """Check effective live settings, including a possible RR fallback."""
    require(
        (module / "version").read_text().strip() == "bondagit-2.0-fc2.1"
        and not (module / "parameters/test_gap_ms").exists()
        and (module / "parameters/transport_state").read_text().strip() == "2",
        "Требуется эксплуатационный драйвер fc2.1 с захватом PTP",
    )
    subprocess.run(
        ["systemctl", "is-enabled", "--quiet", "docker.service"],
        timeout=10,
        check=True,
    )
    engine, transport, control = json.loads(
        subprocess.check_output(
            [
                "docker",
                "inspect",
                "aes67-v1-engine-1",
                "aes67-v1-aes67-1",
                "aes67-v1-control-1",
            ],
            timeout=10,
        )
    )
    for item in (engine, transport, control):
        require(
            item["State"]["Running"]
            and item["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped",
            "Проверьте запуск и политику перезапуска контейнеров",
        )
    config = engine["Config"]
    require(
        config["Entrypoint"] == ["/bin/sh", "/ptp-only.sh"]
        and config["Cmd"] == [f"alsa:hw:{os.environ['CARD']},0"]
        and {"PLAYER_RENDER_RR=1", "PLAYER_PTP_ONLY=1"} <= set(config["Env"])
        and transport["Config"]["Entrypoint"]
        == ["python3", "-I", "-B", "/transport/ptp_only.py"],
        "Не применён профиль запуска по PTP и RR1",
    )
    os.environ["PLAYER_HOME"] = str(home / "data")
    first = call("status")
    time.sleep(0.2)
    state = call("status")
    timing = state["timing"]
    require(
        timing.get("renderRR") == 1 and timing.get("renderCpu", -1) >= 0,
        "Поток рендера не перешёл на RR1",
    )
    require(
        timing.get("renderPrefault", {}).get("errors") == 0,
        "Не выполнена подготовка памяти Runtime",
    )
    require(
        state["ready"]
        and state["ptp"] == "locked"
        and not state["fallback"]
        and not state["degraded"]
        and state["engine"] == first["engine"]
        and state["writtenFrames"] > first["writtenFrames"],
        "Нет устойчивой записи в ALSA с захватом PTP",
    )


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
            Path("music/foyer.flac") if os.getenv("PLAYER_DEMO") == "1" else None,
        )
        print("Проверены HTTPS, авторизация API, панель и продвижение Runtime")
    elif sys.argv[1] == "fc21":
        fc21(Path("state/v1"))
        print("Проверены автозапуск контейнеров, fc2.1, PTP, RR1 и запись в ALSA")
    else:
        raise SystemExit(2)
