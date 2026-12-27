"""Offline, signed, same-platform updates of both application images."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time

from player import snapshot
from player.upgrade_data import exchange, owner

PROJECT = "aes67-v1"
HOME = Path("state/v1")
SETTINGS = Path("state/install.env")
TRUST = Path("/etc/aes67-player/release.pub")
PENDING = Path("state/update.json")
SERVICES = ("engine", "control")
FILES = ("images.tar", "ui2.sha256")
TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,100}")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def output(*command):
    return subprocess.check_output(command, text=True, timeout=30).strip()


def images(version):
    require(TAG.fullmatch(version), "VERSION")
    return ["local/player-" + kind + ":" + version for kind in ("runtime", "control")]


def image_ids(version):
    return output(
        "docker", "image", "inspect", "-f", "{{.Id}}", *images(version)
    ).splitlines()


def platform_info():
    module = Path("/sys/module/MergingRavennaALSA/version")
    return dict(
        machine=platform.machine(),
        kernel=platform.release(),
        ravenna=module.read_text().strip() if module.is_file() else None,
        agent=output("dpkg-query", "-W", "-f=${Version}", "player-host-agent"),
        transport=output(
            "docker", "image", "inspect", "-f", "{{.Id}}", "local/aes67:28ad64f"
        ),
    )


def pack(folder, destination, key, details):
    path = folder / "manifest.json"
    signature = folder / "manifest.sig"
    path.write_text(
        json.dumps(
            dict(
                details, format=1, files={f: snapshot.digest(folder / f) for f in FILES}
            ),
            sort_keys=True,
        ),
        encoding="utf8",
    )
    subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", key, "-out", signature, path],
        check=True,
    )
    with tarfile.open(destination, "x") as package:
        for name in ("manifest.json", "manifest.sig", *FILES):
            package.add(folder / name, arcname=name, recursive=False)


def unpack(source, folder, public):
    expected = {"manifest.json", "manifest.sig", *FILES}
    with tarfile.open(source, "r:") as package:
        for item in package:
            require(item.isfile() and item.name in expected, "MEMBER")
            expected.remove(item.name)
            if item.name != "images.tar":
                require(item.size <= 65536, "SIZE")
            require(shutil.disk_usage(folder).free > item.size + 1024 * 1024, "SPACE")
            with package.extractfile(item) as src, (folder / item.name).open(
                "xb"
            ) as dst:
                shutil.copyfileobj(src, dst)
    require(not expected, "MISSING")
    subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            public,
            "-signature",
            folder / "manifest.sig",
            folder / "manifest.json",
        ],
        check=True,
    )
    doc = json.loads((folder / "manifest.json").read_bytes())
    require(
        doc["format"] == 1
        and doc["files"] == {f: snapshot.digest(folder / f) for f in FILES},
        "INTEGRITY",
    )
    require(doc["platform"] == platform_info(), "INCOMPATIBLE")
    require(
        TAG.fullmatch(doc["version"])
        and len(doc["images"]) == 2
        and all(re.fullmatch("sha256:[0-9a-f]{64}", v) for v in doc["images"]),
        "IMAGE",
    )
    return doc


def compose(version, live, *args):
    files = output(
        "./audioctl", "config-files-live" if live else "config-files"
    ).splitlines()
    require(files and files[0] == "player/compose.yaml", "COMPOSE")
    require(("player/live.yaml" in files) == live, "LIVE_PROFILE")
    fc21 = "player/ptp-only.yaml" in files
    require(
        fc21 == ("player/render-rr.yaml" in files) and (live or not fc21),
        "FC21_PROFILE",
    )
    options = [x for f in files for x in ("-f", f)]
    subprocess.run(
        ["docker", "compose", "-p", PROJECT, *options, *args],
        check=True,
        env=dict(os.environ, PLAYER_VERSION=version),
        timeout=180,
    )
    return fc21


def atomic(path, contents):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(contents)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    os.sync()


def start(version, ids, live, manifest):
    from deploy.install.verify import fc21, smoke
    from player.ipc import call

    require(image_ids(version) == ids, "IMAGE_CHANGED")
    check_fc21 = compose(
        version,
        live,
        "up",
        "-d",
        "--force-recreate",
        "--no-build",
        "--pull",
        "never",
        "--no-deps",
        *SERVICES,
    )
    smoke(os.environ["PLAYER_ORIGIN"], HOME, manifest, "")
    deadline = time.monotonic() + 60
    while True:
        status = call("status")
        if (
            status["ready"]
            and not status["fallback"]
            and not status["degraded"]
            and status["revision"] > 0
        ):
            if not live and status["ptp"] == "disabled":
                return
            if live and status["ptp"] == "locked":
                try:
                    report = json.loads(
                        Path("/run/player-telemetry/status.json").read_bytes()
                    )
                    fresh = report["rtp"] and 0 <= time.time() - report["timestamp"] < 4
                except (OSError, KeyError, ValueError):
                    fresh = False
                if fresh:
                    if check_fc21:
                        fc21(HOME)
                    return
        require(time.monotonic() < deadline, "RUNTIME")
        time.sleep(1)


def installed_profile(recovery=False):
    live = bool(output("docker", "ps", "-q", "--filter", f"name=^/{PROJECT}-aes67-1$"))
    require(live == Path("state/live.env").is_file(), "LIVE_PROFILE")
    require(not os.environ.get("PLAYER_USB_ROOT"), "EXTERNAL_CONFIGURATION")
    for service in SERVICES:
        name = PROJECT + "-" + service + "-1"
        if recovery and not output(
            "docker", "ps", "-aq", "--filter", "name=^/" + name + "$"
        ):
            continue
        bind = output(
            "docker",
            "inspect",
            "-f",
            '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}',
            name,
        )
        require(bind == str((HOME / "data").resolve()), "DATA_DIRECTORY")
        user = output("docker", "inspect", "-f", "{{.Config.User}}", name)
        require(
            user == os.environ["PLAYER_UID"] + ":" + os.environ["PLAYER_GID"], "OWNER"
        )
    return live


def image_manifest(image_id):
    cmd = [
        "docker",
        "run",
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/tmp:size=4m,mode=1777",
        "--rm",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--entrypoint",
        "python",
        image_id,
        "-B",
        "-c",
    ]
    return (
        output(
            *cmd,
            Path(__file__).with_name("check_analyser.py").read_text(encoding="utf8")
            + "\nfrom pathlib import Path;import hashlib;p=Path('player/ui2.sha256');rows=p.read_text().splitlines();assert len(rows)==5 and all(hashlib.sha256(Path(r.split()[1]).read_bytes()).hexdigest()==r.split()[0] for r in rows);print(p.read_text())",
        )
        + "\n"
    )


def window():
    require(os.environ.get("WINDOW_CONFIRMED") == "yes", "WINDOW_REQUIRED")
    import fcntl

    path = Path("/run/aes67-qualification/owner")
    if path.is_file():
        with path.open() as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    require(
        not output("docker", "ps", "-q", "--filter", "name=player-stage6-music"),
        "PILOT_RUNNING",
    )


def revert():
    window()
    entry = json.loads(PENDING.read_bytes())
    folder = Path(entry["folder"])
    previous = entry["previous"]
    require(image_ids(previous) == entry["images"], "ROLLBACK_IMAGE")
    live = entry["live"]
    require(live == installed_profile(recovery=True), "LIVE_PROFILE")
    require((folder / "original.env").is_file(), "SETTINGS")
    compose(previous, live, "stop", *SERVICES)
    # The inode identifies the untouched generation even if interrupted mid-swap.
    if (HOME / "data").stat().st_ino != entry["inode"]:
        saved = folder / "copy/data"
        require(saved.stat().st_ino == entry["inode"], "ROLLBACK_DIRECTORY")
        exchange(HOME / "data", saved)
    atomic(SETTINGS, (folder / "original.env").read_bytes())
    start(previous, entry["images"], live, folder / "previous.sha256")
    PENDING.rename(folder / "restored.json")


def install(package, folder, doc):
    window()
    require(not PENDING.exists(), "PENDING_UPDATE")
    current = os.environ["PLAYER_VERSION"]
    original = SETTINGS.read_text()
    require(original.splitlines().count("PLAYER_VERSION=" + current) == 1, "SETTINGS")
    target = doc["version"]
    require(current != target, "SAME_VERSION")
    previous = image_ids(current)
    active = output(
        "docker",
        "inspect",
        "-f",
        "{{.Image}}",
        *[PROJECT + "-" + s + "-1" for s in SERVICES],
    ).splitlines()
    require(previous == active, "DEPLOYMENT")
    live = installed_profile()
    size = sum(p.stat().st_size for p in HOME.rglob("*") if p.is_file())
    require(shutil.disk_usage(HOME).free > 2 * size + 256 * 1024**2, "SPACE")
    compose(current, live, "config", "--quiet")
    subprocess.run(
        ["docker", "image", "load", "-i", package / "images.tar"], check=True
    )
    require(
        image_ids(target) == doc["images"] and image_ids(current) == previous, "IMAGES"
    )
    require(
        image_manifest(doc["images"][1]) == (package / "ui2.sha256").read_text(),
        "PANEL",
    )
    folder.mkdir(mode=0o700)
    shutil.copy2(SETTINGS, folder / "original.env")
    subprocess.run(
        [
            "docker",
            "cp",
            PROJECT + "-control-1:/app/player/ui2.sha256",
            str(folder / "previous.sha256"),
        ],
        check=True,
    )
    require(snapshot.inspect(HOME / "data")["schema"] == 2, "MIGRATE_FIRST")
    entry = dict(
        folder=str(folder),
        previous=current,
        images=previous,
        live=live,
        inode=(HOME / "data").stat().st_ino,
    )
    atomic(PENDING, json.dumps(entry).encode())
    try:
        compose(current, live, "stop", *SERVICES)
        snapshot.create(HOME, folder / "backup")
        snapshot.create(folder / "backup", folder / "copy", restore=True)
        data = folder / "copy/data"
        owner(data, int(os.environ["PLAYER_UID"]), int(os.environ["PLAYER_GID"]))
        os.sync()
        exchange(HOME / "data", data)
        start(target, doc["images"], live, package / "ui2.sha256")
        updated = re.sub(
            "^PLAYER_VERSION=.*$",
            "PLAYER_VERSION=" + target,
            original,
            flags=re.MULTILINE,
        )
        atomic(SETTINGS, updated.encode())
        shutil.copy2(package / "manifest.json", folder / "manifest.json")
        PENDING.rename(folder / "committed.json")
    except BaseException:
        revert()
        raise


def main():
    parser = argparse.ArgumentParser(
        description="Подписанный пакет приложения для совместимого хоста"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    bundle = commands.add_parser("bundle")
    bundle.add_argument("file", type=Path)
    bundle.add_argument("--key", type=Path, required=True)
    bundle.add_argument("--version", required=True)
    update = commands.add_parser("update")
    update.add_argument("file", type=Path)
    update.add_argument("--check", action="store_true")
    undo = commands.add_parser("revert")
    undo.add_argument("directory", nargs="?", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    import fcntl

    Path("state").mkdir(exist_ok=True, mode=0o700)
    with open("state/update.lock", "a") as lock, tempfile.TemporaryDirectory(
        dir="state"
    ) as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = Path(tmp)
        if args.command == "bundle":
            version = args.version
            details = dict(
                version=version, platform=platform_info(), images=image_ids(version)
            )
            subprocess.run(
                [
                    "docker",
                    "image",
                    "save",
                    "-o",
                    folder / "images.tar",
                    *images(version),
                ],
                check=True,
            )
            (folder / "ui2.sha256").write_text(image_manifest(details["images"][1]))
            pack(folder, args.file, args.key, details)
        elif args.command == "update":
            require(
                TRUST.is_file()
                and TRUST.stat().st_uid == 0
                and not TRUST.stat().st_mode & 0o022,
                "TRUST",
            )
            doc = unpack(args.file, folder, TRUST)
            if not args.check:
                destination = Path("state") / ("update-" + str(time.time_ns()))
                install(folder, destination, doc)
                print("Резерв", destination)
        else:
            window()
            if args.directory:
                require(not PENDING.exists(), "PENDING_UPDATE")
                root = args.directory.resolve()
                require(
                    root.parent == Path("state").resolve()
                    and re.fullmatch("update-[0-9]+", root.name),
                    "DIRECTORY",
                )
                previous = json.loads((root / "committed.json").read_bytes())
                require(
                    Path(previous["folder"]).resolve() == root
                    and (root / "copy/data").stat().st_ino == previous["inode"],
                    "STALE",
                )
                require(
                    json.loads((root / "manifest.json").read_bytes())["images"]
                    == image_ids(os.environ["PLAYER_VERSION"]),
                    "STALE",
                )
                atomic(PENDING, json.dumps(previous).encode())
            revert()


if __name__ == "__main__":
    main()
