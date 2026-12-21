import json, pytest
from player.ipc import call, Error


@pytest.mark.parametrize("policy", ["backup", "diagnostic", "bad"])
def test_missing_config(player, tmp_path, policy):
    p, start, h = player
    call(
        "apply",
        config=dict(
            schemaVersion=1,
            revision=1,
            blocks={"a": dict(kind="music", tracks=[dict(id=1, file=h)])},
            links=[],
        ),
    )
    p.terminate()
    p.wait()
    volume = tmp_path / "config-volume"
    volume.mkdir()
    (volume / "active").write_bytes((tmp_path / "active").read_bytes())
    (tmp_path / "bootstrap.json").write_text(
        json.dumps(dict(schemaVersion=1, uuid="abcd", missing=policy))
        if policy != "bad"
        else "{"
    )
    start()
    s = call("status")
    assert s["fallback"] and s["configReadOnly"]
    assert s["configSource"] == (
        "internal-backup" if policy == "backup" else "diagnostic"
    )
    assert s["ready"] == (policy == "backup")
    if policy == "backup":
        call("command", block="a", revision=1, action="play")
    else:
        with pytest.raises(Error, match="DIAGNOSTIC"):
            call("command", block="a", revision=1, action="play")
    with pytest.raises(Error, match="DIAGNOSTIC|CONFIG_READ_ONLY"):
        call("apply", config={})
    assert list(volume.iterdir()) == [volume / "active"]
