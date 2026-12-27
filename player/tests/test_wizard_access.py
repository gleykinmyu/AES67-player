"""Synthetic procfs and route snapshots. No sockets, services or real IP commands."""

import json
import subprocess

import pytest

from deploy.install import wizard_access as access


@pytest.fixture
def pi(tmp_path, monkeypatch):
    for key in ("SSH_CLIENT", "SSH_CONNECTION", "SSH_TTY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(access, "PROC", tmp_path)
    monkeypatch.setattr(access, "NET", tmp_path / "sys")
    monkeypatch.setattr(access.os, "getpid", lambda: 100)
    links = {}
    monkeypatch.setattr(access.os, "readlink", lambda path: links[path])
    for pid, name, tty in [
        (100, "/usr/bin/python3", 34817),
        (99, "/usr/bin/sudo", 34817),
        (98, "/usr/bin/sudo", 34816),
        (97, "/usr/bin/bash", 34816),
        (96, "/usr/lib/openssh/sshd-session", 0),
        (95, "/usr/sbin/sshd", 0),
    ]:
        path = tmp_path / str(pid)
        (path / "fd").mkdir(parents=True)
        links[path / "exe"] = name
        (path / "stat").write_text(
            f"{pid} (a ) b) S {pid-1 if pid>95 else 1} 9 10 {tty} 0"
        )
    fd = tmp_path / "96/fd/3"
    fd.touch()
    links[fd] = "socket:[200]"
    (tmp_path / "net").mkdir()
    (tmp_path / "net/tcp").write_text(
        "header\n0: 0A0200C0:0016 230200C0:A000 01 0 0 0 0 0 200\n"
        "1: 0B0200C0:0016 230200C0:A001 01 0 0 0 0 0 300\n"
    )
    (tmp_path / "sys/wlan0/phy80211").mkdir(parents=True)
    devices = [
        dict(
            ifname=name,
            ifindex=i,
            flags=["UP", "LOWER_UP"],
            addr_info=[dict(family="inet", scope="global", local=f"192.0.2.{i}")],
        )
        for i, name in enumerate(("wlan0", "eth0"), start=10)
    ]
    route = {"dev": "wlan0"}

    def output(args, **kwargs):
        if args[3] == "address":
            return json.dumps(devices)
        assert args[3:] == [
            "route",
            "get",
            "192.0.2.35",
            "from",
            "192.0.2.10",
            "ipproto",
            "6",
            "sport",
            "22",
            "dport",
            "40960",
        ]
        return json.dumps([route])

    monkeypatch.setattr(access.subprocess, "check_output", output)
    return devices, route, links


def test_direct_ssh_through_sudo_without_environment(pi):
    check = access.access_guard("eth0")
    assert check() == "192.0.2.10"
    assert check() == "192.0.2.10"


def test_ipv4_mapped_ssh_socket(pi, tmp_path):
    (tmp_path / "net/tcp").write_text("header\n")
    prefix = "0000000000000000FFFF0000"
    (tmp_path / "net/tcp6").write_text(
        f"header\n0: {prefix}0A0200C0:0016 {prefix}230200C0:A000 01 0 0 0 0 0 200\n"
    )
    assert access.access_guard("eth0")() == "192.0.2.10"


@pytest.mark.parametrize(
    "change",
    ["dev", "gateway", "wifi", "down", "ip", "fd", "duplicate", "extra", "iproute"],
)
def test_revalidate_on_each_call(pi, change, tmp_path, monkeypatch):
    devices, route, links = pi
    check = access.access_guard("eth0")
    if change == "dev":
        route["dev"] = "eth0"
    elif change == "gateway":
        route["gateway"] = "192.0.2.1"
    elif change == "wifi":
        (tmp_path / "sys/wlan0/phy80211").rmdir()
    elif change == "down":
        devices[0]["flags"].remove("LOWER_UP")
    elif change == "ip":
        devices[0]["addr_info"][0]["local"] = "192.0.2.21"
    elif change == "fd":
        (tmp_path / "96/fd/3").unlink()
    elif change == "duplicate":
        devices[1]["addr_info"][0]["local"] = "192.0.2.10"
    elif change == "extra":
        other = tmp_path / "96/fd/4"
        other.touch()
        links[other] = "socket:[300]"
    elif change == "iproute":

        def fail(*a, **k):
            raise subprocess.TimeoutExpired("ip", 5)

        monkeypatch.setattr(access.subprocess, "check_output", fail)
    with pytest.raises(RuntimeError):
        check()


def test_environment_cannot_hide_ethernet_socket(pi, tmp_path, monkeypatch):
    monkeypatch.setenv("SSH_CONNECTION", "192.0.2.35 40960 192.0.2.10 22")
    pi[2][tmp_path / "96/fd/3"] = "socket:[300]"
    with pytest.raises(RuntimeError):
        access.access_guard("eth0")


def test_physical_console_and_unknown_terminal(pi, tmp_path):
    devices, _, _ = pi
    shell = tmp_path / "97/stat"
    shell.write_text("97 (bash) S 1 9 10 34816")
    with pytest.raises(RuntimeError):
        access.access_guard("eth0")
    shell.write_text("97 (bash) S 1 9 10 1025")
    with pytest.raises(RuntimeError):
        access.access_guard("eth0")
    (tmp_path / "98/stat").write_text("98 (sudo) S 97 9 10 1025")
    assert access.access_guard("eth0")() == "192.0.2.10"
    devices.clear()
    assert access.access_guard("eth0")() is None
