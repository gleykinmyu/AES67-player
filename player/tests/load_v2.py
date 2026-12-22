"""Opt-in Null load test for the real IPC and render thread."""

import time
import pytest
from player.tests.test_runtime_v2 import installation, apply, call
from player.model_v2 import Installation


@pytest.mark.parametrize("player", ["null"], indirect=True)
def test_load(player, tmp_path):
    data = installation(tmp_path).model_dump()
    music, _, _, speech = data["players"]
    data.update(
        players=[dict(music if i <= 24 else speech, id=i) for i in range(1, 33)],
        routes=[dict(player=i, output=j) for i in range(1, 33) for j in range(1, 9)],
        groups=[],
    )
    apply(Installation.model_validate(data))
    for first in (1, 17):
        call(
            "command",
            revision=1,
            batch=[dict(player=i, action="play") for i in range(first, first + 16)],
        )
        time.sleep(0.05)
    started = time.monotonic()
    count = peak = 0
    while time.monotonic() - started < 120:
        s = call("status")
        assert len(s["players"]) == 32
        assert all(row["status"] == "playing" for row in s["players"].values())
        assert not s["drops"] and not s["xruns"] and not s["timing"]["lost"]
        peak = max(peak, s["timing"]["renderUs"]["max"])
        if count % 20 == 0:
            call(
                "command",
                revision=1,
                player=1,
                action="gainDb",
                value=-3 if count % 40 else -6,
            )
        count += 1
        time.sleep(0.045)
    print("samples", count, "max DSP us", peak, "frames", s["frame"])
    call("stopAll")
    assert peak <= 5000, f"DSP deadline exceeded: {peak} us"
