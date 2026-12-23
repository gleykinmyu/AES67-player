"""A simulated clock exercises both gates. No Docker calls or real trials."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import run_trial as trial
from tools.check_trial import SINK as trial_sink


class Clock:
    now = 0

    def monotonic(self):
        return self.now

    def time(self):
        return 100000 + self.now

    def sleep(self, seconds):
        self.now += seconds

    def sample(self, player, outputs):
        return dict(
            ready=True,
            locked=True,
            telemetryFresh=True,
            rtp=True,
            revision=1,
            music=True,
            assigned=True,
            programActive=True,
            signal=True,
            engine="runtime",
            observer="observer",
            sampleTime=self.now,
            continuousErrors=0,
            captureDrops=0,
            timing={"renderUs": {"max": 80}, "lost": 0, "renderOverruns": 0},
            frame=1 + 48000 * self.now,
            packets=1 + 1000 * self.now,
            wraps=self.now * 48000 // 2**32,
            sink=dict.fromkeys(trial_sink, 0) | {"writtenFrames": 1 + 48000 * self.now},
            xruns=0,
            drops=0,
            gaps=0,
            timestamps=0,
            streamChanges=0,
            masterChanges=0,
            programErrors=[],
        )


class Qualification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.clock = Clock()
        self.base = {k: dict(id=k, restarts=0) for k in trial.SERVICES}
        self.guard = trial.Guard(["a", "b", "c"], self.folder, self.base)
        for target in (trial, trial.soak):
            ctx = patch.object(target, "time", self.clock)
            ctx.start()
            self.addCleanup(ctx.stop)

    def report(self):
        return dict(observer="rx", start=99990, end=self.clock.time() - .5,
                    blocks=int(10 + self.clock.now), errors=[0] * 8, gaps=0,
                    deliveryErrors=0)

    def run_fake(self, reader, report=None):
        source = SimpleNamespace(read_bytes=lambda: json.dumps((report or self.report)()).encode())
        with patch.object(trial.soak, "sample", reader), patch.object(
            trial, "inspect", return_value=(self.folder, self.base)
        ):
            return trial.qualify(self.folder, self.guard, 11, [1], source)

    def test_both_intervals(self):
        self.assertEqual(self.run_fake(self.clock.sample), 0)
        self.assertEqual(self.clock.now, (24 + 72) * 3600 + 6)
        for hours in (24, 72):
            report = json.loads((self.folder / f"{hours}h.json").read_bytes())
            self.assertEqual(report["result"], "PASS")
            self.assertEqual(report["receiver"]["deliveryErrors"], 0)
            self.assertEqual(report["check"]["elapsed"], hours * 3600)
            self.assertEqual(report["check"]["packetsDelta"], hours * 3600000)

    def test_missing_receiver_blocks_transition(self):
        def absent():
            raise FileNotFoundError

        self.assertEqual(self.run_fake(self.clock.sample, absent), 2)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_receiver_cannot_recover_after_a_missing_delivery(self):
        def report():
            row = self.report()
            if self.clock.now == 20:
                row["deliveryErrors"] = 1
            return row

        self.assertEqual(self.run_fake(self.clock.sample, report), 1)
        self.assertEqual(self.clock.now, 20)
        status = json.loads((self.folder / "status.json").read_bytes())
        self.assertEqual(status["sender"], "UNKNOWN")
        self.assertEqual(status["receiver"]["result"], "FAIL")
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_receiver_stale_report_blocks_transition(self):
        def report():
            row = self.report()
            if self.clock.now == 10:
                row.update(end=self.clock.time() - 2, blocks=row["blocks"] - 2)
            return row

        self.assertEqual(self.run_fake(self.clock.sample, report), 2)
        self.assertEqual(self.clock.now, 10)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_receiver_skipped_block_blocks_transition(self):
        def report():
            row = self.report()
            if self.clock.now:
                row["blocks"] -= 1
            return row

        self.assertEqual(self.run_fake(self.clock.sample, report), 2)
        self.assertEqual(self.clock.now, 10)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_receiver_freshness_edges(self):
        for age, verdict in ((-.251, "UNKNOWN"), (-.25, "PASS"),
                             (1.999, "PASS"), (2, "UNKNOWN")):
            with self.subTest(age=age):
                row = self.report()
                row.update(end=self.clock.time() - age, blocks=round(10 - age))
                path = SimpleNamespace(read_bytes=lambda: json.dumps(row).encode())
                monitor = trial.ReceiverGuard(path, self.clock.time())
                self.assertEqual(monitor.read()["result"], verdict)

    def test_receiver_guard_validates_continuity(self):
        row = self.report()
        source = SimpleNamespace(read_bytes=lambda: json.dumps(row).encode())
        for change, verdict in (
            (dict(observer="replacement"), "UNKNOWN"),
            (dict(start=row["start"] - .1), "UNKNOWN"),
            (dict(blocks=row["blocks"] - 1), "UNKNOWN"),
            (dict(end=row["end"] - .1), "UNKNOWN"),
            (dict(end=row["end"] + .1), "UNKNOWN"),
            (dict(end=self.clock.time() + .26), "UNKNOWN"),
            (dict(errors=[0] * 7), "UNKNOWN"),
            (dict(errors=[0] * 7 + [1]), "FAIL"),
            (dict(gaps=1), "FAIL"),
            (dict(deliveryErrors=True), "UNKNOWN"),
            (dict(deliveryErrors=-1), "UNKNOWN"),
            (dict(deliveryErrors=1), "FAIL"),
            ({}, "UNKNOWN"),
        ):
            with self.subTest(change=change):
                row = self.report()
                monitor = trial.ReceiverGuard(source, self.clock.time())
                self.assertEqual(monitor.read()["result"], "PASS")
                if change:
                    row.update(change)
                else:
                    del row["deliveryErrors"]
                    self.assertEqual(trial.receiver_result(source, row["start"], row["end"])["result"], "PASS")
                self.assertEqual(monitor.read()["result"], verdict)
                row = self.report()
                self.assertEqual(monitor.read()["result"], verdict)

    def test_receiver_identity_cannot_change_at_transition(self):
        def report():
            row = self.report()
            if self.clock.now > 24 * 3600:
                row["observer"] = "replacement"
            return row

        self.assertEqual(self.run_fake(self.clock.sample, report), 2)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_receiver_identity_cannot_change_between_intervals(self):
        def report():
            row = self.report()
            if (self.folder / "72h.jsonl").exists():
                row["observer"] = "replacement"
            return row

        self.assertEqual(self.run_fake(self.clock.sample, report), 2)
        self.assertEqual(self.clock.now, 24 * 3600 + 3)
        status = json.loads((self.folder / "status.json").read_bytes())
        self.assertEqual((status["hours"], status["result"]), (72, "UNKNOWN"))

    def test_loss_between_samples(self):
        def sample(*args):
            row = self.clock.sample(*args)
            row["sink"]["lostFrames"] = 144 if self.clock.now else 0
            return row
        self.assertEqual(self.run_fake(sample), 1)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_overrun_outside_sliding_window_blocks_transition(self):
        def sample(*args):
            row = self.clock.sample(*args)
            row["timing"]["renderOverruns"] = int(self.clock.now >= 20)
            return row

        self.assertEqual(self.run_fake(sample), 1)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_monitor_failure_blocks_transition(self):
        def sample(*args):
            return dict(self.clock.sample(*args), timestamps=int(self.clock.now >= 20))

        self.assertEqual(self.run_fake(sample), 1)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_unknown_blocks_transition(self):
        self.assertEqual(
            self.run_fake(lambda *a: dict(self.clock.sample(*a), captureDrops=None)), 2
        )
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_stale_telemetry_blocks_transition(self):
        self.assertEqual(
            self.run_fake(lambda *a: dict(self.clock.sample(*a), telemetryFresh=False)),
            2,
        )
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_success_code_does_not_bypass_check(self):
        with patch.object(trial.soak, "run", return_value=0):
            self.assertEqual(self.run_fake(self.clock.sample), 2)
        self.assertFalse((self.folder / "72h.jsonl").exists())

    def test_no_gap_or_identity_change_between_trials(self):
        row = self.clock.sample(11, [1])
        with patch.object(trial, "inspect", return_value=(self.folder, self.base)):
            self.assertEqual(self.guard(row), [])
            self.clock.sleep(16)
            self.assertEqual(
                self.guard(dict(self.clock.sample(11, [1]), observer="new")),
                ["identityChanged", "coverageGap"],
            )

    def test_container_changes_and_restart(self):
        for service in trial.SERVICES:
            for value in (dict(id="another"), dict(restarts=1)):
                self.clock.sleep(1)
                copy = self.base | {service: self.base[service] | value}
                with patch.object(trial, "inspect", return_value=(self.folder, copy)):
                    self.assertEqual(
                        self.guard(self.clock.sample(11, [1])), [service + "Changed"]
                    )

    def test_docker_inspection_is_selective(self):
        rows = [
            json.dumps([s, "image", "start", 0, True, "running", *mount, None])
            for s, mount in zip(trial.SERVICES, [["/data"], ["/data"], []])
        ]
        with patch.object(trial, "docker", return_value="\n".join(rows)) as docker:
            home, containers = trial.inspect(["a", "b", "c"])
            self.assertEqual(home, Path("/data"))
            self.assertTrue(all(c["running"] for c in containers.values()))
            self.assertEqual(
                docker.call_args.args[:3], ("inspect", "--type=container", "--format")
            )

    def test_old_monitor_logs_cannot_qualify(self):
        from tools.test_check_trial import log

        self.assertEqual(trial.check(log(), 24, qualification=True)["result"], "REVIEW")

    @unittest.skipUnless(os.name == "posix", "Linux file locks")
    def test_exclusive_owner(self):
        import fcntl

        self.addCleanup(os.umask, os.umask(0o077))
        with patch.object(trial, "LOCK", self.folder / "lock"):
            with trial.LOCK.open("a") as owner:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    trial.start(None)

    @unittest.skipUnless(os.name == "posix", "Linux file locks")
    def test_running_requires_heartbeat_and_lock(self):
        import fcntl

        (self.folder / "demo").mkdir()
        trial.write(self.folder / "demo/status.json", dict(result="RUNNING", hours=24))
        log = self.folder / "demo/24h.jsonl"
        log.touch()
        os.utime(log, (100000, 100000))
        with patch.object(trial, "ROOT", self.folder), patch.object(
            trial, "LOCK", self.folder / "lock"
        ):
            with trial.LOCK.open("w") as owner:
                owner.write("demo")
                owner.flush()
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(trial.status("demo")["result"], "RUNNING")
                self.clock.sleep(16)
                self.assertEqual(trial.status("demo")["result"], "UNKNOWN")
            self.clock.now = 0
            self.assertEqual(trial.status("demo")["result"], "UNKNOWN")
