"""Exercise the lock signal in an isolated container with ALSA null only."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
from player.ipc import call, Error


def exercise(wav):
    home = Path(os.environ["PLAYER_HOME"])
    assert home == Path.cwd() and not (home / "active").exists()
    stamp = home / "transport" / "ptp.lock"
    stamp.parent.mkdir()
    (home / "media").mkdir()
    h = hashlib.sha256(wav).hexdigest()
    (home / "media" / h).write_bytes(wav)
    runtime = subprocess.Popen(["/bin/runtime", "alsa:null"])
    try:
        for _ in range(200):
            try:
                call("status")
                break
            except Error:
                time.sleep(0.05)
        block = dict(kind="music", loop=True, inMs=0, tracks=[dict(id=1, file=h)])
        call(
            "apply",
            config=dict(
                schemaVersion=1, revision=1, blocks=dict(m=block, b=block), links=[]
            ),
        )

        def reject():
            assert not call("status")["ready"]
            try:
                call("command", revision=1, action="play", block="b")
            except Error as exc:
                assert "TRANSPORT" in str(exc)
            else:
                raise AssertionError("unexpected start")

        reject()
        stamp.write_text(str(int(time.time())))
        call("command", revision=1, action="play", block="m")
        for seconds in (1, 5, 30, 300):
            time.sleep(0.25)
            before = call("status")
            assert before["ready"]
            stamp.write_text("0")
            reject()
            time.sleep(seconds)
            reject()
            stamp.write_text(str(int(time.time())))
            time.sleep(0.25)
            after = call("status")
            assert after["ready"] and after["frame"] > before["frame"]
            assert after["blocks"]["m"]["status"] == "playing"
            assert after["blocks"]["b"]["status"] == "stopped"
            print("PASS", seconds, flush=True)
    finally:
        runtime.terminate()
        runtime.wait(timeout=5)


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).read_bytes())
