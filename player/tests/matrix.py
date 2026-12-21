"""Exercise each native codec/rate combination and both channel counts."""

from pathlib import Path
import hashlib, subprocess, sys, json
from player.tests.formats import CODECS


def cases():
    for i, (ext, codec) in enumerate(CODECS):
        for rate in (44100, 48000, 96000):
            if (ext == "mp3" and rate > 48000) or (ext == "opus" and rate != 48000):
                continue
            for channels in (1, 2):
                yield f"f{i}-{rate}-{channels}.{ext}", codec, rate, channels


def generate(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for name, codec, rate, ch in cases():
        expr = "0.1*sin(2*PI*550*t)"
        if ch == 2:
            expr += "|0.05*sin(2*PI*550*t)"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc={expr}:s={rate}:d=2",
                "-c:a",
                codec,
                "-ar",
                str(rate),
                "-y",
                str(folder / name),
            ],
            check=True,
        )


def check(folder, analyser, decoder=None):
    for name, codec, rate, ch in cases():
        path = folder / name
        digest = hashlib.sha256(path.read_bytes()).digest()
        rows = {}
        for mode in (["mix", "left", "right", "equal"] if ch == 2 else ["mix"]):
            rows[mode] = json.loads(subprocess.check_output([analyser, path, mode]))
        mix = rows["mix"]
        error = abs(mix["frames"] - 96000)
        assert error <= (
            4096 if path.suffix == ".aac" else 256 if path.suffix == ".ogg" else 2
        ), (name, mix)
        assert -30 < mix["lufs"] < -19 and mix["truePeak"] >= mix["peak"] > 0, (
            name,
            mix,
        )
        if ch == 2:
            for key, delta in [("left", 2.5), ("right", -3.52), ("equal", 3.01)]:
                assert abs(rows[key]["lufs"] - mix["lufs"] - delta) < 0.6, (name, rows)
        if decoder:
            subprocess.run(
                [decoder, path, str(mix["frames"])],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        assert hashlib.sha256(path.read_bytes()).digest() == digest
        print("PASS", name, mix["frames"], round(mix["lufs"], 2), flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if len(sys.argv) == 2:
        generate(folder)
    else:
        check(folder, *sys.argv[2:])
