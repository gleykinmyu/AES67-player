"""Offline coverage of the effective profile on a clean install and an update."""

import json
from unittest.mock import Mock

import pytest

from deploy.install import verify
from player import update


@pytest.fixture
def host(monkeypatch, tmp_path):
    module = tmp_path / "module"
    params = module / "parameters"
    params.mkdir(parents=True)
    (module / "version").write_text("bondagit-2.0-fc2.1\n")
    (params / "transport_state").write_text("2\n")
    monkeypatch.setenv("CARD", "2")
    monkeypatch.setenv("PLAYER_HOME", "")
    containers = [
        dict(
            State=dict(Running=True),
            HostConfig=dict(RestartPolicy=dict(Name="unless-stopped")),
            Config={},
        )
        for _ in range(3)
    ]
    containers[0]["Config"].update(
        Entrypoint=["/bin/sh", "/ptp-only.sh"],
        Cmd=["alsa:hw:2,0"],
        Env=["PLAYER_PTP_ONLY=1", "PLAYER_RENDER_RR=1"],
    )
    containers[1]["Config"]["Entrypoint"] = [
        "python3",
        "-I",
        "-B",
        "/transport/ptp_only.py",
    ]
    monkeypatch.setattr(verify.subprocess, "run", Mock())
    monkeypatch.setattr(
        verify.subprocess,
        "check_output",
        lambda *args, **kwargs: json.dumps(containers),
    )
    status = dict(
        engine="1",
        ready=True,
        ptp="locked",
        degraded=False,
        fallback=False,
        writtenFrames=9840,
        timing=dict(renderRR=1, renderCpu=3, renderPrefault=dict(errors=0)),
    )
    monkeypatch.setattr(
        verify, "call", Mock(side_effect=[dict(status, writtenFrames=240), status])
    )
    monkeypatch.setattr(verify.time, "sleep", lambda _: None)
    return module, status, containers


def test_accept_ready_fc21(host, tmp_path):
    verify.fc21(tmp_path, host[0])
    verify.subprocess.run.assert_called_once_with(
        ["systemctl", "is-enabled", "--quiet", "docker.service"], timeout=10, check=True
    )


@pytest.mark.parametrize(
    "fault",
    [
        "lab",
        "injector",
        "holdover",
        "stalled",
        "rr",
        "memory",
        "restart",
        "null",
        "clock",
    ],
)
def test_reject_incomplete_profile(host, tmp_path, fault):
    module, status, containers = host
    if fault == "lab":
        (module / "version").write_text("bondagit-2.0-fc2.1-lab")
    elif fault == "injector":
        (module / "parameters/test_gap_ms").touch()
    elif fault == "holdover":
        (module / "parameters/transport_state").write_text("3")
    elif fault == "stalled":
        status["writtenFrames"] = 240
    elif fault == "rr":
        status["timing"]["renderRR"] = -1
    elif fault == "memory":
        status["timing"]["renderPrefault"]["errors"] = 1
    elif fault == "restart":
        containers[2]["HostConfig"]["RestartPolicy"]["Name"] = "no"
    elif fault == "null":
        containers[0]["Config"]["Cmd"] = ["alsa:null"]
    elif fault == "clock":
        containers[1]["Config"]["Entrypoint"][-1] = "/transport/clock_start.py"
    with pytest.raises(ValueError):
        verify.fc21(tmp_path, module)


@pytest.mark.parametrize(
    "live,extra",
    [
        (False, []),
        (True, []),
        (True, ["player/ptp-only.yaml", "player/render-rr.yaml"]),
    ],
)
def test_update_and_revert_keep_installed_layers(monkeypatch, live, extra):
    files = ["player/compose.yaml", "player/agent.yaml"]
    if live:
        files.extend(["player/live.yaml", *extra])
    output = Mock(return_value="\n".join(files))
    run = Mock()
    monkeypatch.setattr(update, "output", output)
    monkeypatch.setattr(update.subprocess, "run", run)
    assert update.compose("v2-test", live, "up") == bool(extra)
    output.assert_called_once_with(
        "./audioctl", "config-files-live" if live else "config-files"
    )
    cmd = run.call_args.args[0]
    assert [cmd[i + 1] for i, v in enumerate(cmd) if v == "-f"] == files


def test_update_rejects_partial_rr_profile(monkeypatch):
    files = "player/compose.yaml\nplayer/live.yaml\nplayer/render-rr.yaml"
    monkeypatch.setattr(update, "output", Mock(return_value=files))
    with pytest.raises(ValueError, match="FC21_PROFILE"):
        update.compose("v2-test", True, "config", "--quiet")


@pytest.mark.parametrize("pinned", [True, False])
def test_update_rejects_lost_rr_only_on_fc21(monkeypatch, pinned):
    import player.ipc

    monkeypatch.setenv("PLAYER_ORIGIN", "https://localhost:8443")
    monkeypatch.setattr(update, "image_ids", lambda _: ["engine", "control"])
    monkeypatch.setattr(update, "compose", Mock(return_value=pinned))
    monkeypatch.setattr(verify, "smoke", Mock())
    check = Mock(side_effect=ValueError("RR1"))
    monkeypatch.setattr(verify, "fc21", check)
    state = dict(ready=True, fallback=False, degraded=False, revision=1, ptp="locked")
    monkeypatch.setattr(player.ipc, "call", Mock(return_value=state))
    report = json.dumps({"rtp": True, "timestamp": update.time.time()})
    monkeypatch.setattr(update.Path, "read_bytes", Mock(return_value=report.encode()))
    args = ("v2-test", ["engine", "control"], True, "manifest")
    if pinned:
        with pytest.raises(ValueError, match="RR1"):
            update.start(*args)
        check.assert_called_once_with(update.HOME)
    else:
        update.start(*args)
        check.assert_not_called()
