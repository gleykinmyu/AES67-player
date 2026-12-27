"""Export tracked installation files and a verified Docker save for Pi 5."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = "aes67-player"
PATHS = [
    ".dockerignore", "audioctl", "install.sh", "Dockerfile", "CMakeLists.txt",
    "common", "player", "deploy", "config/daemon.conf", "music/foyer.c",
    "experiments/eight/config/status8.json", "scripts/ravenna-boot.sh",
    "docs/install-v2.md", "docs/host.md", "docs/qualification.md",
    "tools", "lab/patches/81-aes67-fc21.conf", "lab/patches/fc21-boot.sh",
    "lab/patches/build-holdover.sh", "lab/patches/frame-clock.patch",
    "lab/patches/holdover.patch", "lab/patches/pcm-clear.patch",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", *args])


def inspect_images(path):
    blobs, configs, manifest = set(), {}, None
    with tarfile.open(path, "r|gz") as archive:
        for entry in archive:
            if entry.name == "manifest.json":
                require(manifest is None, "duplicate manifest")
                manifest = json.load(archive.extractfile(entry))
            elif entry.isfile() and entry.name.startswith("blobs/sha256/"):
                f = archive.extractfile(entry)
                if entry.size < 1048576:
                    data = f.read()
                    digest = hashlib.sha256(data).hexdigest()
                    if data.startswith(b"{"):
                        configs[entry.name] = json.loads(data)
                else:
                    digest = hashlib.file_digest(f, "sha256").hexdigest()
                require(entry.name == "blobs/sha256/" + digest, "invalid Docker blob")
                blobs.add(entry.name)
    require(manifest and len(manifest) == 3, "expected three images")
    images = {}
    for row in manifest:
        name, = row["RepoTags"]
        config = configs[row["Config"]]
        require((config["os"], config["architecture"]) == ("linux", "arm64"), name)
        require(row["Layers"] and set(row["Layers"]) <= blobs, "missing layers")
        images[name] = "sha256:" + row["Config"].split("/")[-1]
    tag, = [n.split(":")[1] for n in images if n.startswith("local/player-runtime:")]
    require(re.fullmatch(r"v2-fc21-[0-9a-f]{7,40}", tag), "tag")
    names = ("local/player-runtime:" + tag, "local/player-control:" + tag,
             "local/aes67:kit-28ad64f")
    return tag, [images[n] for n in names]


def build(assets, output, revision="HEAD"):
    rev = git("rev-parse", revision + "^{commit}").decode().strip()
    tag, ids = inspect_images(assets / "images.tar.gz")
    # Host-only changes may follow the image build. Never package stale images.
    base = tag.split("-")[-1]
    subprocess.run(["git", "diff", "--exit-code", "--quiet", base, rev, "--",
                    "common", "player", "CMakeLists.txt", ":(exclude)player/tests",
                    ":(exclude)player/update.py"], check=True)
    tracked = git("ls-tree", "-r", "-z", rev, "--", *PATHS).split(b"\0")
    checks = []
    with output.open("xb") as raw, gzip.GzipFile(
        filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=1
    ) as stream, tarfile.open(fileobj=stream, mode="w|") as tar:
        def add(name, data, mode=0o644):
            entry = tarfile.TarInfo(ROOT + "/" + name)
            entry.mode = mode
            if isinstance(data, Path):
                entry.size = data.stat().st_size
                with data.open("rb") as f:
                    digest = hashlib.file_digest(f, "sha256")
                    f.seek(0)
                    tar.addfile(entry, f)
            else:
                entry.size = len(data)
                digest = hashlib.sha256(data)
                tar.addfile(entry, io.BytesIO(data))
            checks.append(digest.hexdigest() + "  " + name + "\n")

        for line in tracked:
            if not line:
                continue
            meta, name = line.decode().split("\t", 1)
            mode, kind, oid = meta.split()
            require(kind == "blob" and mode in ("100644", "100755"), name)
            require(not set(Path(name).parts) & {".env", "state", "node_modules"}, name)
            add(name, git("cat-file", "blob", oid), int(mode[-3:], 8))
        add("REVISION.txt", (rev + "\n").encode())
        add("vendor/version", (tag + "\n").encode())
        add("vendor/image-ids", ("\n".join(ids) + "\n").encode())
        add("music/foyer.flac", assets / "foyer.flac")
        for name in ("lkm.pack", "images.tar.gz"):
            add("vendor/" + name, assets / name)
        add("SHA256SUMS", "".join(checks).encode())
    with output.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    output.with_name(output.name + ".sha256").write_bytes(
        f"{digest}  {output.name}\n".encode()
    )
    print(rev, tag, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.assets, args.output)
