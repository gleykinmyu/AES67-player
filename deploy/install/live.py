"""Prepare the one explicit transport profile without activating any network."""

import ipaddress
import json
import os
from pathlib import Path

from .verify import require


def prepare(home, group, name):
    address = ipaddress.IPv4Address(group)
    require(
        address.is_multicast and address not in ipaddress.IPv4Network("224.0.0.0/24"),
        "Нужна выделенная группа multicast для RTP",
    )
    require(0 < len(name.strip()) <= 63 and name.isprintable(), "Проверьте имя потока")
    daemon = json.loads(Path("config/daemon.conf").read_bytes())
    status = json.loads(Path("experiments/eight/config/status8.json").read_bytes())
    (source,) = status["sources"]
    source.update(address=str(address), name=name)
    daemon.update(rtp_mcast_base=str(address), custom_node_id=name)
    for key, data in [("daemon.conf", daemon), ("status.json", status)]:
        path = home / key
        require(not path.is_symlink(), "Ссылка вместо файла транспорта")
        if path.exists():
            require(
                json.loads(path.read_bytes()) == data,
                "Настройки транспорта уже существуют",
            )
    for key, data in [("daemon.conf", daemon), ("status.json", status)]:
        path = home / key
        if not path.exists():
            with path.open("x", encoding="utf8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())


if __name__ == "__main__":
    os.umask(0o077)
    prepare(Path("state/v1"), os.environ["GROUP"], os.environ["STREAM_NAME"])
