import json
import socket
import struct
import tempfile
import time
import unittest
from pathlib import Path

from tools.receiver import Receiver, marker
from tools.run_trial import receiver_result


class PCM(unittest.TestCase):
    def test_channel_failures(self):
        reference = [marker(i) for i in range(1, 9)]
        r = Receiver()
        now = time.time() - 8
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rx"
            for n, case in enumerate(
                ("ok", "missing", "wrong", "swap", "drop", "hole")
            ):
                data = reference.copy()
                if case == "missing":
                    data[2] = bytes(144000)
                if case == "wrong":
                    data[2] = data[1]
                if case == "swap":
                    data[0], data[1] = data[1], data[0]
                if case == "drop":
                    data[2] = bytes(14400) + data[2][14400:]
                raw = bytearray(1152000)
                for ch, buf in enumerate(data):
                    for j in range(3):
                        raw[ch * 3 + j :: 24] = buf[j::3]
                raw = raw[216:] + raw[:216]
                before = r.errors.copy()
                for i in range(1000):
                    seq = n * 1000 + i + int(case == "hole" and i >= 500)
                    head = struct.pack("!BBHII", 128, 98, seq, 48 * seq, 1)
                    row = r.packet(
                        head + raw[1152 * i : 1152 * (i + 1)], now + n + i / 1000
                    )
                path.write_text(json.dumps(row))
                if case == "ok":
                    self.assertEqual(row["errors"], [0] * 8)
                    self.assertEqual(
                        receiver_result(path, now, now + 0.9)["result"], "PASS"
                    )
                    self.assertEqual(
                        receiver_result(path, now, now + 1)["result"], "UNKNOWN"
                    )
                elif case == "hole":
                    self.assertEqual(row["gaps"], 1)
                else:
                    self.assertGreater(sum(row["errors"]), sum(before))
                    self.assertEqual(
                        receiver_result(path, now, now + n + 0.9)["result"], "FAIL"
                    )

    def test_relative_phase_and_one_lsb_silence(self):
        r = Receiver()
        refs = [bytearray(b[:144000]) for b in r.reference]
        refs[0][:14400] = b"\x00\x00\x01" * 4800
        refs[-1] = refs[-1][14400:] + refs[-1][:14400]
        raw = bytearray(1152000)
        for ch, data in enumerate(refs):
            for j in range(3):
                raw[ch * 3 + j :: 24] = data[j::3]
        # Start inside the first channel's silence.
        raw = raw[720:] + raw[:720]
        for i in range(1000):
            header = struct.pack("!BBHII", 128, 98, i, 48 * i, 1)
            row = r.packet(header + raw[1152 * i : 1152 * (i + 1)], i / 1000)
        self.assertEqual(row["errors"], [0] * 7 + [1])

    def test_displaced_first_channel_is_not_the_reference(self):
        r = Receiver()
        raw = bytearray(1152000)
        for ch, buf in enumerate(r.reference):
            shift = 14400 if not ch else 0
            for j in range(3):
                raw[ch * 3 + j :: 24] = buf[shift + j : shift + 144000 : 3]
        for i in range(1000):
            header = struct.pack("!BBHII", 128, 98, i, 48 * i, 1)
            row = r.packet(header + raw[1152 * i : 1152 * (i + 1)], i / 1000)
        self.assertEqual(row["errors"], [1] + [0] * 7)


class Observations(unittest.TestCase):
    def setUp(self):
        from tools.receiver import Timing
        from unittest.mock import Mock

        sock = Mock()
        sock.getsockopt.return_value = 4194304
        self.t = Timing(sock)
        self.t.kernel = True

    def sample(self, kernel, read, work=0):
        anc = [(socket.SOL_SOCKET, 35, struct.pack("@qq", *divmod(kernel, 10**9)))]
        return self.t.observe(read - work, read, read, anc, 0)

    def test_slow_writer_and_kernel_stall_have_distinct_evidence(self):
        self.assertFalse(self.sample(0, 0))
        self.assertTrue(self.sample(1000000, 1460164000, 1000))
        self.assertEqual(self.t.stats["kernelUs"], 1000)
        self.assertEqual(self.t.stats["queueUs"], 1459164)
        self.assertEqual(self.t.stats["workUs"], 1460163)
        self.assertTrue(self.sample(1461164000, 1461164000))
        self.assertEqual(self.t.stats["kernelUs"], 1460164)

    def test_nanosecond_boundary_at_epoch_scale(self):
        rx = Receiver()
        now = 1798000000000000000
        for i, dt in enumerate((0, 499999999, 500000000)):
            now += dt
            payload = struct.pack("!BBHII", 128, 98, i, 48 * i, 1) + bytes(1152)
            rx.packet(payload, now / 1e9, now_ns=now)
            self.assertEqual(rx.gaps, int(i == 2))

    def test_limit_and_missing_ancillary_data(self):
        self.assertFalse(self.sample(0, 0))
        self.assertFalse(self.sample(499999999, 499999999))
        self.assertTrue(self.sample(999999999, 999999999))
        self.assertTrue(self.t.observe(10**9, 10**9, 10**9, [], 0))
        self.assertEqual(self.t.stats["missing"], 1)
        self.assertTrue(
            self.t.observe(
                10**9,
                10**9,
                10**9,
                [
                    (socket.SOL_SOCKET, 35, struct.pack("@qq", 1, 0)),
                    (socket.SOL_SOCKET, 40, struct.pack("@I", 4)),
                ],
                0,
            )
        )
        self.assertEqual(self.t.stats["drops"], 4)

    def test_publisher_does_not_block_or_overwrite_pending_report(self):
        from tools.receiver import Publisher
        from unittest.mock import patch
        from threading import Event
        import queue

        entered, release, done = Event(), Event(), Event()

        def slow(path, report):
            if report["blocks"] == 1:
                entered.set()
                release.wait(3)
            else:
                done.set()

        with patch("tools.receiver.write_report", side_effect=slow):
            writer = Publisher(Path("unused"))
            writer.submit(dict(blocks=1, timing={}))
            self.assertTrue(entered.wait(2))
            try:
                writer.submit(dict(blocks=2, timing={}))
                with self.assertRaises(queue.Full):
                    writer.submit(dict(blocks=3, timing={}))
            finally:
                release.set()
            self.assertTrue(done.wait(2))
            writer.pending.put_nowait(None)
