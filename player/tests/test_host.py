import pytest
from common.host_agent import Agent, plan


def test_host():
    calls = []
    a = Agent(["lab0"], lambda c: calls.append(c) or "")
    assert "ethernet" in plan({"parent": "lab0"}, a.allow)
    for profile in [
        {"parent": "lab0", "vid": 4095},
        {"parent": "lab0", "vid": 0},
        {"parent": "eth0"},
        {"parent": "lab0;id"},
    ]:
        with pytest.raises(ValueError):
            a.handle(dict(op="stage", profile=profile))
    a.handle(
        dict(op="stage", profile=dict(parent="lab0", vid=30, address="192.0.2.4/24"))
    )
    assert "ipv4.never-default" in calls[1]
    a.rollback()
    assert calls[-1][-3:] == ["delete", "id", "audio-lab0.30"]
    with pytest.raises(ValueError):
        a.handle(dict(op="shell"))
