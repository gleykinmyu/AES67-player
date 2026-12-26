"""Offline checks for the opt-in transport and the engine's actual shell gate."""

from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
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
        for suffix in ("", "-fc", "-fc10", "-fc1-unknown", "-fc2.1-extra"):
            ptp.VERSION.write_text("bondagit-2.0" + suffix)
            with self.assertRaises(RuntimeError):
                ptp.main()
            self.assertEqual((self.state / "ptp.boot").read_text(), "0 0\n")
        for suffix in ("-fc1", "-fc2", "-fc2.1", "-fc2.1-lab"):
            ptp.VERSION.write_text("bondagit-2.0" + suffix + "\n")
            ptp.check_driver()

    def test_legacy_fc2_requires_both_locks(self):
        ptp.VERSION.write_text("bondagit-2.0-fc2\n")
        param = self.state / "parameters/transport_state"
        param.parent.mkdir()
        param.write_text("2\n")
        self.assertTrue(ptp.driver_ready("locked"))
        for status in ("unlocked", "locking"):
            self.assertFalse(ptp.driver_ready(status))
        param.write_text("3\n")
        self.assertFalse(ptp.driver_ready("locked"))

    def test_fc21_requires_transport_lock(self):
        ptp.VERSION.write_text("bondagit-2.0-fc2.1\n")
        param = self.state / "parameters/transport_state"
        self.assertFalse(ptp.driver_ready("locked"))
        param.parent.mkdir()
        for value in (b"0", b"1", b"3", b"", b"2x", b"02", b"\xff"):
            param.write_bytes(value)
            self.assertFalse(ptp.driver_ready("locked"))
        param.write_bytes(b"2\n")
        self.assertTrue(ptp.driver_ready("locked"))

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
        # The cache can still report locking after the kernel has recovered.
        self.assertEqual(results, ["100 1", "0 0", "300 1", "400 2"])

    def test_fc21_live_http_cache_and_failure(self):
        ptp.VERSION.write_text("bondagit-2.0-fc2.1-lab\n")
        param = self.state / "parameters/transport_state"
        param.parent.mkdir()
        param.write_text("2\n")
        cases = [
            (200, b'{"status":"locked"}', "100 1"),
            (200, b'{"status":"unlocked"}', "200 2"),
            (200, b'{"status":"locking"}', "300 3"),
            (503, b'{"status":"locked"}', "0 0"),
            (200, b'{"status":"error"}', "0 0"),
            (200, b'{"status":null}', "0 0"),
            (200, b'{}', "0 0"),
            (200, b'not-json', "0 0"),
            (200, b'{"status":"locked"}', "900 1"),
        ]
        replies = iter(cases)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/api/ptp/status":
                    self.send_error(404)
                    return
                code, body, _ = next(replies)
                self.send_response(code)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        results = []
        daemon, clock = Mock(), Mock(CLOCK_BOOTTIME=123)
        daemon.poll.side_effect = lambda: 1 if len(results) == len(cases) else None
        clock.clock_gettime_ns.side_effect = lambda _: (len(results) + 1) * 10**9
        clock.time.return_value = 1000
        clock.sleep.side_effect = lambda _: results.append(
            (self.state / "ptp.boot").read_text().strip()
        )
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}/api/ptp/status"
            try:
                with patch.object(ptp, "time", clock), patch.object(ptp, "STATUS", url):
                    ptp.monitor(daemon)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(results, [expected for _, _, expected in cases])

    def test_fc21_daemon_exited_during_poll(self):
        ptp.VERSION.write_text("bondagit-2.0-fc2.1\n")
        param = self.state / "parameters/transport_state"
        param.parent.mkdir()
        param.write_text("2\n")
        ptp.publish()
        daemon = Mock()
        daemon.poll.side_effect = [None, 1]
        with patch.object(ptp.urllib.request, "build_opener") as client:
            client.return_value.open.return_value = io.BytesIO(b'{"status":"locked"}')
            ptp.monitor(daemon)
        self.assertEqual((self.state / "ptp.boot").read_text(), "0 0\n")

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
