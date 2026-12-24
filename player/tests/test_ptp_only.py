"""Offline checks for the opt-in transport and the engine's actual shell gate."""

from contextlib import ExitStack
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from player import ptp_only as ptp


PLAYER = Path(__file__).resolve().parents[1]


class TransportTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.state = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(ptp, "STATE", self.state))
        stack.enter_context(patch.object(ptp, "VERSION", self.state / "version"))

    def test_only_loaded_frame_clock(self):
        with self.assertRaises(FileNotFoundError):
            ptp.main()
        for suffix in ("", "-fc", "-fc10", "-fc1-unknown"):
            ptp.VERSION.write_text("bondagit-2.0" + suffix)
            with self.assertRaises(RuntimeError):
                ptp.main()
            self.assertEqual((self.state / "ptp.boot").read_text(), "0 0\n")
        for suffix in ("-fc1", "-fc2"):
            ptp.VERSION.write_text("bondagit-2.0" + suffix + "\n")
            ptp.check_driver()

    def test_fc2_requires_transport_lock(self):
        ptp.VERSION.write_text("bondagit-2.0-fc2\n")
        param = self.state / "parameters/transport_state"
        self.assertFalse(ptp.driver_ready())
        param.parent.mkdir()
        for value in (b"0", b"1", b"3", b"", b"2x", b"02", b"\xff"):
            param.write_bytes(value)
            self.assertFalse(ptp.driver_ready())
        param.write_bytes(b"2\n")
        self.assertTrue(ptp.driver_ready())

        # The daemon may continue saying locked during a kernel holdover.
        results = []
        client, daemon = Mock(), Mock()
        states = iter((2, 3, 2, 2))

        def poll(*args, **kwargs):
            param.write_text(str(next(states)))
            status = "locking" if len(results) == 2 else "locked"
            return io.BytesIO(('{"status":"%s"}' % status).encode())

        client.open.side_effect = poll
        daemon.poll.side_effect = lambda: 1 if len(results) == 4 else None
        clock = Mock(CLOCK_BOOTTIME=123)
        clock.clock_gettime_ns.side_effect = [i * 10**9 for i in range(1, 5)]
        clock.time.return_value = 1000
        clock.sleep.side_effect = lambda _: results.append(
            (self.state / "ptp.boot").read_text().strip()
        )
        with patch.object(ptp, "time", clock), patch.object(
            ptp.urllib.request, "build_opener", return_value=client
        ):
            ptp.monitor(daemon)
        self.assertEqual(results, ["100 1", "0 0", "0 0", "400 1"])

    def test_wall_steps_loss_and_delay(self):
        ptp.VERSION.write_text("bondagit-2.0-fc1")
        # Calendar first jumps forward and then back, keeping PTP locked.
        wall = [100, 2000000000, 101, 102, 103, 104, 105, 106]
        stamps = [1000, 1100, 1200, 1300, 1400, 1601, 1701, 1801]
        replies = [True, True, True, False, True, True, None, True]
        client, daemon = Mock(), Mock()
        client.open.side_effect = [
            io.BytesIO(b'{"status":"locked"}' if r else b'{"status":"locking"}')
            if r is not None else TimeoutError() for r in replies
        ]
        results = []
        daemon.poll.side_effect = lambda: 1 if len(results) == len(stamps) else None
        clock = Mock(CLOCK_BOOTTIME=123)
        clock.clock_gettime_ns.side_effect = [s * 10_000_000 for s in stamps]
        clock.time.side_effect = lambda: wall[len(results)]
        clock.sleep.side_effect = lambda _: results.append((
            (self.state / "ptp.boot").read_text().strip(),
            (self.state / "ptp.lock").read_text().strip(),
        ))
        with patch.object(ptp, "time", clock), patch.object(
            ptp.urllib.request, "build_opener", return_value=client
        ):
            ptp.monitor(daemon)
        self.assertEqual(results, [
            ("1000 1", "100"), ("1100 2", "2000000000"), ("1200 3", "101"),
            ("0 0", "0"), ("1400 1", "103"), ("1601 1", "104"),
            ("0 0", "0"), ("1801 1", "106"),
        ])
        for call in clock.clock_gettime_ns.call_args_list:
            self.assertEqual(call.args, (123,))


class GateTest(unittest.TestCase):
    def test_gate(self):
        # Feed the POSIX gate synthetic files, replacing sleep and the final
        # exec only. No live driver, network, or hardware access is required.
        rows = []

        def series(n, first=1):
            for seq in range(first, first + n):
                rows.append(f"{1008 + 100 * len(rows)} {seq}")

        series(11)
        rows.append(rows[-1])  # repeated read
        series(11, 13)  # missed publication
        series(11)  # restarted producer
        for bad in ("0 0", "bad", "1 12", "999999 12", "08 12", "123 12 extra"):
            rows.append(bad)
            series(11)
        series(1, 12)
        script = (PLAYER / "ptp-only.sh").read_text(encoding="utf-8")
        script = script.replace("/data/transport/ptp.boot", "heartbeat")
        script = script.replace("/proc/uptime", "uptime")
        script = script.replace('exec /usr/local/bin/runtime "$@"',
                                'echo "started $round $1"; exit 0')
        fixture = """
round=0
sleep() {
    round=$((round+1))
    read -r line <&3 || exit 2
    echo "$line" > heartbeat
    echo "$((round+9)).08 0" > uptime
}
exec 3<rows
sleep
"""
        shell = "sh" if os.name != "nt" else os.path.join(
            os.environ["ProgramFiles"], "Git", "bin", "bash.exe"
        )
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "rows").write_bytes(("\n".join(rows) + "\n").encode())
            run = subprocess.run(
                [shell, "-s", "--", "alsa:hw:2,0"], input=(fixture + script).encode(),
                cwd=folder, capture_output=True, check=True, timeout=10,
            )
        self.assertEqual(run.stdout.splitlines()[-1], f"started {len(rows)} alsa:hw:2,0".encode())
