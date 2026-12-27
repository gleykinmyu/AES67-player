"""Exercise the installer against real loopback TLS and an isolated data root."""

from pathlib import Path
import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import sys

import pytest

from deploy.install.verify import assets, check_https, origin, smoke
from deploy.install.live import prepare


def test_transport_is_explicit_and_idempotent(tmp_path):
    with pytest.raises(ValueError):
        prepare(tmp_path, "192.0.2.1", "test")
    assert not list(tmp_path.iterdir())
    prepare(tmp_path, "239.254.1.5", "test")
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    prepare(tmp_path, "239.254.1.5", "test")
    with pytest.raises(ValueError):
        prepare(tmp_path, "239.254.1.6", "test")
    assert before == {path: path.read_bytes() for path in tmp_path.iterdir()}


def test_management_binding():
    assert origin("https://localhost:8443", "127.0.0.1") == "localhost"
    assert origin("https://192.0.2.1:8443", "192.0.2.1") == "192.0.2.1"
    for url, bind in [
        ("http://192.0.2.1:8443", "192.0.2.1"),
        ("https://localhost:8443", "192.0.2.1"),
        ("https://0.0.0.0:8443", "0.0.0.0"),
        ("https://192.0.2.1:8443/path", "192.0.2.1"),
    ]:
        with pytest.raises(ValueError):
            origin(url, bind)


def test_manifest_rejects_escape(tmp_path):
    manifest = tmp_path / "ui.sha"
    manifest.write_text("a" * 64 + "  common/ui2/../host_agent.py\n")
    with pytest.raises(ValueError):
        assets(manifest)


def test_install_tls(tmp_path, monkeypatch, player):
    password = secrets.token_urlsafe(24)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"https://127.0.0.1:{port}"
    home = tmp_path / "install"
    (home / "cert").mkdir(parents=True)
    key = home / "cert/server.key"
    cert = home / "cert/server.crt"
    openssl = shutil.which("openssl") or "C:/Program Files/Git/mingw64/bin/openssl.exe"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            key,
            "-out",
            cert,
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    monkeypatch.setenv("PLAYER_ORIGIN", url)
    monkeypatch.setenv("PLAYER_PASSWORD", password)
    monkeypatch.setenv("PLAYER_AGENT", "0")
    monkeypatch.setenv("PLAYER_V2", "1")
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "player.web:create",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ssl-keyfile",
            key,
            "--ssl-certfile",
            cert,
            "--no-access-log",
        ]
    )
    try:
        manifest = Path("player/ui2.sha256")
        # On Windows the IPC endpoint uses the test port instead of a Unix socket.
        if os.name != "nt":
            (home / "data").symlink_to(tmp_path, target_is_directory=True)
        smoke(url, home, manifest, password)
        demo = tmp_path / "demo.flac"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
             "anullsrc=r=48000:cl=mono", "-t", "1", str(demo)],
            check=True,
        )
        check_https(url, cert, manifest, password, demo)
        media = tmp_path / "media" / hashlib.sha256(demo.read_bytes()).hexdigest()
        assert media.read_bytes() == demo.read_bytes()
        check_https(url, cert, manifest)
        with pytest.raises(ValueError, match="401"):
            check_https(url, cert, manifest, "incorrect")
        bad = home / "bad.sha256"
        bad.write_text("0" * 64 + manifest.read_text()[64:])
        with pytest.raises(ValueError, match="index.html"):
            check_https(url, cert, bad)
    finally:
        server.terminate()
        server.wait(timeout=10)
