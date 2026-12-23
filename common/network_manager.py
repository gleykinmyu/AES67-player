"""Scoped operations on the system NetworkManager service (Linux only)."""

import ipaddress
import re
import socket
import time
import uuid

NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
TIMEOUT = 60
DELETE_NEW_CONNECTIONS = 2


def plan(profile, interfaces):
    if not isinstance(profile, dict) or profile.keys() - {
        "parent",
        "vid",
        "address",
        "method",
        "metric",
    }:
        raise ValueError
    parent = profile.get("parent")
    if (
        not isinstance(parent, str)
        or parent == "lo"
        or parent not in interfaces
        or not re.fullmatch("[A-Za-z0-9_-]{1,15}", parent)
    ):
        raise ValueError
    vid = profile.get("vid")
    if vid is not None and (type(vid) != int or not 1 <= vid <= 4094):
        raise ValueError
    iface = parent if vid is None else f"{parent}.{vid}"
    if len(iface) > 15:
        raise ValueError
    address = profile.get("address", "")
    metric = profile.get("metric", 1000)
    if (
        type(metric) != int
        or not 1 <= metric <= 2**32 - 1
        or not isinstance(address, str)
    ):
        raise ValueError
    method = profile.get("method", "manual" if address else "auto")
    if method not in ("manual", "auto", "link-local") or (method == "manual") != bool(
        address
    ):
        raise ValueError
    if address:
        if "/" not in address:
            raise ValueError
        parsed = ipaddress.IPv4Interface(address)
        if (
            parsed.ip.is_multicast
            or parsed.ip.is_unspecified
            or parsed.ip.is_loopback
            or parsed.ip.is_reserved
            or not parsed.network.prefixlen
            or (
                parsed.network.prefixlen < 31
                and parsed.ip
                in (parsed.network.broadcast_address, parsed.network.network_address)
            )
        ):
            raise ValueError
        address = str(parsed)
    return dict(
        parent=parent,
        vid=vid,
        iface=iface,
        method=method,
        address=address,
        metric=metric,
    )


class NetworkManager:
    def __init__(self):
        import dbus

        self.dbus = dbus
        self.bus = dbus.SystemBus()
        # Pin the daemon's unique owner. After an NM restart, object paths may be reused.
        self.owner = self.bus.get_name_owner(NM)
        self.manager = self.interface(ROOT, "")
        self.settings = self.interface(ROOT + "/Settings", ".Settings")

    def interface(self, path, suffix):
        return self.dbus.Interface(self.bus.get_object(self.owner, path), NM + suffix)

    def get(self, path, suffix, key):
        proxy = self.bus.get_object(self.owner, path)
        return self.dbus.Interface(proxy, "org.freedesktop.DBus.Properties").Get(
            NM + suffix, key
        )

    def check(self, profile):
        iface = profile["iface"]
        parent = self.manager.GetDeviceByIpIface(profile["parent"])
        if self.get(ROOT, "", "Checkpoints"):
            raise ValueError
        if profile["vid"] is not None:
            if iface in dict(socket.if_nameindex()).values():
                raise ValueError
        elif (
            self.get(parent, ".Device", "ActiveConnection") != "/"
            or self.get(parent, ".Device", "DeviceType") != 1
        ):
            # An untagged profile may claim only a free Ethernet interface.
            raise ValueError
        for path in self.settings.ListConnections():
            conf = self.interface(path, ".Settings.Connection").GetSettings()
            connection = conf["connection"]
            vlan = conf.get("vlan", {})
            if (
                connection["id"] == "audio-" + iface
                or connection.get("interface-name") == iface
                or (
                    vlan.get("parent") == profile["parent"]
                    and vlan.get("id") == profile["vid"]
                )
            ):
                raise ValueError
        return parent

    def start(self, profile):
        parent = self.check(profile)
        iface, vid = profile["iface"], profile["vid"]
        uid = str(uuid.uuid4())
        settings = {
            "connection": {
                "id": "audio-" + iface,
                "uuid": uid,
                "type": "vlan" if vid else "802-3-ethernet",
                "interface-name": iface,
                "autoconnect": False,
            },
            "ipv4": {
                "method": profile["method"],
                "never-default": True,
                "ignore-auto-dns": True,
                "ignore-auto-routes": True,
                "route-metric": self.dbus.Int64(profile["metric"]),
                "may-fail": False,
            },
            "ipv6": {"method": "disabled"},
        }
        if vid:
            settings["vlan"] = {
                "parent": profile["parent"],
                "id": self.dbus.UInt32(vid),
            }
        if profile["address"]:
            address = ipaddress.IPv4Interface(profile["address"])
            settings["ipv4"]["address-data"] = self.dbus.Array(
                [
                    {
                        "address": str(address.ip),
                        "prefix": self.dbus.UInt32(address.network.prefixlen),
                    }
                ],
                signature="a{sv}",
            )
        # NM owns the timeout even when both the control service and this process die.
        deadline = time.monotonic() + TIMEOUT
        checkpoint = self.manager.CheckpointCreate(
            [parent], TIMEOUT, DELETE_NEW_CONNECTIONS
        )
        try:
            path = self.settings.AddConnectionUnsaved(settings)
            active = self.manager.ActivateConnection(path, "/" if vid else parent, "/")
            return dict(
                checkpoint=checkpoint,
                path=path,
                active=active,
                uid=uid,
                deadline=deadline,
            )
        except Exception:
            self.manager.CheckpointRollback(checkpoint)
            raise

    def pending(self, tx):
        if self.bus.get_name_owner(NM) != self.owner:
            return False
        return tx["checkpoint"] in self.get(ROOT, "", "Checkpoints")

    def rollback(self, tx):
        result = self.manager.CheckpointRollback(tx["checkpoint"])
        if not result or any(result.values()):
            raise RuntimeError("NETWORK_ROLLBACK")

    def confirm(self, tx, profile):
        active = tx["active"]
        if (
            self.get(active, ".Connection.Active", "State") != 2
            or self.get(active, ".Connection.Active", "Uuid") != tx["uid"]
        ):
            raise ValueError
        config = self.get(active, ".Connection.Active", "Ip4Config")
        addresses = self.get(config, ".IP4Config", "AddressData")
        if not addresses or (
            profile["address"]
            and profile["address"]
            not in {f"{a['address']}/{a['prefix']}" for a in addresses}
        ):
            raise ValueError
        connection = self.interface(tx["path"], ".Settings.Connection")
        conf = connection.GetSettings()
        if conf["connection"]["uuid"] != tx["uid"] or not conf["ipv4"]["never-default"]:
            raise ValueError
        if not self.pending(tx) or time.monotonic() >= tx["deadline"]:
            raise ValueError
        # Destroy before persistence: if time ran out, even a successful activation
        # cannot be written to disk. Update stores both the settings and autoconnect.
        self.manager.CheckpointDestroy(tx["checkpoint"])
        conf["connection"]["autoconnect"] = True
        try:
            connection.Update(conf)
        except Exception:
            connection.Delete()
            raise
