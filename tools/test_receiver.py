import json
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
            for n, case in enumerate(("ok", "missing", "wrong", "swap", "drop", "hole")):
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
                        raw[ch*3+j::24] = buf[j::3]
                raw = raw[216:] + raw[:216]
                before = r.errors.copy()
                for i in range(1000):
                    seq = n * 1000 + i + int(case == "hole" and i >= 500)
                    head = struct.pack("!BBHII", 128, 98, seq, 48*seq, 1)
                    row = r.packet(head + raw[1152*i:1152*(i+1)], now + n + i/1000)
                path.write_text(json.dumps(row))
                if case == "ok":
                    self.assertEqual(row["errors"], [0]*8)
                    self.assertEqual(receiver_result(path, now, now+.9)["result"], "PASS")
                    self.assertEqual(receiver_result(path, now, now+1)["result"], "UNKNOWN")
                elif case == "hole":
                    self.assertEqual(row["gaps"], 1)
                else:
                    self.assertGreater(sum(row["errors"]), sum(before))
                    self.assertEqual(receiver_result(path, now, now+n+.9)["result"], "FAIL")
