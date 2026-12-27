"""Create only new dedicated Ethernet profiles during a clean Pi installation."""

import ipaddress
import json
from pathlib import Path
import socket
import subprocess
import time
import uuid

from common.network_manager import NetworkManager, ROOT, plan

TABLE = 21670
BACKUP_METRIC = 950
TIMEOUT = 180
CONNECTION = ".Settings.Connection"
ACTIVE = ".Connection.Active"


def _ip(*args):
    tool = "/usr/sbin/ip" if Path("/usr/sbin/ip").is_file() else "/usr/bin/ip"
    return json.loads(subprocess.check_output([tool, "-j", "-4", *args], timeout=5))


def _validate(profiles, wifi=None):
    if len(profiles) not in (1, 2):
        raise ValueError("Нужны один проводной профиль или два VLAN")
    interfaces = {name for _, name in socket.if_nameindex()}
    parent = profiles[0]["parent"]
    for p in profiles:
        source = {k: v for k, v in p.items() if k != "iface"}
        if p["parent"] != parent or plan(source, interfaces) != p:
            raise ValueError("Проверьте проводной интерфейс")
    if len(profiles) == 1:
        if profiles[0]["vid"] is not None:
            raise ValueError("Одиночный профиль должен быть без тега")
    elif (
        any(p["vid"] is None or p["iface"] in interfaces for p in profiles)
        or profiles[0]["vid"] == profiles[1]["vid"]
        or not profiles[0]["address"]
    ):
        raise ValueError("Требуются два свободных VLAN и статический адрес управления")
    devices = _ip("address", "show")
    occupied = {a["local"] for dev in devices for a in dev.get("addr_info", [])}
    static = [ipaddress.IPv4Interface(p["address"]) for p in profiles if p["address"]]
    if any(str(a.ip) in occupied for a in static) or (
        len(static) == 2 and static[0].network.overlaps(static[1].network)
    ):
        raise ValueError("Адрес занят или сети управления и аудио пересекаются")
    if len(profiles) == 2:
        # Do not introduce a more specific or equally preferred main-table
        # route on the SSH subnet. A separate source rule handles wired replies.
        if isinstance(wifi, str):
            mgmt = static[0].network
            (owner,) = [
                d
                for d in devices
                if any(a["local"] == wifi for a in d.get("addr_info", []))
            ]
            for r in _ip("route", "show", "table", "main"):
                if r.get("dev") != owner["ifname"] or r.get("dst") in (None, "default"):
                    continue
                net = ipaddress.IPv4Network(r["dst"])
                if net.overlaps(mgmt) and (
                    mgmt.prefixlen > net.prefixlen
                    or (mgmt == net and r.get("metric", 0) >= BACKUP_METRIC)
                ):
                    raise ValueError("Проводной маршрут может перехватить трафик Wi-Fi")
        rows = _ip("rule", "show") + _ip("route", "show", "table", "all")
        if any(
            str(r.get("table")) == str(TABLE) or r.get("priority") == TABLE
            for r in rows
        ):
            raise ValueError("Номер таблицы или правила маршрутизации уже занят")


def _free_port(nm, profiles):
    parent = profiles[0]["parent"]
    names = {parent, *(p["iface"] for p in profiles)}
    device = nm.manager.GetDeviceByIpIface(parent)
    if (
        nm.get(ROOT, "", "Checkpoints")
        or nm.get(device, ".Device", "DeviceType") != 1
        or not nm.get(device, ".Device", "Managed")
        or not nm.get(device, ".Device.Wired", "Carrier")
    ):
        raise ValueError(
            "Нужен подключённый порт Ethernet под управлением NetworkManager"
        )
    active = nm.get(device, ".Device", "ActiveConnection")
    current = nm.get(active, ACTIVE, "Uuid") if active != "/" else None
    seen = current is None
    aliases = {parent}
    vlan_parents = set()
    for path in nm.settings.ListConnections():
        settings = nm.interface(path, CONNECTION).GetSettings()
        con = settings["connection"]
        iface = con.get("interface-name")
        if con["id"] in {"aes67-" + n for n in names} or iface in names - {parent}:
            raise ValueError("Найден прежний профиль или VLAN")
        if "vlan" in settings:
            vlan_parents.add(settings["vlan"].get("parent"))
        if len(profiles) == 2 and settings.get("ipv4", {}).get("route-table") == TABLE:
            raise ValueError("Таблица уже назначена другому профилю")
        attached = current == con["uuid"]
        if not (
            attached
            or iface == parent
            or (not iface and con["type"] == "802-3-ethernet")
        ):
            continue
        ip = settings.get("ipv4", {})
        if (
            con["type"] != "802-3-ethernet"
            or con.get("controller")
            or con.get("master")
            or con.get("autoconnect-priority", 0) > 0
            or ip.get("method") != "auto"
            or any(
                ip.get(k)
                for k in ("address-data", "gateway", "route-data", "routing-rules")
            )
            or settings.get("ipv6", {}).get("method") == "manual"
        ):
            raise ValueError("Разрешена замена только обычного Ethernet DHCP")
        seen |= attached
        aliases.add(con["uuid"])
    if not seen or aliases & vlan_parents:
        raise ValueError("Не удалось проверить активный профиль")
    return device


def _config(dbus, p, management=False):
    iface = p["iface"]
    con = {
        "id": "aes67-" + iface,
        "uuid": str(uuid.uuid4()),
        "interface-name": iface,
        "type": "vlan" if p.get("vid") else "802-3-ethernet",
        "autoconnect": False,
        "autoconnect-priority": dbus.Int32(100),
    }
    ip = {"method": p["method"]}
    result = {"connection": con, "ipv4": ip, "ipv6": {"method": "disabled"}}
    if p["method"] == "disabled":
        return result
    if p["vid"]:
        result["vlan"] = {"parent": p["parent"], "id": dbus.UInt32(p["vid"])}
    ip.update(
        {
            "never-default": True,
            "ignore-auto-dns": True,
            "ignore-auto-routes": True,
            "route-metric": dbus.Int64(max(1000, p["metric"])),
            "dad-timeout": dbus.Int32(2500),
            "may-fail": False,
        }
    )
    if p["address"]:
        addr = ipaddress.IPv4Interface(p["address"])
        ip["address-data"] = dbus.Array(
            [{"address": str(addr.ip), "prefix": dbus.UInt32(addr.network.prefixlen)}],
            signature="a{sv}",
        )
        if management:
            ip["route-table"] = dbus.UInt32(TABLE)
            ip["route-data"] = dbus.Array(
                [
                    {
                        "dest": str(addr.network.network_address),
                        "prefix": dbus.UInt32(addr.network.prefixlen),
                        "metric": dbus.UInt32(BACKUP_METRIC),
                        "table": dbus.UInt32(254),
                    }
                ],
                signature="a{sv}",
            )
            ip["routing-rules"] = dbus.Array(
                [
                    {
                        "family": dbus.Int32(socket.AF_INET),
                        "priority": dbus.UInt32(TABLE),
                        "from": str(addr.ip),
                        "from-len": dbus.Byte(32),
                        "table": dbus.UInt32(TABLE),
                    }
                ],
                signature="a{sv}",
            )
    return result


def _arm(unit, configs):
    # Checkpoint DELETE_NEW_CONNECTIONS would also remove unrelated profiles.
    # This independent timeout only deletes UUIDs generated by this attempt.
    subprocess.run(
        [
            "/usr/bin/systemd-run",
            "--quiet",
            "--collect",
            "--expand-environment=no",
            "--unit=" + unit,
            f"--on-active={TIMEOUT - 15}s",
            "--timer-property=AccuracySec=1s",
            "/bin/sh",
            "-c",
            'for id do /usr/bin/nmcli --wait 2 connection delete uuid "$id" || :; done',
            "cleanup",
            *(c["connection"]["uuid"] for c in reversed(configs)),
        ],
        check=True,
        timeout=10,
    )


def _disarm(unit):
    subprocess.run(
        ["/usr/bin/systemctl", "stop", unit + ".timer"], check=True, timeout=10
    )


def _address(nm, active, config):
    if (
        nm.get(active, ACTIVE, "State") != 2
        or nm.get(active, ACTIVE, "Uuid") != config["connection"]["uuid"]
    ):
        raise RuntimeError("Активный профиль изменился")
    ip = config["ipv4"]
    if ip["method"] == "disabled":
        return None
    path = nm.get(active, ACTIVE, "Ip4Config")
    rows = nm.get(path, ".IP4Config", "AddressData")
    if len(rows) != 1 or (
        "address-data" in ip
        and any(rows[0][k] != ip["address-data"][0][k] for k in ("address", "prefix"))
    ):
        raise RuntimeError("Не подтверждён адрес интерфейса")
    return str(ipaddress.IPv4Address(str(rows[0]["address"])))


def _check_routes(profiles, addresses):
    if len(profiles) == 1:
        return
    mgmt, audio = profiles
    source = addresses[mgmt["iface"]]
    network = ipaddress.IPv4Interface(mgmt["address"]).network
    if ipaddress.IPv4Address(addresses[audio["iface"]]) in network:
        raise RuntimeError("Аудиоинтерфейс получил адрес из сети управления")
    rules = _ip("rule", "show")
    routes = _ip("route", "show", "table", str(TABLE))
    if not any(
        r.get("dev") == mgmt["iface"]
        and r.get("dst") == str(network)
        and r.get("metric") == BACKUP_METRIC
        and not r.get("gateway")
        for r in _ip("route", "show", "table", "main")
    ):
        raise RuntimeError("Не подтверждён резервный маршрут управления")
    if not any(
        r.get("priority") == TABLE
        and str(r.get("table")) == str(TABLE)
        and r.get("src") in (source, source + "/32")
        for r in rules
    ) or not any(
        r.get("dev") == mgmt["iface"] and r.get("dst") == str(network) for r in routes
    ):
        raise RuntimeError("Не подтверждён маршрут управления по исходному адресу")


def _guard(guard):
    wifi = guard()
    if wifi is False:
        raise RuntimeError("Не подтверждён доступ к устройству")
    return wifi


def apply_network(profiles, confirm, guard):
    """Activate under an NM checkpoint and persist after explicit confirmation."""
    _validate(profiles, _guard(guard))
    nm = NetworkManager()
    device = _free_port(nm, profiles)
    trunk = len(profiles) == 2
    configs = [_config(nm.dbus, p, trunk and i == 0) for i, p in enumerate(profiles)]
    if trunk:
        configs.insert(
            0, _config(nm.dbus, {"iface": profiles[0]["parent"], "method": "disabled"})
        )
    unit = "aes67-net-" + uuid.uuid4().hex
    deadline = time.monotonic() + TIMEOUT - 35
    paths = []
    running = []
    armed = False
    addresses = {}
    tx = {"checkpoint": nm.manager.CheckpointCreate([device], TIMEOUT, 0)}

    def check():
        if time.monotonic() >= deadline or not nm.pending(tx):
            raise TimeoutError("Время настройки сети истекло")

    try:
        _arm(unit, configs)
        armed = True
        _guard(guard)
        for config in configs:
            check()
            path = nm.settings.AddConnectionUnsaved(config)
            con = config["connection"]
            connection = nm.interface(path, CONNECTION)
            paths.append((connection, config))
            active = nm.manager.ActivateConnection(
                path, "/" if "vlan" in config else device, "/"
            )
            until = min(time.monotonic() + 45, deadline)
            while nm.get(active, ACTIVE, "State") == 1:
                if time.monotonic() >= until:
                    raise TimeoutError(
                        "Не удалось активировать " + con["interface-name"]
                    )
                time.sleep(0.25)
            running.append((active, config))
            addr = _address(nm, active, config)
            if addr:
                addresses[con["interface-name"]] = addr
            _guard(guard)
        check()
        _check_routes(profiles, addresses)
        if not confirm(dict(addresses)):
            raise RuntimeError("Новые параметры сети не подтверждены")
        _guard(guard)
        for connection, config in paths:
            check()
            settings = connection.GetSettings()
            if settings["connection"]["uuid"] != config["connection"]["uuid"]:
                raise RuntimeError("Профиль изменился")
            settings["connection"]["autoconnect"] = True
            connection.Update(settings)
        check()
        _guard(guard)
        for active, config in running:
            if _address(nm, active, config) != addresses.get(
                config["connection"]["interface-name"]
            ):
                raise RuntimeError("Адрес изменился во время проверки")
        _check_routes(profiles, addresses)
        check()
        nm.manager.CheckpointDestroy(tx["checkpoint"])
        _disarm(unit)
        return addresses
    except BaseException:
        clean = True
        for connection, config in reversed(paths):
            try:
                if (
                    connection.GetSettings()["connection"]["uuid"]
                    == config["connection"]["uuid"]
                ):
                    connection.Delete()
            except Exception:
                clean = False
        if nm.pending(tx):
            nm.rollback(tx)
        if clean and armed:
            _disarm(unit)
        raise
