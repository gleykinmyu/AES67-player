"""Generate independent media fixtures using the host FFmpeg CLI."""

from pathlib import Path
import subprocess, json, sys


def generate(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for i, (ext, codec) in enumerate(
        [
            ("wav", "pcm_s16le"),
            ("wav", "pcm_s24le"),
            ("wav", "pcm_s32le"),
            ("wav", "pcm_f32le"),
            ("mp3", "libmp3lame"),
            ("flac", "flac"),
            ("m4a", "aac"),
            ("ogg", "libvorbis"),
            ("opus", "libopus"),
            ("aiff", "pcm_s16be"),
            ("aac", "aac"),
        ]
    ):
        name = f"{i}.{ext}"
        rate = 48000 if ext in ("mp3", "opus") else [44100, 48000, 96000][i % 3]
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=f=550:duration=3:sample_rate={rate}",
                "-ac",
                str(i % 2 + 1),
                "-c:a",
                codec,
                "-y",
                str(folder / name),
            ],
            check=True,
        )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    generate(folder)
    if len(sys.argv) > 2:
        for f in folder.iterdir():
            data = json.loads(subprocess.check_output([sys.argv[2], str(f), "mix"]))
            print(f.name, data)
            assert (
                data["peak"] > 0
                and data["truePeak"] >= data["peak"]
                and data["lufs"] < 0
            )
            if f.suffix == ".aac":
                assert abs(data["frames"] - 144000) < 4096
            else:
                assert data["frames"] == 144000
