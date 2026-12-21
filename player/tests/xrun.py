"""Run only in a disposable Linux guest with snd-aloop and no other cards."""

import os, sys, time, signal, subprocess, tempfile, hashlib
from pathlib import Path
from player.ipc import call


def main():
    cards = list(Path("/proc/asound").glob("card[0-9]*/id"))
    if (
        len(cards) != 1
        or cards[0].read_text().strip() != "Loopback"
        or cards[0].parent.name != "card0"
    ):
        sys.exit("Нужен отдельный стенд только с картой Loopback")
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        d = Path(folder)
        os.environ["PLAYER_HOME"] = folder
        (d / "media").mkdir()
        (d / "transport").mkdir()
        wav = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=5",
                "-f",
                "wav",
                "-",
            ]
        )
        h = hashlib.sha256(wav).hexdigest()
        (d / "media" / h).write_bytes(wav)
        p = subprocess.Popen([binary, "alsa:hw:0,0"], cwd=d)
        try:
            for _ in range(200):
                if (d / "runtime.sock").exists():
                    break
                time.sleep(0.05)
            blocks = {
                k: dict(kind=k, tracks=[dict(id=1, file=h)])
                for k in ("messages", "music")
            }
            call(
                "apply",
                config=dict(
                    schemaVersion=1,
                    revision=1,
                    blocks=blocks,
                    links=[dict(block=k, output=i + 1) for i, k in enumerate(blocks)],
                ),
            )
            (d / "transport/ptp.lock").write_text(str(int(time.time())))
            for k in blocks:
                call("command", revision=1, block=k, action="play", message=1)
            time.sleep(0.5)
            before = call("status")
            assert all(b["status"] == "playing" for b in before["blocks"].values())
            p.send_signal(signal.SIGSTOP)
            time.sleep(0.25)
            p.send_signal(signal.SIGCONT)
            time.sleep(0.5)
            after = call("status", since=before["seq"])
            assert after["xruns"] > before["xruns"] and after["ready"]
            assert after["blocks"]["music"]["status"] == "playing"
            assert after["blocks"]["messages"]["status"] == "stopped"
            assert any(e["type"] == "interrupted" for e in after["events"])
            print(
                "PASS",
                after["xruns"],
                (cards[0].parent / "pcm0p/sub0/status").read_text(),
            )
        finally:
            p.send_signal(signal.SIGCONT)
            p.terminate()
            p.wait(timeout=5)


if __name__ == "__main__":
    main()
