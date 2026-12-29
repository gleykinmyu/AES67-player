"""Clock probes tested with synthetic timestamps and local child processes only."""

import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from lab.qualification import clock_probe as clock


def node(offset, outward, back, phase=0):
    rows = []
    for index in range(clock.PAIRS):
        sent = 100_000 * (index + 1) + phase
        rows.append((sent, sent + outward + offset, sent + outward + back))
    return Mock(ping=Mock(side_effect=rows))


class ClockBounds(unittest.TestCase):
    def test_asymmetric_paths_and_sign(self):
        for delta in (1500, 0, -2100):
            tx = node(10_000, 40, 20)
            rx = node(10_000 + delta, 30, 300, 10_000)
            self.assertEqual(
                clock.measure(tx, rx),
                dict(
                    event="clock", wallNs=410_040, lowNs=delta - 340, highNs=delta + 50
                ),
            )

    def test_intersection_and_contradiction(self):
        self.assertEqual(clock.bounds([(1, 10, 8), (10, 15, 11)]), (4, 5))
        with self.assertRaisesRegex(clock.Invalid, "inconsistent"):
            clock.bounds([(1, 10, 8), (10, 21, 11)])
        with self.assertRaisesRegex(clock.Invalid, "slow_sample"):
            clock.measure(node(0, 1, 2), node(0, 1, 2, clock.MAX_SPAN_NS))

    def test_timeout_step_bad_response_and_eof(self):
        q = queue.SimpleQueue()
        probe = clock.Probe(queue.SimpleQueue(), q)
        with self.assertRaisesRegex(clock.Invalid, "timeout"):
            probe.ping(timeout=0)
        q.put((1, 3, b"2 100 120 101\n"))
        self.assertEqual(probe.ping(), (1, 120, 3))
        q.put((4, 6, b"3 200 3000000 201\n"))
        with self.assertRaisesRegex(clock.Invalid, "clock_step"):
            probe.ping()
        for response in (b"garbage", b"3 201 221 202\n", b"", b"5 10 10 10"):
            q.put((10, 12, response))
            with self.assertRaisesRegex(clock.Invalid, "response"):
                probe.ping()

    def test_profile_validation(self):
        for alias in ("-p", "a b", "x;date", "user@host"):
            with self.assertRaisesRegex(clock.Invalid, "profile"):
                clock.command(alias)
        argv = clock.command("node_tx")
        for flag in (
            "BatchMode=yes",
            "StrictHostKeyChecking=yes",
            "ClearAllForwardings=yes",
        ):
            self.assertIn(flag, argv)

    def test_local_pipe_only_and_private_new_log(self):
        argv = [sys.executable, "-IBu", "-c", clock.REMOTE]
        with tempfile.TemporaryDirectory() as folder, patch.object(
            clock, "command", return_value=argv
        ):
            path = Path(folder) / "probe.jsonl"
            # Synthetic replies keep this test independent of the OS wall
            # clock resolution. Exercise the real pipe protocol separately.
            with clock.connection("sample") as probe:
                self.assertIsNotNone(probe.last)
            expected = dict(event="clock", wallNs=1, lowNs=-3, highNs=4)
            with patch.object(clock, "measure", return_value=expected):
                self.assertEqual(clock.record("first", "second", path, 1, 1), 0)
            self.assertEqual(json.loads(path.read_text()), expected)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                clock.record("first", "second", path, 1, 1)
            self.assertEqual(json.loads(path.read_text()), expected)

    def test_error_is_sanitized(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            clock, "connection", side_effect=OSError("private details")
        ):
            path = Path(folder) / "log"
            self.assertEqual(clock.record("first", "second", path, 1, 1), 1)
            self.assertEqual(
                json.loads(path.read_text()),
                dict(event="clock_error", reason="connection"),
            )


if __name__ == "__main__":
    unittest.main()
