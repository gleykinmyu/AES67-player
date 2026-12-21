"""Offline selection of runtime configuration, never mount a device here."""

import json, os, re, sys, tempfile, zlib
from pathlib import Path


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(path)


def select(home, mode):
    pointer = home / "bootstrap.json"
    if mode == "internal":
        pointer.unlink(missing_ok=True)
        return
    uuid = os.environ.get("PLAYER_USB_UUID", "")
    root = Path(os.environ["PLAYER_USB_ROOT"])
    if (
        mode not in ("backup", "diagnostic")
        or not re.fullmatch("[a-fA-F0-9-]+", uuid)
        or not root.is_mount()
        or str(root.stat().st_dev) != os.environ["PLAYER_USB_DEV"]
    ):
        raise ValueError("Нужен проверенный носитель и режим backup или diagnostic")
    folder = root / "player-config"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_dev != root.stat().st_dev:
        raise ValueError("Неверный каталог")
    data = (home / "active").read_bytes()
    doc = json.loads(data)
    payload = data.removeprefix(b'{"config":').rsplit(b',"crc":', 1)[0]
    if json.loads(payload) != doc["config"] or zlib.crc32(payload) != doc["crc"]:
        raise ValueError("Повреждён снимок")
    path = folder / "active"
    if path.is_symlink() or (path.exists() and path.read_bytes() != data):
        raise ValueError("На носителе другая редакция")
    if not path.exists():
        save(path, data)
    save(pointer, json.dumps(dict(schemaVersion=1, uuid=uuid, missing=mode)).encode())


if __name__ == "__main__":
    select(Path("state/v1/data"), sys.argv[1])
