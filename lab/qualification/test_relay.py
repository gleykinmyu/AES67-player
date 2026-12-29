"""Differential checks against the frozen relay. No hosts, network or audio."""

import io
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lab.qualification import relay
from lab.qualification.summary import summarize
from tools import receiver_feed as feed


def sample(block, **changes):
    return (
        dict(
            observer="1" * 32,
            start=100,
            end=100 + block,
            blocks=block,
            gaps=0,
            errors=[0] * 8,
        )
        | changes
    )


def wire(row):
    return (feed.compact(row) + "\n").encode()


class Diagnostic(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def replay(self, implementation, sequence):
        snapshots, events = [], []
        path = self.root / implementation.__module__
        steps = iter(sequence)

        def next_line(limit):
            if path.stat().st_size:
                snapshots.append(path.read_bytes())
            step = next(steps, b"")
            if isinstance(step, bytes):
                return step
            row, age, duration = step
            clock.return_value = row["end"] + age
            write.duration = duration
            return wire(row)

        publish = feed.publish

        def write(*args):
            clock.return_value += write.duration
            return publish(*args)

        pipe = type("Pipe", (), {"readline": staticmethod(next_line)})()
        with patch.object(feed.time, "time") as clock, patch.object(
            feed, "publish", write
        ):
            with self.assertRaises((EOFError, relay.RelayError, ValueError)):
                if implementation is feed.receive:
                    implementation(path, pipe)
                else:
                    implementation(path, pipe, events.append)
        return snapshots + [path.read_bytes()], events

    def compare(self, sequence):
        expected, _ = self.replay(feed.receive, sequence)
        actual, events = self.replay(relay.receive, sequence)
        self.assertEqual(expected, actual)
        self.assertNotIn("observer", json.dumps(events).replace("observer_changed", ""))
        return events

    def test_thresholds_and_cumulative_failures(self):
        events = self.compare(
            [
                (sample(1), 0, 0),
                (sample(2), -0.001, 0),
                (sample(3), 0.999, 0),
                (sample(4), 1, 0),
                (sample(5), 0.999, 0.002),
                (sample(6), 0.003, -0.004),
                (sample(7), 0.05, 0),
            ]
        )
        self.assertEqual(
            [x["reasons"] for x in events],
            [
                [],
                ["future_at_check"],
                [],
                ["late_at_check"],
                ["late_at_publish"],
                ["future_at_publish"],
                [],
            ],
        )
        self.assertEqual([x["deliveryErrors"] for x in events], [0, 1, 1, 2, 3, 4, 4])

    def test_all_discontinuities(self):
        rows = [
            sample(2),
            sample(4),
            sample(4),
            sample(3, gaps=1, errors=[1] * 8),
            sample(4, observer="2" * 32, start=98),
        ]
        events = self.compare([(row, 0.01, 0) for row in rows])
        self.assertEqual(
            [x["reasons"] for x in events],
            [
                ["first_block"],
                ["block_gap"],
                ["end_not_increasing", "block_repeated"],
                ["end_not_increasing", "block_reversed"],
                ["observer_changed", "start_changed", "gaps_reset", "errors_reset"],
            ],
        )
        self.assertEqual(events[-1]["deliveryErrors"], 5)

    def test_bad_stream_invalidates_last_report(self):
        for bad in (b"no newline", b"[]\n", b"x" * 1025, b"\xff\n"):
            with self.subTest(bad=bad[:5]):
                self.compare([(sample(1), 0.02, 0), bad])
                for f in (relay.receive, feed.receive):
                    path = self.root / f.__module__
                    self.assertEqual(json.loads(path.read_bytes())["deliveryErrors"], 1)
                    path.unlink()

    def test_send_is_identical_and_private(self):
        source = self.root / "rx.json"
        row = sample(1)
        source.write_bytes(wire(dict(row, timing={"private": 1})))
        data = io.StringIO()
        events = []
        with patch.object(feed.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                feed.send(source, relay.Sender(data, events.append))
        self.assertEqual(data.getvalue().encode(), wire(row))
        self.assertEqual(events[0]["block"], 1)
        self.assertNotIn("private", str(events))
        self.assertNotIn("observer", str(events))

    def test_stale_source_has_a_reason(self):
        source = self.root / "source"
        source.write_bytes(wire(sample(1)))
        events = []
        with patch.object(sys, "stdout", io.StringIO()), patch.object(
            feed.time, "sleep"
        ):
            self.assertEqual(
                relay.run("send", source, events.append), "stale_or_inconsistent"
            )
        self.assertEqual(events[-1]["reason"], "stale_or_inconsistent")

    def test_incomplete_trace_invalidates_published_result(self):
        path = self.root / "report"

        def full(_):
            raise OSError("full")

        with patch.object(feed.time, "time", return_value=101.5):
            with self.assertRaises(OSError):
                relay.receive(path, io.BytesIO(wire(sample(1))), full)
        self.assertEqual(json.loads(path.read_bytes())["deliveryErrors"], 1)

    def test_trace_is_exclusive_and_drained(self):
        path = self.root / "trace"
        log = relay.Journal(path)
        try:
            for n in range(10):
                log(dict(block=n))
        finally:
            log.close()
        with self.assertRaises(FileExistsError):
            relay.Journal(path)
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            [json.loads(x)["block"] for x in path.read_bytes().splitlines()],
            list(range(10)),
        )

    def test_wrong_directory_does_not_start_relay(self):
        report = self.root / "rx.json"
        trace = self.root / "trace"
        with patch.object(
            feed, "private_directory", side_effect=ValueError
        ), patch.object(
            sys, "argv", ["relay", "receive", str(report), str(trace)]
        ), patch.object(
            sys, "stderr", io.StringIO()
        ):
            self.assertEqual(relay.main(), 1)
        self.assertFalse(report.exists() or trace.exists())

    def test_cli_pipe(self):
        cmd = [sys.executable, "-IB", str(Path(relay.__file__).resolve())]
        with tempfile.TemporaryDirectory(
            dir="/dev/shm" if sys.platform == "linux" else None
        ) as tmp:
            source, target = Path(tmp) / "source", Path(tmp) / "target"
            tx, rx = self.root / "tx", self.root / "rx"
            with subprocess.Popen(
                cmd + ["send", source, rx],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as sender:
                try:
                    with subprocess.Popen(
                        cmd + ["receive", target, tx],
                        stdin=sender.stdout,
                        stderr=subprocess.DEVNULL,
                    ) as reader:
                        sender.stdout.close()
                        try:
                            start = time.time() - 1
                            for n in range(1, 4):
                                now = time.time()
                                row = sample(n, start=start, end=now)
                                stage = Path(tmp) / "new"
                                stage.write_bytes(wire(row))
                                stage.replace(source)
                                while time.time() - now < 1:
                                    try:
                                        result = json.loads(target.read_bytes())
                                    except (
                                        FileNotFoundError,
                                        PermissionError,
                                        ValueError,
                                    ):
                                        result = None
                                    if result == dict(row, deliveryErrors=0):
                                        break
                                    time.sleep(0.01)
                                else:
                                    self.fail("report not received")
                            source.unlink()
                            self.assertEqual(sender.wait(5), 1)
                            self.assertEqual(reader.wait(5), 1)
                        finally:
                            if reader.poll() is None:
                                reader.kill()
                finally:
                    if sender.poll() is None:
                        sender.kill()
            logs = [
                [json.loads(x) for x in p.read_bytes().splitlines()] for p in (tx, rx)
            ]
            for items in logs:
                self.assertEqual([a["block"] for a in items[1:-1]], [1, 2, 3])
                self.assertEqual(items[0]["event"], "start")
            self.assertEqual(logs[0][-1]["reason"], "eof")
            self.assertEqual(json.loads(target.read_bytes())["deliveryErrors"], 1)
            with tx.open("rb") as left, rx.open("rb") as right:
                code, report = summarize(left, right)
            self.assertEqual(code, 1)
            self.assertIn("eof после блока 3", report)
            self.assertIn("source_missing", report)


if __name__ == "__main__":
    unittest.main()
