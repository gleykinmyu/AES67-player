"""Generate long synthetic markers and compare seeks with full FFmpeg decoding."""

import struct
import subprocess
import wave
from pathlib import Path
import sys


def check(binary):
    with wave.open("long.wav", "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", ""))
        for minute in range(120):
            f.writeframesraw(struct.pack("<h", (minute + 1) * 128) * (60 * 48000))
    for ext in ("wav", "flac", "mp3", "m4a"):
        path = "long." + ext
        if ext != "wav":
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-n", "-i", "long.wav", path],
                check=True,
            )
        verify(binary, path)


def verify(binary, path):
    with subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-i", path, "-f", "f32le", "-"],
        stdout=subprocess.PIPE,
    ) as p:
        with open(path + ".ref", "w") as f:
            for _ in range(120):
                block = p.stdout.read(48000 * 60 * 4)
                print(struct.unpack_from("<f", block, 12000 * 4)[0], file=f)
        p.stdout.read()
        assert p.wait() == 0
    subprocess.run([binary, path, "long", path + ".ref"], check=True)


if __name__ == "__main__":
    import tempfile, os

    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        check(binary)
