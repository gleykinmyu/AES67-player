"""Exercise the installed native analyser inside a disposable Control container."""

import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import wave


def check():
    # One second of 1 kHz mono at -20 dBFS. No device or installation data.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "reference.wav"
        period = [round(3277 * math.sin(math.tau * i / 48)) for i in range(48)]
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(struct.pack("<48h", *period) * 1000)
        data = json.loads(
            subprocess.check_output([os.environ["ANALYSE"], path, "mix"], timeout=10)
        )
    if not (
        data["frames"] == 48000
        and -24 < data["lufs"] < -22
        and 0.099 < data["peak"] <= data["truePeak"] < 0.11
        and math.isfinite(data["lra"])
    ):
        raise ValueError("ANALYSER_REFERENCE")


if __name__ == "__main__":
    check()
