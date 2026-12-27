"""Read-only access checks for a Pi OS network change. Run on the host as root."""

import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys

PROC = Path("/proc")
NET = Path("/sys/class/net")
SSHD = {"/usr/sbin/sshd", "/usr/lib/openssh/sshd-session"}
UNKNOWN = (
    "Не удалось подтвердить путь управления. Откройте прямой сеанс SSH "
    "по IPv4 Wi-Fi или используйте локальную консоль Raspberry Pi."
)


def _ip(*args):
    tool = "/usr/sbin/ip" if Path("/usr/sbin/ip").is_file() else "/usr/bin/ip"
    return json.loads(
        subprocess.check_output(
            [tool, "-j", "-4", *args], timeout=5, stderr=subprocess.PIPE
        )
    )


def _ancestry():
    # sudo use_pty adds a monitor with another tty. Follow parents past it.
    pid = os.getpid()
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        path = PROC / str(pid)
        fields = (path / "stat").read_bytes().rsplit(b") ", 1)[1].split()
        yield path, int(fields[4]), os.readlink(path / "exe")
        pid = int(fields[1])
    if pid != 1:
        raise RuntimeError(UNKNOWN)


def _endpoint(value):
    # Linux prints each 32-bit address word in native order, also for tcp6.
    addr, port = value.split(":")
    packed = b"".join(
        int(addr[i : i + 8], 16).to_bytes(4, sys.byteorder)
        for i in range(0, len(addr), 8)
    )
    ip = ipaddress.ip_address(packed)
    if ip.version == 6:
        ip = ip.ipv4_mapped
    if not ip or ip.is_loopback or ip.is_unspecified:
        raise RuntimeError(UNKNOWN)
    return str(ip), int(port, 16)


def _session():
    # Never infer a local login from missing SSH_* variables (sudo env_reset).
    ancestors = list(_ancestry())
    servers = [path for path, _, exe in ancestors if exe in SSHD]
    if not servers:
        # Linux virtual consoles /dev/tty1..63 have major 4. Do not accept
        # a bare pts, serial shell, detached session, or unknown sshd binary.
        # The outer sudo process retains the login tty. Its monitor and
        # all descendants can have a different, sudo-created pseudo-tty.
        start = max(
            (i for i, (_, _, exe) in enumerate(ancestors) if exe == "/usr/bin/sudo"),
            default=0,
        )
        terminals = [tty for _, tty, _ in ancestors[start:] if tty]
        if (
            terminals
            and all(4 * 256 < tty < 4 * 256 + 64 for tty in terminals)
            and not any(Path(exe).name.startswith("sshd") for _, _, exe in ancestors)
            and not any(
                os.getenv(key) for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")
            )
        ):
            return None
        raise RuntimeError(UNKNOWN)
    inodes = set()
    for path in servers:
        for fd in (path / "fd").iterdir():
            match = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(fd))
            if match:
                inodes.add(match[1])
    sessions = set()
    for table in ("tcp", "tcp6"):
        path = PROC / "net" / table
        if table == "tcp6" and not path.exists():
            continue
        for line in path.read_text().splitlines()[1:]:
            row = line.split()
            if row[3] == "01" and row[9] in inodes:
                sessions.add((row[9], *_endpoint(row[1]), *_endpoint(row[2])))
    if len(sessions) != 1:
        raise RuntimeError(UNKNOWN)
    return sessions.pop()


def _snapshot(parent):
    session = _session()
    wifi = []
    owners = []
    for link in _ip("address", "show"):
        name = link["ifname"]
        radio = NET / name
        for info in link["addr_info"]:
            if info["family"] != "inet":
                continue
            address = str(ipaddress.IPv4Address(info["local"]))
            if session and address == session[1]:
                owners.append(name)
            if (
                name != parent
                and (
                    radio.joinpath("wireless").is_dir()
                    or radio.joinpath("phy80211").is_dir()
                )
                and {"UP", "LOWER_UP"} <= set(link["flags"])
                and info["scope"] == "global"
                and (not session or session[1] == address)
            ):
                wifi.append((address, name, link["ifindex"]))
    if session is None:
        if not wifi:
            return None, None
        if len(wifi) != 1:
            raise RuntimeError(UNKNOWN)
        return wifi[0][0], wifi[0]
    if len(wifi) != 1 or owners != [wifi[0][1]]:
        raise RuntimeError(
            "SSH должен быть подключён к IPv4 активного Wi-Fi Raspberry Pi."
        )
    _, local, port, peer, remote = session
    (route,) = _ip(
        "route",
        "get",
        peer,
        "from",
        local,
        "ipproto",
        "6",
        "sport",
        str(port),
        "dport",
        str(remote),
    )
    if route["dev"] != wifi[0][1]:
        raise RuntimeError(
            "Ответы SSH идут не через Wi-Fi. Изменение сети остановлено."
        )
    return local, (session, wifi[0], route.get("gateway"))


def access_guard(parent: str):
    """Capture the original path and revalidate it before each network step."""

    def read():
        try:
            return _snapshot(parent)
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            raise RuntimeError(UNKNOWN) from exc

    original = read()

    def guard():
        if read() != original:
            raise RuntimeError(
                "Путь управления или IPv4 Wi-Fi изменился. Проверьте подключение."
            )
        return original[0]

    return guard
