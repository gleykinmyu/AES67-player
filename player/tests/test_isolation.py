import os, sys, pathlib, tempfile, subprocess, time, json
from player.ipc import call
from player.model import Document
from player.service import Service


def test_backend_crash(player, tmp_path):
    p, start, h = player
    service = Service(tmp_path)
    cfg = Document.model_validate(
        dict(
            shows=dict(
                main=dict(
                    name="Show",
                    assignments={1: dict(music="m", messages="s")},
                    blocks={
                        key: dict(
                            name=key,
                            kind=kind,
                            loop=key == "m",
                            inMs=0,
                            tracks=[dict(file=h, id=1)],
                        )
                        for key, kind in [("m", "music"), ("s", "messages")]
                    },
                )
            ),
            routes=dict(
                main=[
                    dict(
                        block="m",
                        output=1,
                        trigger="MANUAL",
                        sources=["s"],
                        effect="DUCK",
                        attackMs=50,
                        holdMs=20,
                        releaseMs=60,
                    ),
                    dict(block="m", output=2),
                    dict(block="s", output=3),
                ]
            ),
        )
    )
    service.save(0, cfg)
    service.apply(1)
    code = """from player.service import Service
from pathlib import Path
import os,time
s=Service(Path(os.environ["PLAYER_HOME"]))
s.command(1,"music","play")
time.sleep(.2)
s.command(1,"messages","play")
time.sleep(.25)
print("ready",flush=True)
time.sleep(60)
"""
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline().strip() == b"ready"
        before = call("status")
        assert before["blocks"]["main:s"]["position"] > 0
    finally:
        child.kill()
        child.wait()
    time.sleep(3.2)
    new = Service(tmp_path)
    after = new.state(since=0)
    assert after["engine"] == before["engine"]
    assert (
        after["blocks"]["main:m"]["playbackId"]
        == before["blocks"]["main:m"]["playbackId"]
    )
    assert after["blocks"]["main:s"]["status"] == "stopped"
    assert not after["drops"]
    events = [e for e in after["events"] if e["type"] == "started"]
    assert len(events) == 2
    music, speech = [e["frame"] + 240 for e in events]
    assert any(e["type"] == "finished" and e["slot"] == 1 for e in after["events"])
    p.terminate()
    p.wait()
    raw = (tmp_path / "test.raw").read_bytes()

    def sample(n, ch):
        index = n * 24 + 3 * ch
        return int.from_bytes(raw[index : index + 3], "little", signed=True)

    def peak(start, c):
        return max(abs(sample(i, c)) for i in range(start, start + 480))

    assert len(raw) > 24 * (speech + 150000)
    assert not any(sample(i, 2) for i in range(music, speech))
    assert all(peak(i, 2) > 500000 for i in range(speech, speech + 144000, 480))
    assert not any(sample(i, 2) for i in range(speech + 144000, len(raw) // 24))
    assert all(peak(i, 1) > 500000 for i in range(music, speech + 149000, 480))
    assert all(
        abs(sample(i, 0) - sample(i, 1) * 0.1) < 2
        for i in range(speech, speech + 144000)
    )
    assert all(
        sample(i, 0) == sample(i, 1) for i in range(speech + 148000, speech + 149000)
    )
    assert all(
        sample(i, 1) == sample(i + 144000, 1) for i in range(music, music + 4800)
    )
