"""Versioned local device API. The system owns all network rollback timers."""

import ipaddress
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path

from .network_manager import NetworkManager, TIMEOUT, plan

VERSION = 1
SOCKET = Path("/run/player-agent/host.sock")
COMMANDS = {
    "poweroff": ["poweroff"],
    "reboot": ["reboot"],
    "eject-usb": ["start", "player-usb-eject.service"],
    **{
        "restart-" + service: ["start", f"player-restart@{service}.service"]
        for service in ("engine", "control", "aes67")
    },
}


def execute(command):
    return subprocess.run(
        command, timeout=8, capture_output=True, text=True, check=True
    ).stdout


def read_number(path):
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return None


def usb_inventory(run):
    disks = json.loads(
        run(["lsblk", "--json", "--bytes", "-o", "NAME,TRAN,UUID,MOUNTPOINTS,SIZE"])
    )
    return [
        {k: item[k] for k in ("name", "uuid", "mountpoints", "size")}
        for disk in disks["blockdevices"]
        if disk["tran"] == "usb"
        for item in disk.get("children", [disk])
    ]


def peer(msg):
    address = ipaddress.ip_address(msg["peer"])
    port = msg["port"]
    if type(port) != int or not 1 <= port <= 65535:
        raise ValueError
    return address, port


class Agent:
    def __init__(self, allow=(), actions=(), run=execute, network=NetworkManager):
        self.allow = set(allow)
        self.actions = set(actions) & COMMANDS.keys()
        self.run = run
        self.network = network
        self.pending = None

    def status(self):
        names = [name for _, name in socket.if_nameindex()]
        temp = read_number(Path("/sys/class/thermal/thermal_zone0/temp"))
        try:
            usb = usb_inventory(self.run)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError):
            usb = None
        return {
            "interfaces": names,
            "audioInterfaces": sorted(self.allow.intersection(names)),
            "actions": sorted(
                action
                for action in self.actions
                if action != "eject-usb"
                or Path("/run/player-media/device.json").is_file()
            ),
            "free": shutil.disk_usage("/").free,
            "temperatureC": temp / 1000 if temp is not None else None,
            "usb": usb,
            "pending": bool(self.pending),
            "links": {
                name: {
                    "carrier": read_number(Path("/sys/class/net") / name / "carrier"),
                    "speedMbps": read_number(Path("/sys/class/net") / name / "speed"),
                }
                for name in names
            },
        }

    def handle(self, msg):
        if type(msg.get("version")) != int or msg["version"] != VERSION:
            raise ValueError
        op = msg["op"]
        if self.pending:
            nm, tx, profile, source, token = self.pending
            if not nm.pending(tx):
                self.pending = None
        if op == "status":
            return self.status()
        if op == "action" and not self.pending and msg["action"] in self.actions:
            if msg["action"] == "eject-usb":
                marker = Path("/run/player-media/device.json")
                if not marker.is_file():
                    raise ValueError
                self.run(["systemctl", *COMMANDS[msg["action"]]])
                if marker.exists():
                    raise ValueError
                return {"accepted": True}
            self.run(["systemctl", "--no-block", *COMMANDS[msg["action"]]])
            return {"accepted": True}
        if op in ("plan", "stage"):
            profile = plan(msg["profile"], self.allow)
            if op == "plan":
                return {
                    "command": [
                        profile["iface"],
                        profile["address"] or profile["method"],
                        "без шлюза по умолчанию",
                        "метрика",
                        str(profile["metric"]),
                    ],
                    "profile": profile,
                    "timeout": TIMEOUT,
                }
            source = peer(msg)
            if self.pending or (
                profile["address"]
                and source[0] in ipaddress.ip_interface(profile["address"]).network
            ):
                raise ValueError
            nm = self.network()
            token = secrets.token_urlsafe(18)
            tx = nm.start(profile)
            self.pending = nm, tx, profile, source, token
            return {
                "pending": token,
                "expiresIn": max(0, int(tx["deadline"] - time.monotonic())),
            }
        if self.pending and msg.get("name") == token:
            if op == "rollback":
                nm.rollback(tx)
            elif op == "confirm":
                address, port = peer(msg)
                if (
                    source[0] != address
                    or source[1] == port
                    or time.monotonic() >= tx["deadline"]
                ):
                    raise ValueError
                nm.confirm(tx, profile)
            else:
                raise ValueError
            self.pending = None
            return {"ok": True}
        raise ValueError


def serve():
    import fcntl

    uid = int(os.environ["CONTROL_UID"])
    gid = int(os.environ["CONTROL_GID"])
    agent = Agent(
        os.environ.get("AUDIO_INTERFACES", "").split(),
        os.environ.get("HOST_ACTIONS", "").split(),
    )
    SOCKET.parent.mkdir(mode=0o750, exist_ok=True)
    lock = (SOCKET.parent / "agent.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if SOCKET.exists():
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(SOCKET))
            except ConnectionRefusedError:
                SOCKET.unlink()
            else:
                raise RuntimeError("SOCKET_IN_USE")
    os.chown(SOCKET.parent, 0, gid)
    SOCKET.parent.chmod(0o750)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(SOCKET))
        os.chown(SOCKET, 0, gid)
        SOCKET.chmod(0o660)
        server.listen(16)
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(2)
                try:
                    credentials = conn.getsockopt(
                        socket.SOL_SOCKET, socket.SO_PEERCRED, 12
                    )
                    if struct.unpack("3i", credentials)[1] != uid:
                        continue
                    with conn.makefile("rb") as stream:
                        line = stream.readline(4097)
                    if len(line) > 4096 or not line.endswith(b"\n"):
                        raise ValueError
                    reply = agent.handle(json.loads(line))
                    conn.sendall(
                        json.dumps(dict(version=VERSION, **reply)).encode() + b"\n"
                    )
                except Exception:
                    try:
                        conn.sendall(b'{"version":1,"error":"HOST"}\n')
                    except OSError:
                        pass


if __name__ == "__main__":
    serve()
