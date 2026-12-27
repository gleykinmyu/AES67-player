from pathlib import Path
from unittest.mock import Mock

import pytest

from deploy.install import wizard as w


def answers(monkeypatch, *values):
    items = iter(values)
    monkeypatch.setattr("builtins.input", lambda *args: next(items))


def test_vlan_defaults_and_arp(monkeypatch):
    answers(monkeypatch, "", "", "198.51.100.2", "192.0.2.2")
    profiles = w.profiles_for("1")
    assert [(p["iface"], p["address"]) for p in profiles] == [
        ("eth0.20", "198.51.100.2/22"),
        ("eth0.10", "192.0.2.2/24"),
    ]
    monkeypatch.setattr(w, "interfaces", lambda: {"wlan0": ["198.51.101.6"]})
    assert "eth0.20/arp_ignore" in w.arp_settings(profiles, "198.51.101.6")
    assert not w.arp_settings(profiles, "203.0.113.1")
    answers(monkeypatch, "DHCP")
    assert w.profiles_for("2")[0]["method"] == "auto"


def test_validation(monkeypatch):
    answers(monkeypatch, "100", "100")
    with pytest.raises(ValueError):
        w.profiles_for("1")
    answers(monkeypatch, "10", "20", "192.0.2.4", "192.0.2.7")
    with pytest.raises(ValueError):
        w.profiles_for("1")
    assert not w.valid_group("224.0.0.1")
    assert not w.valid_group("198.51.100.1")
    assert w.valid_group("239.254.1.23")
    assert w.origin({"bind": "127.0.0.1"}) == "https://localhost:8443"


@pytest.fixture
def pi(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(w, "BOOT", Path("boot"))
    w.BOOT.write_text("boot1")
    monkeypatch.setattr(
        w, "interfaces", lambda: {"eth0.20": ["198.51.100.2"], "eth0.10": ["192.0.2.2"]}
    )
    monkeypatch.setattr(w.socket, "gethostname", lambda: "player")
    monkeypatch.setattr(w, "ctl", Mock())
    cfg = dict(
        bind="198.51.100.2",
        iface="eth0.10",
        demo=True,
        host="player",
        stream="demo",
        group="239.254.1.23",
    )
    w.save(cfg)
    return cfg


def test_commission_and_reboot(pi, monkeypatch):
    answers(monkeypatch, "нет")
    w.commission(pi)
    assert [c.args[0] for c in w.ctl.call_args_list] == [
        "install",
        "live-prepare",
        "driver-install",
    ]
    assert w.ctl.call_args_list[0].kwargs["PLAYER_BIND"] == pi["bind"]
    assert "password" not in w.PENDING.read_text()
    w.INSTALLED.write_text("PLAYER_BIND=198.51.100.2\n")
    w.BOOT.write_text("boot2")
    stat = Path.stat
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self, **kw: (
            Mock(st_gid=29) if self.name == "pcmC2D0p" else stat(self, **kw)
        ),
    )
    w.ctl.reset_mock()
    answers(monkeypatch, "нет")
    w.commission(pi)
    assert w.PENDING.exists()
    assert [c.args[0] for c in w.ctl.call_args_list] == [
        "install",
        "live-prepare",
        "driver-check",
        "live-check",
    ]
    monkeypatch.setattr(w, "validate_live", Mock())
    answers(monkeypatch, "да", "нет")
    w.commission(pi)
    assert not w.PENDING.exists()
    assert [c.args[0] for c in w.ctl.call_args_list][-4:] == [
        "backup",
        "verify",
        "live-start",
        "status",
    ]
    w.validate_live.assert_called_once()


def test_interrupted_cutover_keeps_plan(pi):
    w.INSTALLED.write_text("PLAYER_BIND=198.51.100.2\n")
    w.LIVE.write_text("AUDIO_IF=eth0.10\n")
    w.ctl.side_effect = [None, None, RuntimeError("no RTP")]
    with pytest.raises(RuntimeError):
        w.commission(pi)
    assert w.PENDING.exists()
    assert w.ctl.call_args.args == ("live-verify",)


def test_null_and_cancel(pi, monkeypatch):
    w.commission(dict(pi, iface=""))
    assert not w.PENDING.exists()
    w.ctl.assert_called_once()
    monkeypatch.setattr(w.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(w.os, "umask", Mock())
    for file in (w.sys.stdin, w.sys.stdout):
        monkeypatch.setattr(file, "isatty", lambda: True)
    monkeypatch.setattr(w, "questionnaire", lambda: (pi, [], None))
    answers(monkeypatch, "нет")
    w.ctl.reset_mock()
    w.main()
    w.ctl.assert_called_once_with("wizard-check")
    assert not w.PENDING.exists()
