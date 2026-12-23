import json
import time
from unittest.mock import Mock

import pytest

from common.host_agent import Agent, COMMANDS, usb_inventory
from common.network_manager import NetworkManager, plan


def call(agent, op, port=9000, ip="198.51.100.10", **fields):
    return agent.handle(dict(version=1, op=op, peer=ip, port=port, **fields))


def make_agent():
    nm = Mock()
    nm.start.return_value = {"deadline": time.monotonic() + 60}
    nm.pending.return_value = True
    return Agent(["lab0"], network=lambda: nm), nm


def test_plan():
    assert plan({"parent": "lab0"}, ["lab0"])["iface"] == "lab0"
    assert (
        plan({"parent": "lab0", "method": "link-local"}, ["lab0"])["method"]
        == "link-local"
    )
    assert plan({"parent": "lab0", "vid": 4094}, ["lab0"])["iface"] == "lab0.4094"


@pytest.mark.parametrize(
    "profile",
    [
        {"vid": 4095},
        {"vid": 0},
        {"vid": True},
        {"parent": "eth0"},
        {"parent": "lab0;id"},
        {"metric": False},
        {"metric": 0},
        {"address": "192.0.2.4"},
        {"address": "224.0.0.1/24"},
        {"address": "0.0.0.0/0"},
        {"address": "192.0.2.255/24"},
        {"address": "127.0.0.1/24"},
        {"method": "manual"},
        {"method": "auto", "address": "192.0.2.4/24"},
        {"parent": "lo"},
        {"gateway": "192.0.2.1"},
        {"address": "198.51.100.20/24"},
    ],
)
def test_bad_network_before_checkpoint(profile):
    agent, nm = make_agent()
    with pytest.raises(ValueError):
        call(agent, "stage", profile={"parent": "lab0", **profile})
    nm.start.assert_not_called()


def test_confirmation_needs_new_connection_and_active_checkpoint():
    agent, nm = make_agent()
    profile = dict(parent="lab0", vid=30, address="192.0.2.4/24")
    token = call(agent, "stage", profile=profile)["pending"]
    with pytest.raises(ValueError):
        call(agent, "stage", profile=profile)
    for options in [
        dict(name=token),
        dict(name="old", port=9001),
        dict(name=token, ip="198.51.100.11", port=9001),
    ]:
        with pytest.raises(ValueError):
            call(agent, "confirm", **options)
    nm.confirm.assert_not_called()
    assert call(agent, "confirm", name=token, port=9001)["ok"]
    nm.confirm.assert_called_once()
    with pytest.raises(ValueError):
        call(agent, "confirm", name=token, port=9001)
    new_token = call(agent, "stage", profile=profile)["pending"]
    assert new_token != token
    nm.pending.return_value = False
    with pytest.raises(ValueError):
        call(agent, "confirm", name=new_token, port=9001)
    nm.confirm.assert_called_once()


def test_expired_and_cancel():
    agent, nm = make_agent()
    token = call(agent, "stage", profile=dict(parent="lab0", vid=30))["pending"]
    nm.start.return_value["deadline"] = time.monotonic() - 1
    with pytest.raises(ValueError):
        call(agent, "confirm", name=token, port=9001)
    nm.confirm.assert_not_called()
    assert call(agent, "rollback", name=token)["ok"]
    nm.rollback.assert_called_once()


def test_action_list_and_version():
    run = Mock()
    agent = Agent(actions=["restart-control", "shell"], run=run)
    for msg in [
        dict(version=True, op="status"),
        dict(version=0, op="status"),
        dict(op="status"),
    ]:
        with pytest.raises(ValueError):
            agent.handle(msg)
    for action in ("reboot", "restart-engine", "shell", "restart-control;id"):
        with pytest.raises(ValueError):
            call(agent, "action", action=action)
    run.assert_not_called()
    assert call(agent, "action", action="restart-control") == {"accepted": True}
    run.assert_called_once_with(
        ["systemctl", "--no-block", "start", "player-restart@control.service"]
    )
    assert set(COMMANDS) == {
        "restart-control",
        "restart-engine",
        "restart-aes67",
        "reboot",
        "poweroff",
        "eject-usb",
    }


def test_usb_only():
    part = dict(name="sda1", uuid="AABB", mountpoints=["/media/lab"], size=123)
    run = Mock(
        return_value=json.dumps(
            {"blockdevices": [dict(tran="usb", children=[part]), dict(tran="nvme")]}
        )
    )
    assert usb_inventory(run) == [part]


def test_nm_failure_before_activation_rolls_back():
    nm = NetworkManager.__new__(NetworkManager)
    nm.manager = Mock()
    nm.settings = Mock()
    nm.dbus = Mock()
    nm.check = Mock(return_value="/device")
    nm.manager.CheckpointCreate.return_value = "/checkpoint"
    nm.manager.ActivateConnection.side_effect = RuntimeError
    with pytest.raises(RuntimeError):
        nm.start(plan(dict(parent="lab0", vid=30, address="192.0.2.4/24"), ["lab0"]))
    nm.manager.CheckpointCreate.assert_called_once_with(["/device"], 60, 2)
    nm.manager.CheckpointRollback.assert_called_once_with("/checkpoint")
    conf = nm.settings.AddConnectionUnsaved.call_args.args[0]
    assert conf["ipv4"]["never-default"] and conf["ipv4"]["ignore-auto-routes"]
    assert not conf["connection"]["autoconnect"]
    assert conf["ipv6"]["method"] == "disabled"
