"""Isolated Linux VM only. Use a clean Null output, local broker and HA container.

Provide the local Docker image local/ha:test and a loopback-only Mosquitto
listener on 1883 with the temporary user tester. Run from the project root:

    python3 -m player.tests.ha_v2 NEW_PRIVATE_DIR /path/to/runtime

Read the disposable broker password from stdin. The temporary HA config and
logs in NEW_PRIVATE_DIR are private and must never be included in artifacts.
Only the new test container is removed. Discard the VM after the run.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import wave

from common.diagnostics import Monitor
from player.control_v2 import Control
from player.model_v2 import Installation
from player.mqtt_v2 import Bridge, Broker

DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]


def exercise(folder, binary, password):
    if sorted(p.name for p in Path("/sys/class/net").iterdir()) != ["lo"]:
        raise RuntimeError("Isolated VM required")
    root = folder.resolve()
    root.mkdir(mode=0o700)
    data = root / "data"
    media = data / "media"
    media.mkdir(parents=True)
    os.environ["PLAYER_HOME"] = str(data)
    wav = root / "source.wav"
    with wave.open(str(wav), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", ""))
        output.writeframes(b"\x00\x04" * 48000)
    digest = hashlib.sha256(wav.read_bytes()).hexdigest()
    wav.rename(media / digest)
    runtime = subprocess.Popen([str(binary.resolve()), "null"], cwd=data)
    try:
        for _ in range(200):
            if (data / "runtime.sock").exists():
                break
            time.sleep(0.05)
        control = Control(data)
        control.monitor = Monitor(data)
        draft = control.draft()
        doc = draft["document"]
        doc.update(
            players=[
                dict(
                    id=1,
                    role="music",
                    name="Музыка",
                    mode="playlist",
                    loop=True,
                    inMs=0,
                    outMs=0,
                    tracks=[dict(id=1, file=digest)],
                )
            ],
            routes=[dict(player=1, output=1)],
        )
        control.db.execute(
            "INSERT INTO files VALUES(?,?,?,?)",
            (digest, "media", "source.wav", (media / digest).stat().st_size),
        )
        saved = control.save(
            control.rev, draft["version"], Installation.model_validate(doc)
        )
        control.apply(control.rev, saved["version"])
        cfg = Broker(
            host="127.0.0.1",
            port=1883,
            client="player-lab",
            username="tester",
            password=password,
            tls=False,
            commands=True,
            ha=True,
        )
        bridge = Bridge(control, cfg)
        bridge.start()
        try:
            probe(root / "config", control, password)
        finally:
            bridge.close()
            control.db.close()
    finally:
        runtime.terminate()
        runtime.wait(timeout=10)


def probe(config, control, password):
    integration = config / "custom_components/player_probe"
    integration.mkdir(parents=True)
    shutil.copyfile(
        Path(__file__).with_name("ha_v2_probe.py"), integration / "__init__.py"
    )
    (integration / "manifest.json").write_text(
        json.dumps(
            dict(
                domain="player_probe",
                name="Player probe",
                version="1.0.0",
                dependencies=["mqtt"],
            )
        )
    )
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  name: Lab\n  time_zone: UTC\n  country: DE\n"
        f"player_probe:\n  device: {control.doc.installationId}_p1\n"
    )
    (config / ".storage").mkdir()
    entry = dict(
        domain="mqtt",
        entry_id="01JPA1S19S34A4B1T0YYX8RZ9K",
        title="Local",
        source="user",
        version=1,
        minor_version=1,
        options={},
        unique_id=None,
        disabled_by=None,
        discovery_keys={},
        subentries=[],
        pref_disable_new_entities=False,
        pref_disable_polling=False,
        created_at="2026-01-01T00:00:00+00:00",
        modified_at="2026-01-01T00:00:00+00:00",
        data=dict(
            broker="127.0.0.1",
            port=1883,
            username="tester",
            password=password,
            discovery=True,
        ),
    )
    (config / ".storage/core.config_entries").write_text(
        json.dumps(
            dict(
                version=1,
                minor_version=5,
                key="core.config_entries",
                data=dict(entries=[entry]),
            )
        )
    )
    container = subprocess.check_output(
        [
            *DOCKER,
            "run",
            "-d",
            "--pull=never",
            "--network",
            "host",
            "-v",
            f"{config}:/config",
            "--entrypoint",
            "python3",
            "local/ha:test",
            "-m",
            "homeassistant",
            "--config",
            "/config",
            "--skip-pip",
        ],
        text=True,
    ).strip()
    try:
        result = config / "probe-result"
        for _ in range(360):
            if result.exists() and result.stat().st_size:
                assert result.read_text() == "PASS", result.read_text()
                state = control.state(since=0)
                assert state["players"]["1"]["status"] == "stopped"
                assert len([e for e in state["events"] if e["type"] == "applied"]) == 4
                print("PASS HA play/pause/resume/stop + states", flush=True)
                return
            time.sleep(1)
        raise TimeoutError("Home Assistant")
    finally:
        subprocess.run([*DOCKER, "stop", "-t", "10", container], check=True)
        subprocess.run([*DOCKER, "rm", container], check=True)


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), Path(sys.argv[2]), sys.stdin.readline().strip())
