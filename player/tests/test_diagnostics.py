import zipfile, io, struct
from types import SimpleNamespace
from common.diagnostics import Monitor
from player.rtp import Monitor as RTP


def test_issues(tmp_path):
    m = Monitor(tmp_path)
    m.flag("PTP", True)
    m.flag("PTP", False)
    assert m.summary()["hasUnacknowledged"]
    m.ack("PTP")
    m.flag("PTP", True)
    assert m.summary()["hasUnacknowledged"]
    m.ack("PTP")
    assert m.summary()["health"] == "error" and not m.summary()["hasUnacknowledged"]
    assert m.summary()["issues"][0]["count"] == 2
    assert set(zipfile.ZipFile(io.BytesIO(m.archive())).namelist()) == {
        "metrics.json",
        "events.csv",
        "health.json",
    }


def issue(m, code):
    return next(item for item in m.summary()["issues"] if item["code"] == code)


def test_event_database_full_and_recovery(tmp_path):
    m = Monitor(tmp_path)
    pages = m.db.execute("pragma page_count").fetchone()[0]
    m.db.execute(f"pragma max_page_count={pages}")
    m.record("COMMAND", "x" * 32000)
    m.flag("PTP", True)
    m.ack("PTP")
    assert issue(m, "DIAGNOSTICS_WRITE")["active"]
    assert issue(m, "PTP")["ack"]
    assert m.summary()["health"] == "error"
    assert not m.db.in_transaction
    assert not m.db.execute("select * from events").fetchall()
    with zipfile.ZipFile(io.BytesIO(m.archive())) as archive:
        assert archive.read("events.csv").count(b",COMMAND,") == 1
    m.db.execute("pragma max_page_count=12000")
    m.flag("PTP", False)
    assert not issue(m, "DIAGNOSTICS_WRITE")["active"]
    assert m.summary()["hasUnacknowledged"]
    m.db.close()
    reopened = Monitor(tmp_path)
    assert issue(reopened, "PTP")["ack"]
    assert issue(reopened, "DIAGNOSTICS_WRITE")["count"] == 1
    assert issue(reopened, "DIAGNOSTICS_WRITE")["resolved"]
    assert reopened.db.execute("select code from events order by rowid").fetchall() == [
        ("COMMAND",),
        ("DIAGNOSTICS_WRITE",),
        ("PTP",),
        ("PTP",),
        ("PTP",),
        ("DIAGNOSTICS_WRITE",),
    ]
    reopened.db.close()


def test_diagnostics_unavailable_at_startup(tmp_path):
    path = tmp_path / "events.db"
    path.mkdir()
    m = Monitor(tmp_path)
    m.record("COMMAND", "ok")
    assert issue(m, "DIAGNOSTICS_WRITE")["active"]
    with zipfile.ZipFile(io.BytesIO(m.archive())) as archive:
        assert b",COMMAND,ok" in archive.read("events.csv")
    path.rmdir()
    m.record("COMMAND", "next")
    assert issue(m, "DIAGNOSTICS_WRITE")["resolved"]
    assert m.db.execute(
        "select status from events where code='COMMAND' order by rowid"
    ).fetchall() == [("ok",), ("next",)]
    m.db.close()


def test_incident_retry_and_missing_volume_stats(tmp_path, monkeypatch):
    m = Monitor(tmp_path)
    state = dict(engine="test", frame=100, ready=True, ptp="disabled", xruns=0, drops=0)
    service = SimpleNamespace(state=lambda: state)

    def unavailable(path):
        raise OSError("volume offline")

    with monkeypatch.context() as patch:
        patch.setattr("common.diagnostics.shutil.disk_usage", unavailable)
        m.sample(service)
    assert issue(m, "STORAGE_STATUS")["active"]
    assert m.summary()["last"]["free"] is None
    temp = tmp_path / "incident.tmp"
    temp.mkdir()
    m.after = 1
    state["frame"] += 1
    m.sample(service)
    assert issue(m, "STORAGE_STATUS")["resolved"]
    assert issue(m, "DIAGNOSTICS_INCIDENT")["active"]
    temp.rmdir()
    state["frame"] += 1
    m.sample(service)
    assert issue(m, "DIAGNOSTICS_INCIDENT")["resolved"]
    assert (tmp_path / "incident.json").is_file()
    assert not any(i["code"] == "ENGINE" for i in m.summary()["issues"])
    m.db.close()


def test_play_succeeds_when_diagnostics_are_read_only(player, tmp_path):
    from player.control_v2 import Control, Order
    from player.tests.test_control_v2 import seed
    from player.tests.test_runtime_v2 import wait_for

    seed(tmp_path, player[2])
    s = Control(tmp_path)
    s.monitor = m = Monitor(tmp_path)
    try:
        s.state()
        m.db.execute("pragma query_only=ON")
        result = s.command(Order(revision=s.rev, players=[1], action="play"))
        assert result["commandId"]
        wait_for(lambda ps: ps["1"]["status"] == "playing")
        assert issue(m, "DIAGNOSTICS_WRITE")["active"]
        m.db.execute("pragma query_only=OFF")
        m.sample(s)
        assert issue(m, "DIAGNOSTICS_WRITE")["resolved"]
        assert m.db.execute(
            "select status from events where code='V2_PLAY'"
        ).fetchall() == [(str(result["commandId"]),)]
    finally:
        m.db.close()
        s.db.close()


def test_rtp():
    def packet(i, source=1, offset=0):
        return (
            struct.pack(
                "!BBHII",
                128,
                98,
                (65534 + i) % 65536,
                (2**32 - 48 + i * 48 + offset) % 2**32,
                source,
            )
            + b"\x80"
            + bytes(1151)
        )

    m = RTP()
    for i in [0, 1, 3, 3, 2, 104]:
        m.packet(packet(i))
    assert (
        m.stats["timestamp"] == 0
        and m.stats["gaps"] == 100
        and m.stats["duplicate"] == 1
        and m.stats["late"] == 1
    )
    m.packet(packet(105, offset=1))
    m.packet(packet(106, 2))
    assert m.stats["ssrc"] == 1 and m.stats["timestamp"] == 1
    assert m.report()["pcmPeak"] == [1] + [0] * 7
