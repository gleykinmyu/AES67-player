from pathlib import Path
import pytest, os, socket, subprocess, time, secrets, hashlib
from player.ipc import call, Error


@pytest.fixture
def player(tmp_path, monkeypatch, request):
    binary = Path(
        os.environ.get(
            "RUNTIME", "state/build/runtime" + (".exe" if os.name == "nt" else "")
        )
    ).resolve()
    monkeypatch.setenv("PLAYER_HOME", str(tmp_path))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        monkeypatch.setenv("PLAYER_PORT", str(s.getsockname()[1]))
    monkeypatch.setenv("PLAYER_KEY", secrets.token_hex(24))
    (tmp_path / "media").mkdir()
    wav = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=733:duration=3",
            "-ac",
            "2",
            "-f",
            "wav",
            "-",
        ]
    )
    name = hashlib.sha256(wav).hexdigest()
    (tmp_path / "media" / name).write_bytes(wav)
    children = []

    def start():
        sink = getattr(request, "param", "file:test.raw")
        assert sink in ("null", "file:test.raw")
        p = subprocess.Popen([str(binary), sink], cwd=tmp_path)
        children.append(p)
        for _ in range(200):
            if p.poll() is not None:
                raise AssertionError(f"Runtime exited at startup: {p.returncode}")
            try:
                call("status")
                return p
            except Error:
                time.sleep(0.02)
        raise AssertionError("startup")

    try:
        yield start(), start, name
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=5)
