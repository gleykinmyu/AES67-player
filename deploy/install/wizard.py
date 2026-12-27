"""Interactive commissioning on a fresh Pi. No background installer or saved credentials."""

import getpass
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import tempfile
import time

from common.network_manager import plan

PENDING = Path("state/wizard.json")
INSTALLED = Path("state/install.env")
LIVE = Path("state/live.env")
BOOT = Path("/proc/sys/kernel/random/boot_id")
PARENT = "eth0"
ARP = Path("/etc/sysctl.d/90-aes67-multihome.conf")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ask(label, default="", valid=bool):
    while True:
        reply = (
            input(label + (f" [{default}]" if default else "") + " > ").strip()
            or default
        )
        if valid(reply):
            return reply
        print("Проверьте введённое значение.")


def yes(label):
    return (
        ask(label + " (да/нет)", "нет", lambda s: s.lower() in ("да", "нет")).lower()
        == "да"
    )


def ctl(*args, **values):
    env = dict(os.environ)
    for key in (
        "PLAYER_BIND",
        "PLAYER_ORIGIN",
        "WINDOW_CONFIRMED",
        "PLAYER_PREBUILT",
        "PLAYER_IMAGES_READY",
        "PLAYER_DEMO",
        "CARD",
        "AUDIO_IF",
        "AUDIO_GID",
    ):
        env.pop(key, None)
    subprocess.run(["./audioctl", *args], check=True, env={**env, **values})


def interfaces():
    rows = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "up"]))
    return {
        row["ifname"]: [
            a["local"] for a in row.get("addr_info", []) if a["family"] == "inet"
        ]
        for row in rows
    }


def read_ip(label, prefix, dhcp=False):
    while True:
        raw = ask(label + (" или DHCP" if dhcp else ""))
        if dhcp and raw.lower() == "dhcp":
            return ""
        try:
            return plan(
                {"parent": PARENT, "address": raw if "/" in raw else raw + prefix},
                [PARENT],
            )["address"]
        except ValueError:
            print("Нужен IPv4 узла с корректной маской.")


def vid(label, default):
    return int(
        ask(
            label,
            default,
            lambda s: s.isascii()
            and s.isdigit()
            and len(s) <= 4
            and 1 <= int(s) <= 4094,
        )
    )


def profiles_for(mode):
    profiles = []
    audio = None
    if mode == "1":
        mgmt = vid("VLAN управления", "20")
        audio = vid("VLAN звука", "10")
        require(mgmt != audio, "Для управления и звука нужны разные VLAN.")
        cidr = read_ip("Свободный статический IPv4 управления, по умолчанию /22", "/22")
        profiles.append(
            plan({"parent": PARENT, "vid": mgmt, "address": cidr}, [PARENT])
        )
    cidr = read_ip("IPv4 звука, по умолчанию /24", "/24", True)
    if profiles and cidr:
        require(
            not ipaddress.ip_interface(cidr).network.overlaps(
                ipaddress.ip_interface(profiles[0]["address"]).network
            ),
            "Подсети двух VLAN не должны пересекаться.",
        )
    profiles.append(plan({"parent": PARENT, "vid": audio, "address": cidr}, [PARENT]))
    return profiles


def valid_group(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return ip.is_multicast and ip not in ipaddress.ip_network("224.0.0.0/24")


def questionnaire():
    current = interfaces()
    print("Активные IPv4 на этой Pi")
    for nic, addresses in current.items():
        if addresses:
            print(" ", nic, *addresses)
    print("1  Транк eth0 с двумя тегами, управление и звук")
    print("2  Обычный порт eth0 для звука, управление через Wi-Fi")
    print("3  Использовать уже настроенные интерфейсы")
    print("4  Только панель и виртуальный выход Null")
    mode = ask("Режим", "1", lambda v: v in ("1", "2", "3", "4"))
    guard = None
    profiles = []
    if mode in ("1", "2"):
        from .wizard_access import access_guard

        guard = access_guard(PARENT)
        wifi = guard()
        require(
            mode == "1" or wifi,
            "Для отдельного порта звука нужен Wi-Fi с адресом панели.",
        )
        print(
            "Подключите кабель к подготовленному порту. Интернет для APT должен оставаться доступен."
        )
        profiles = profiles_for(mode)
        bind = profiles[0]["address"].split("/")[0] if mode == "1" else wifi
        iface = profiles[-1]["iface"]
    else:
        choices = {addr for group in current.values() for addr in group}
        bind = ask("IPv4 панели из списка", "127.0.0.1", choices.__contains__)
        iface = ""
        if mode == "3":
            iface = ask(
                "Проводной интерфейс звука",
                "",
                lambda v: v != "lo"
                and current.get(v)
                and not (Path("/sys/class/net") / v / "wireless").exists()
                and re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[0-9]+)?", v),
            )
    hostname = ask(
        "Имя устройства в ОС",
        socket.gethostname().split(".")[0].lower(),
        lambda s: re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s),
    )
    cfg = dict(host=hostname, bind=bind, iface=iface, group="", stream="", demo=False)
    if iface:
        cfg["group"] = ask("Выделенная для RTP группа IPv4 multicast", "", valid_group)
        cfg["stream"] = ask(
            "Имя потока AES67", hostname, lambda s: s.isprintable() and len(s) <= 63
        )
    if Path("music/foyer.flac").is_file():
        cfg["demo"] = (
            ask(
                "Добавить «Вечер в фойе» в медиатеку (да/нет)",
                "да",
                lambda s: s.lower() in ("да", "нет"),
            ).lower()
            == "да"
        )
    return cfg, profiles, guard


def describe(cfg, profiles):
    print("\nПлан установки на", cfg["host"])
    print("Панель", origin(cfg))
    if profiles:
        print(
            "Будут созданы проводные профили без шлюза и DNS. Wi-Fi остаётся включённым."
        )
        for p in profiles:
            print(" ", p["iface"], p["address"] or "DHCP")
        if len(profiles) == 2:
            print("Для управления будет настроена отдельная таблица маршрутов.")
            print(
                "При общей подсети с Wi-Fi после подтверждения будут разделены ответы ARP."
            )
    else:
        print("Сеть останется без изменений.")
    if cfg["iface"]:
        print(
            "AES67",
            cfg["iface"],
            cfg["group"],
            cfg["stream"],
            "· PTP 0 · L24 48 кГц · 8 каналов",
        )
        print(
            "После установки будет подготовлен fc2.1 на карте 2. Передача только после подтверждения."
        )
    else:
        print("Без загрузчика и передачи AES67.")
    print(
        "Музыка", "добавить в медиатеку без запуска" if cfg["demo"] else "не добавлять"
    )


def origin(cfg):
    bind = str(ipaddress.IPv4Address(cfg["bind"]))
    return "https://" + ("localhost" if bind == "127.0.0.1" else bind) + ":8443"


def confirm_network(addresses):
    print("Временная сеть", addresses)
    print("Проверьте адреса и доступ с другого сеанса. На ответ 85 секунд.")
    print(
        "Введите СОХРАНИТЬ для закрепления. Иначе изменения будут отменены.", flush=True
    )
    return (
        bool(select.select([sys.stdin], [], [], 85)[0])
        and input().strip() == "СОХРАНИТЬ"
    )


def save(cfg):
    PENDING.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=PENDING.parent, delete=False) as f:
        json.dump(cfg, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, PENDING)


def arp_settings(profiles, wifi):
    if len(profiles) != 2 or not wifi:
        return ""
    if (
        ipaddress.ip_address(wifi)
        not in ipaddress.ip_interface(profiles[0]["address"]).network
    ):
        return ""
    (device,) = [name for name, addresses in interfaces().items() if wifi in addresses]
    require(re.fullmatch(r"[a-zA-Z0-9_-]+", device), "Проверьте имя Wi-Fi интерфейса.")
    return "".join(
        f"net/ipv4/conf/{name}/arp_ignore = 1\nnet/ipv4/conf/{name}/arp_announce = 2\n"
        for name in (device, profiles[0]["iface"], profiles[1]["iface"])
    )


def network(profiles, guard):
    arp = arp_settings(profiles, guard())
    if arp:
        require(
            not ARP.is_symlink() and (not ARP.exists() or ARP.read_text() == arp),
            "Уже есть другие настройки ARP. Сохраните действующую сеть.",
        )
    if importlib.util.find_spec("dbus") is None:
        print("Нужен пакет python3-dbus для управления NetworkManager.")
        subprocess.run(["apt-get", "update"], check=True)
        subprocess.run(
            [
                "apt-get",
                "install",
                "--no-upgrade",
                "--no-remove",
                "--no-install-recommends",
                "python3-dbus",
            ],
            check=True,
        )
    from .wizard_net import apply_network

    try:
        apply_network(profiles, confirm_network, guard)
    except Exception as exc:
        raise RuntimeError(
            f"Сеть не подтверждена. Проверьте возврат прежнего профиля перед повтором. {exc}"
        ) from exc
    print("Проводные профили сохранены. Отмена следующих этапов их не удалит.")
    return arp


def install_arp(cfg):
    arp = cfg["arp"]
    require(
        re.fullmatch(
            r"(?:net/ipv4/conf/[a-zA-Z0-9_-]+(?:\.[0-9]+)?/arp_(?:ignore = 1|announce = 2)\n){6}",
            arp,
        ),
        "Неверные параметры ARP.",
    )
    require(
        not ARP.is_symlink() and (not ARP.exists() or ARP.read_text() == arp),
        "Настройки ARP изменились после подтверждения.",
    )
    if not ARP.exists():
        with ARP.open("x") as f:
            f.write(arp)
            os.fchmod(f.fileno(), 0o644)
    subprocess.run(["sysctl", "-p", str(ARP)], check=True)
    del cfg["arp"]
    save(cfg)


def finish_demo(cfg):
    if cfg["demo"] and yes(
        "Создать плеер с «Вечером в фойе» и одним маршрутом на −30 дБ?"
    ):
        from .wizard_demo import configure_demo

        channel = int(ask("Номер выхода", "", lambda v: v in list("12345678")))
        start = yes(
            f"Автоматически запускать музыку на CH{channel} при следующих загрузках?"
        )
        if yes(f"Применить назначение на CH{channel} в изолированной зоне?"):
            configure_demo(
                origin(cfg),
                Path("state/v1/cert/server.crt"),
                getpass.getpass("Пароль панели: "),
                channel,
                start,
            )
    PENDING.unlink()
    print("Мастер завершён. Панель", origin(cfg))


def validate_live(cfg):
    require(
        LIVE.exists() and "AUDIO_IF=" + cfg["iface"] in LIVE.read_text().splitlines(),
        "Профиль передачи не соответствует выбранному интерфейсу.",
    )
    ctl("driver-check")
    ctl("live-verify")
    report = Path("/run/player-telemetry/status.json")
    deadline = time.monotonic() + 20
    previous = None
    while time.monotonic() < deadline:
        try:
            sample = json.loads(report.read_bytes())
            if sample["rtp"] and 0 <= time.time() - sample["timestamp"] < 4:
                if previous is not None and sample["packets"] > previous:
                    print(
                        "Счётчик исходящих пакетов RTP растёт. Проверьте приёмник отдельно."
                    )
                    return
                previous = sample["packets"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(1)
    raise RuntimeError(
        "Нет подтверждения исходящего RTP. Проверьте player-telemetry и повторите запуск."
    )


def commission(cfg):
    if cfg.get("arp"):
        install_arp(cfg)
    require(
        cfg["bind"] in {v for values in interfaces().values() for v in values},
        "Адрес панели пока не активен. Проверьте сеть и повторите запуск мастера.",
    )
    if not INSTALLED.exists():
        if cfg["host"] != socket.gethostname():
            require(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", cfg["host"]),
                "Проверьте имя устройства.",
            )
            subprocess.run(["hostnamectl", "set-hostname", cfg["host"]], check=True)
        ctl("install", PLAYER_BIND=cfg["bind"], PLAYER_DEMO=str(int(cfg["demo"])))
    else:
        require(
            "PLAYER_BIND=" + cfg["bind"] in INSTALLED.read_text().splitlines(),
            "Адрес панели отличается от сохранённого проекта.",
        )
        ctl("install")
    print("Панель", origin(cfg), "· сохраните пароль перед перезагрузкой.")
    if not cfg["iface"]:
        PENDING.unlink()
        return
    if LIVE.exists():
        validate_live(cfg)
        ctl("status")
        finish_demo(cfg)
        return
    ctl("live-prepare", GROUP=cfg["group"], STREAM_NAME=cfg["stream"])
    boot = BOOT.read_text().strip()
    if "boot" not in cfg:
        ctl("driver-install", WINDOW_CONFIRMED="yes")
        cfg["boot"] = boot
        save(cfg)
    if cfg["boot"] == boot:
        print(
            "После перезагрузки снова войдите по SSH и в этом каталоге выполните sudo ./install.sh"
        )
        if yes("Перезагрузить Pi сейчас? Сеанс SSH завершится."):
            subprocess.run(["systemctl", "reboot"], check=True)
        return
    ctl("driver-check")
    nic = cfg["iface"]
    require(interfaces().get(nic), "У интерфейса звука нет активного IPv4.")
    mode = "vlan" if "." in nic else "untagged"
    env = dict(
        CARD="2", AUDIO_GID=str(Path("/dev/snd/pcmC2D0p").stat().st_gid), AUDIO_IF=nic
    )
    ctl("live-check", mode, **env)
    print("Передача", cfg["stream"], cfg["group"], "через", nic)
    if not yes("Сеть изолирована, PTP доступен и разрешена передача AES67?"):
        print("Сохранён Null. Для продолжения снова запустите sudo ./install.sh")
        return
    snapshot = "state/before-live-" + str(time.time_ns())
    ctl("backup", snapshot)
    ctl("verify", snapshot)
    ctl("live-start", mode, snapshot, WINDOW_CONFIRMED="yes", **env)
    validate_live(cfg)
    ctl("status")
    finish_demo(cfg)


def main():
    require(
        os.geteuid() == 0 and sys.stdin.isatty() and sys.stdout.isatty(),
        "Мастеру нужна интерактивная консоль и sudo.",
    )
    os.umask(0o077)
    require(
        PENDING.exists() or not (INSTALLED.exists() or LIVE.exists()),
        "Найдена прежняя установка. Мастер предназначен для чистой Pi.",
    )
    ctl("wizard-check")
    if PENDING.exists():
        require(
            not PENDING.is_symlink() and PENDING.stat().st_uid == 0,
            "Проверьте владельца сохранённого плана.",
        )
        cfg = json.loads(PENDING.read_text())
        print("Продолжение ранее подтверждённой установки")
        describe(cfg, [])
        if yes("Продолжить по сохранённому плану?"):
            commission(cfg)
        return
    require(
        not Path("/etc/aes67-player/fc21").exists()
        and not Path("/etc/aes67-player/fc1/enabled").exists(),
        "Найден установленный драйвер. Мастер предназначен для чистой системы.",
    )
    cfg, profiles, guard = questionnaire()
    describe(cfg, profiles)
    if not yes("Применить этот план?"):
        print("Установка отменена.")
        return
    if profiles:
        cfg["arp"] = network(profiles, guard)
    save(cfg)
    if guard:
        guard()
    commission(cfg)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Мастер прерван.")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Мастер остановлен. {exc}")
