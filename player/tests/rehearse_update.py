"""Run two real Docker generations in a disposable loopback-only project."""

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from player import update, snapshot


def rehearse(old, new):
    if os.getuid() == 0 or old == new:
        raise ValueError("Use a non-root user and two distinct image versions")
    update.images(old)
    update.images(new)
    project = "v2check" + secrets.token_hex(6)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    source = Path("player/compose.yaml").resolve()
    with tempfile.TemporaryDirectory(dir=Path("state").resolve()) as tmp, patch.object(
        update, "PROJECT", project
    ), patch.dict(
        os.environ,
        dict(
            PLAYER_ORIGIN=origin,
            PLAYER_AGENT="0",
            PLAYER_VERSION=old,
            PLAYER_BIND="127.0.0.1",
            PLAYER_UID=str(os.getuid()),
            PLAYER_GID=str(os.getgid()),
            WINDOW_CONFIRMED="yes",
        ),
    ):
        root = Path(tmp)
        (root / "player").mkdir()
        template = source.read_text().replace(
            "${PLAYER_BIND:-127.0.0.1}:8443:8443", f"127.0.0.1:{port}:8443"
        )
        if f"127.0.0.1:{port}:8443" not in template:
            raise ValueError("BIND")
        (root / "player/compose.yaml").write_text(template)
        shutil.copy2("audioctl", root)
        (root / "audioctl").chmod(0o700)
        cwd = Path.cwd()
        os.chdir(root)
        try:
            home = update.HOME
            (home / "data/media").mkdir(parents=True)
            (home / "cert").mkdir()
            update.SETTINGS.write_text("PLAYER_VERSION=" + old + "\n")
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-newkey",
                    "rsa:2048",
                    "-x509",
                    "-nodes",
                    "-days",
                    "1",
                    "-subj",
                    "/CN=localhost",
                    "-addext",
                    "subjectAltName=IP:127.0.0.1",
                    "-out",
                    home / "cert/server.crt",
                    "-keyout",
                    home / "cert/server.key",
                ],
                stderr=subprocess.DEVNULL,
                check=True,
            )
            ids = update.image_ids(new)
            previous = update.image_ids(old)
            old_manifest = Path("old.sha256")
            old_manifest.write_text(update.image_manifest(previous[1]))
            update.compose(
                old,
                False,
                "run",
                "--rm",
                "--no-deps",
                "--entrypoint",
                "python",
                "control",
                "-B",
                "-c",
                "from common.auth import hasher;import secrets,pathlib;pathlib.Path('/data/admin.hash').write_text(hasher.hash(secrets.token_urlsafe(30)))",
            )
            update.start(old, previous, False, old_manifest)
            before = snapshot.inspect(home / "data")
            assert before["schema"] == 2
            package = Path("pkg")
            package.mkdir()
            (package / "ui2.sha256").write_text(update.image_manifest(ids[1]))
            (package / "manifest.json").write_text("{}")
            subprocess.run(
                ["docker", "save", "-o", package / "images.tar", *update.images(new)],
                check=True,
            )
            info = dict(version=new, images=ids)
            normal = update.start

            def fail_after_start(version, *args):
                normal(version, *args)
                if version == new:
                    raise ValueError("FORCED_ROLLBACK")

            # The pilot interlock applies to the installed project. This rehearsal
            # owns a random project, a fresh private data tree and a Null sink.
            with patch.object(update, "window", lambda: None):
                with patch.object(update, "start", fail_after_start):
                    try:
                        update.install(package, Path("state/update-1"), info)
                    except ValueError as exc:
                        if str(exc) != "FORCED_ROLLBACK":
                            raise
                    else:
                        raise RuntimeError("FAILURE_EXPECTED")
                assert not update.PENDING.exists()
                assert snapshot.inspect(home / "data") == before
                assert (Path("state/update-1") / "restored.json").exists()
                update.install(package, Path("state/update-2"), info)
                assert update.SETTINGS.read_text() == "PLAYER_VERSION=" + new + "\n"
                assert snapshot.inspect(home / "data") == before
                Path("state/update-2/committed.json").rename(update.PENDING)
                update.revert()
                assert update.SETTINGS.read_text() == "PLAYER_VERSION=" + old + "\n"
                assert snapshot.inspect(home / "data") == before
                print("PASS forced rollback, install, revert, API and UI")
        finally:
            try:
                update.compose(old, False, "down", "-v")
            finally:
                os.chdir(cwd)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("old")
    p.add_argument("new")
    args = p.parse_args()
    rehearse(args.old, args.new)
