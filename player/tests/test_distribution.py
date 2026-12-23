"""Verify Control imports from the shipped files in a clean interpreter."""

import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys


def test_control_files(tmp_path):
    root = Path(__file__).resolve().parents[2]
    docker = (root / "player/Dockerfile").read_text().replace("\\\n", " ")
    for line in docker.split(" AS control\n")[1].splitlines():
        if not line.startswith(("COPY player/", "COPY common/")):
            continue
        for path in line.split()[1:-1]:
            if path.endswith(".py"):
                out = tmp_path / path
                out.parent.mkdir(exist_ok=True)
                shutil.copyfile(root / path, out)
    shutil.copytree(root / "common/ui2", tmp_path / "common/ui2")
    (tmp_path / "data").mkdir()
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import sys
sys.path.insert(0, '.')
from player import web, upgrade_data, soak, mqtt_v2
from importlib.util import find_spec
for name in ('player.service','player.mqtt','player.packages','common.host_agent'):
    assert find_spec(name) is None, name
app = web.create()
paths = app.openapi()['paths']
assert '/api/v2/state' in paths and not any('/api/v1' in x for x in paths)
""",
        ],
        cwd=tmp_path,
        env=dict(os.environ, PLAYER_V2="0", PLAYER_HOME="data",
                 PLAYER_PASSWORD=secrets.token_urlsafe(24)),
        check=True,
    )
