"""Read-only inventory and explicit, reversible NetworkManager operations."""

import ipaddress, subprocess, time, json, os, socket, struct, threading, shutil, re
from pathlib import Path


def plan(profile, interfaces):
    parent = profile["parent"]
    if parent not in interfaces or not re.fullmatch("[A-Za-z0-9_-]{1,13}", parent):
        raise ValueError
    vid = profile.get("vid")
    if vid is not None and (type(vid) != int or not 1 <= vid <= 4094):
        raise ValueError
    iface = parent if vid is None else f"{parent}.{vid}"
    if len(iface) > 15:
        raise ValueError
    command = [
        "nmcli",
        "connection",
        "add",
        "type",
        "ethernet" if vid is None else "vlan",
        "ifname",
        iface,
        "con-name",
        "audio-" + iface,
    ]
    if vid is not None:
        command.extend(["dev", parent, "id", str(vid)])
    command.extend(
        [
            "ipv4.never-default",
            "yes",
            "ipv6.method",
            "disabled",
            "connection.autoconnect",
            "no",
        ]
    )
    if profile.get("address"):
        command.extend(
            [
                "ipv4.method",
                "manual",
                "ipv4.addresses",
                str(ipaddress.IPv4Interface(profile["address"])),
            ]
        )
    else:
        command.extend(["ipv4.method", "auto"])
    return command


class Agent:
    def __init__(self, allow=(), run=None):
        self.allow = set(allow)
        self.run = run or self.execute
        self.pending = None
        self.lock = threading.RLock()

    def execute(self, cmd):
        return subprocess.run(
            cmd, timeout=15, capture_output=True, text=True, check=True
        ).stdout

    def rollback(self):
        with self.lock:
            if self.pending:
                checkpoint, timer = self.pending
                self.run(["nmcli", "connection", "delete", "id", checkpoint])
                timer.cancel()
                self.pending = None

    def handle(self, msg):
        with self.lock:
            op = msg.get("op")
            if op == "status":
                return {
                    "interfaces": [name for _, name in socket.if_nameindex()],
                    "free": shutil.disk_usage("/").free,
                    "pending": bool(self.pending),
                }
            if op == "plan":
                return {"command": plan(msg["profile"], self.allow)}
            if op == "stage":
                if self.pending or not self.allow:
                    raise ValueError
                conf = msg["profile"]
                # Only new, isolated tagged interfaces can be activated by this agent.
                if not conf.get("vid"):
                    raise ValueError
                cmd = plan(conf, self.allow)
                name = cmd[cmd.index("con-name") + 1]
                if (
                    name
                    in self.run(
                        ["nmcli", "-t", "-f", "NAME", "connection", "show"]
                    ).splitlines()
                    or name[6:] in dict(socket.if_nameindex()).values()
                ):
                    raise ValueError
                self.run(cmd)
                timer = threading.Timer(60, self.rollback)
                self.pending = name, timer
                timer.start()
                try:
                    self.run(["nmcli", "connection", "up", "id", name])
                except Exception:
                    self.rollback()
                    raise
                return {"pending": name}
            if op == "confirm" and self.pending and msg["name"] == self.pending[0]:
                self.run(
                    [
                        "nmcli",
                        "connection",
                        "modify",
                        "id",
                        self.pending[0],
                        "connection.autoconnect",
                        "yes",
                    ]
                )
                self.pending[1].cancel()
                self.pending = None
                return {"ok": True}
            raise ValueError


def serve():
    path = Path("/run/player-agent/host.sock")
    path.parent.mkdir(mode=0o750, exist_ok=True)
    uid = int(os.environ["CONTROL_UID"])
    gid = int(os.environ["CONTROL_GID"])
    agent = Agent(os.environ.get("AUDIO_INTERFACES", "").split())
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        os.chown(path.parent, 0, gid)
        os.chown(path, 0, gid)
        path.chmod(0o660)
        server.listen()
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(2)
                try:
                    if (
                        struct.unpack(
                            "3i",
                            conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12),
                        )[1]
                        != uid
                    ):
                        continue
                    msg = json.loads(conn.makefile("rb").readline(4096))
                    conn.sendall(json.dumps(agent.handle(msg)).encode() + b"\n")
                except Exception:
                    try:
                        conn.sendall(b'{"error":"HOST"}\n')
                    except OSError:
                        pass


if __name__ == "__main__":
    serve()
