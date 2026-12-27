"""In-memory NetworkManager fixture. No system service, links or sockets."""

from types import SimpleNamespace
import copy

import pytest
from common.network_manager import plan
from deploy.install import wizard_net as net


def profile(vid=None, address=""):
    return plan(dict(parent="eth0", vid=vid, address=address), {"eth0"})


TRUNK = [profile(20, "192.0.2.5/24"), profile(10, "198.51.100.7/24")]


class Profile:
    def __init__(self, settings, nm):
        self.settings = copy.deepcopy(settings)
        self.nm = nm

    def GetSettings(self):
        return copy.deepcopy(self.settings)

    def Update(self, new):
        if self.settings["connection"]["id"] == self.nm.fail:
            raise RuntimeError("update")
        self.settings = new

    def Delete(self):
        del self.nm.connections[self.settings["connection"]["id"]]


class Fake:
    dbus = SimpleNamespace(
        Int64=int, Int32=int, UInt32=int, Byte=int, Array=lambda items, signature: items
    )
    checkpoint = None
    fail = None
    rolled_back = False
    carrier = True
    policy = True
    busy = False
    wifi_metric = 600
    backup = True

    def __init__(self):
        self.manager = self.settings = self
        self.connections = {}
        self.commands = []
        self.AddConnectionUnsaved(
            {
                "connection": {
                    "id": "wired",
                    "type": "802-3-ethernet",
                    "uuid": "factory",
                    "autoconnect-priority": -999,
                },
                "ipv4": {"method": "auto"},
            }
        )

    def GetDeviceByIpIface(self, name):
        assert name == "eth0"
        return "device"

    def ListConnections(self):
        return list(self.connections)

    def interface(self, path, suffix):
        assert suffix == net.CONNECTION
        return self.connections[path]

    def AddConnectionUnsaved(self, conf):
        key = conf["connection"]["id"]
        self.connections[key] = Profile(conf, self)
        return key

    def ActivateConnection(self, path, device, specific):
        cfg = self.connections[path].settings
        assert not cfg["connection"]["autoconnect"]
        assert device == ("/" if "vlan" in cfg else "device")
        return path

    def get(self, path, suffix, field):
        if field == "Checkpoints":
            return []
        if path == "device":
            return {
                "DeviceType": 1,
                "ActiveConnection": "wired",
                "Managed": True,
                "Carrier": self.carrier,
            }[field]
        cfg = self.connections[path].settings
        return {
            "State": 2,
            "Uuid": cfg["connection"]["uuid"],
            "Ip4Config": path,
            "AddressData": cfg["ipv4"].get(
                "address-data", [{"address": "203.0.113.9", "prefix": 24}]
            ),
        }[field]

    def CheckpointCreate(self, devices, timeout, flags):
        assert devices == ["device"] and timeout == 180 and flags == 0
        self.checkpoint = "tx"
        return self.checkpoint

    def pending(self, tx):
        return self.checkpoint == tx["checkpoint"]

    def rollback(self, tx):
        assert self.pending(tx)
        self.rolled_back = True
        self.checkpoint = None

    def CheckpointDestroy(self, checkpoint):
        assert checkpoint == self.checkpoint
        self.checkpoint = None

    def ip(self, *args):
        if args[0] == "address":
            return [{"ifname": "wlan0", "addr_info": [{"local": "192.0.2.3"}]}]
        if args[0] == "rule":
            return (
                [{"src": "192.0.2.5", "priority": net.TABLE, "table": str(net.TABLE)}]
                if self.busy or (self.checkpoint and self.policy)
                else []
            )
        if args[-1] == str(net.TABLE):
            return [{"dev": "eth0.20", "dst": "192.0.2.0/24"}]
        if args[-1] == "main":
            rows = [{"dev": "wlan0", "dst": "192.0.2.0/24", "metric": self.wifi_metric}]
            if self.checkpoint and self.backup:
                rows.append({"dev": "eth0.20", "dst": "192.0.2.0/24", "metric": 950})
            return rows
        return []


@pytest.fixture
def nm(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(net, "NetworkManager", lambda: fake)
    monkeypatch.setattr(net.socket, "if_nameindex", lambda: [(2, "eth0"), (3, "wlan0")])
    monkeypatch.setattr(net, "_ip", fake.ip)
    monkeypatch.setattr(
        net,
        "subprocess",
        SimpleNamespace(run=lambda args, **kwargs: fake.commands.append(args)),
    )
    return fake


def test_trunk_preserves_dhcp_and_uses_source_table(nm):
    checked = []

    def guard():
        best = min(
            nm.ip("route", "show", "table", "main"), key=lambda row: row["metric"]
        )
        checked.append(best["dev"])
        return "192.0.2.3"

    result = net.apply_network(TRUNK, lambda addrs: len(addrs) == 2, guard)
    assert set(checked) == {"wlan0"}
    assert len(checked) >= 5
    assert result == {"eth0.20": "192.0.2.5", "eth0.10": "198.51.100.7"}
    assert (
        nm.connections["wired"].settings["connection"]["autoconnect-priority"] == -999
    )
    assert nm.connections["aes67-eth0"].settings["ipv4"] == {"method": "disabled"}
    for key, dev in nm.connections.items():
        if key == "wired":
            continue
        c = dev.settings
        assert c["connection"]["autoconnect"]
        assert c["connection"]["uuid"] in nm.commands[0]
        assert c["ipv6"]["method"] == "disabled"
        ip = c["ipv4"]
        if "vlan" in c:
            assert (
                ip["never-default"]
                and ip["ignore-auto-dns"]
                and ip["ignore-auto-routes"]
            )
            assert ip["dad-timeout"] > 0 and ip["route-metric"] >= 1000
            assert "gateway" not in ip
        if key == "aes67-eth0.20":
            assert ip["route-table"] == ip["routing-rules"][0]["table"] == net.TABLE
            assert ip["routing-rules"][0]["from"] == "192.0.2.5"
            assert ip["route-data"] == [
                {"dest": "192.0.2.0", "prefix": 24, "metric": 950, "table": 254}
            ]
        else:
            assert "route-table" not in ip and "route-data" not in ip
    assert not nm.checkpoint and not nm.rolled_back
    assert "factory" not in nm.commands[0]
    assert nm.commands[-1][1] == "stop"


def test_untagged(nm):
    assert net.apply_network([profile()], bool, lambda: True) == {"eth0": "203.0.113.9"}
    assert nm.connections["aes67-eth0"].settings["ipv4"]["method"] == "auto"


def test_preserve_ssh_when_wifi_metric_high(nm):
    nm.wifi_metric = 950
    with pytest.raises(ValueError, match="Wi-Fi"):
        net.apply_network(TRUNK, bool, lambda: "192.0.2.3")
    assert not nm.commands


def test_missing_backup_prevents_confirmation(nm):
    nm.backup = False
    with pytest.raises(RuntimeError, match="резервный"):
        net.apply_network(TRUNK, pytest.fail, lambda: "192.0.2.3")
    assert nm.rolled_back


@pytest.mark.parametrize(
    "reason", ["decline", "partial", "guard", "timeout", "route", "interrupt"]
)
def test_rollback(nm, reason):
    def confirm(addresses):
        assert addresses["eth0.10"] == "198.51.100.7"
        if reason == "timeout":
            nm.checkpoint = None
        if reason == "interrupt":
            raise KeyboardInterrupt
        return reason != "decline"

    nm.fail = "aes67-eth0.10" if reason == "partial" else None
    nm.policy = reason != "route"
    with pytest.raises((RuntimeError, TimeoutError, KeyboardInterrupt)):
        net.apply_network(
            TRUNK, confirm, lambda: reason != "guard" or len(nm.connections) < 3
        )
    assert nm.rolled_back == (reason != "timeout")
    assert list(nm.connections) == ["wired"]


@pytest.mark.parametrize(
    "reason", ["static", "duplicate", "taken", "carrier", "conflict"]
)
def test_reject_before_checkpoint(nm, reason):
    if reason == "static":
        nm.connections["wired"].settings["ipv4"]["method"] = "manual"
    nm.carrier = reason != "carrier"
    nm.busy = reason == "conflict"
    selection = {
        "duplicate": [TRUNK[0]] * 2,
        "taken": [profile(None, "192.0.2.3/24")],
    }.get(reason, TRUNK)
    with pytest.raises(ValueError):
        net.apply_network(selection, bool, lambda: True)
    assert not nm.commands
