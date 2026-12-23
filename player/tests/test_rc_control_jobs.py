"""Retention is by completion, even for long-running analyses."""

import json
import time

from common.diagnostics import Monitor
from common.storage import Library
from player.control_v2 import Control


def test_jobs_retention(tmp_path, monkeypatch):
    service = Control(tmp_path)
    service.monitor = Monitor(tmp_path)
    library = Library(service)
    monkeypatch.setenv("ANALYSE", "stub")
    monkeypatch.setattr(
        "common.storage.subprocess.check_output", lambda *a, **kw: b'{"frames":1}'
    )
    # Run 10,000 short analyses without spawning external processes.
    monkeypatch.setattr(library.workers, "submit", lambda f: f())
    digest = "a" * 64
    service.db.execute("PRAGMA synchronous=OFF")
    try:
        for _ in range(10000):
            recent = library.analyse(digest, "media", "mix")
        frozen = library.jobs.copy()
        print("Jobs response bytes:", len(json.dumps(frozen)))
        assert len(frozen) == 100
        assert frozen[recent]["result"] == {"frames": 1}
        assert len(json.dumps(frozen)) < 25000
        monkeypatch.setattr(library.workers, "submit", lambda f: None)
        queued = library.analyse(digest, "media", "mix")
        future = time.monotonic() + 86401
        monkeypatch.setattr("common.storage.time.monotonic", lambda: future)
        assert list(library.jobs) == [queued]
        assert recent in frozen
    finally:
        library.workers.shutdown()
        service.db.close()
        service.monitor.db.close()


def test_jobs_overload(tmp_path, monkeypatch):
    service = Control(tmp_path)
    service.monitor = Monitor(tmp_path)
    library = Library(service)
    monkeypatch.setattr(library.workers, "submit", lambda f: None)
    try:
        queued = [library.analyse("b" * 64, "media", "mix") for _ in range(128)]
        library.update_job(queued[0], "running")
        snapshot = library.jobs
        overflow = library.analyse("c" * 64, "media", "mix")
        assert library.jobs[overflow]["code"] == "QUEUE_FULL"
        for job in queued:
            library.update_job(job, "completed", result={})
        assert snapshot[queued[0]]["status"] == "running"
        assert overflow not in library.jobs
        assert any(
            e[1:] == ("JOB_FAILED", "QUEUE_FULL") for e in service.monitor.events
        )
    finally:
        library.workers.shutdown()
        service.db.close()
        service.monitor.db.close()
