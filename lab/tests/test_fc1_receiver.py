"""Regression checks for the independent L24 monitor."""
import struct
import unittest

from lab.tools.fc1_receiver import Stream


def packet(n, channel=2, source=7, extra=0):
    data = bytearray(1164)
    struct.pack_into("!BBHII", data, 0, 128, 98, n % 65536,
                     (n * 48 + extra) % 2**32, source)
    if channel:
        data[12 + (channel - 1) * 3 + 47 * 24 + 2] = 1
    return data


class ReceiverTest(unittest.TestCase):
    def test_wrap_and_channels(self):
        monitor = Stream()
        for n in range(-1, 7):
            monitor.add(packet(n, n + 2), (n + 1) * 1000000, None)
        self.assertEqual(monitor.active, [1] * 8)
        self.assertEqual((monitor.seq, monitor.ts, monitor.changes), (0, 0, 0))
        self.assertEqual((monitor.early, monitor.late, monitor.longest), (0, 0, 1000000))

    def test_repeat_jump_and_loss(self):
        monitor = Stream()
        monitor.add(packet(1), 1000000, None)
        monitor.add(packet(2, extra=48), 2900000, None)
        monitor.add(packet(3), 2950000, None)
        self.assertEqual(monitor.incidents, [(2, 1, 96, False), (3, 1, 0, False)])
        self.assertEqual((monitor.seq, monitor.ts, monitor.early), (0, 2, 1))
        monitor.add(packet(5, source=8), 6000000, 1)
        monitor.add(packet(6, source=8), None, None)
        monitor.add(b"", None, None)
        self.assertEqual((monitor.seq, monitor.ts, monitor.changes), (1, 3, 1))
        self.assertEqual((monitor.late, monitor.missing, monitor.drops, monitor.invalid),
                         (1, 1, 1, 1))

    def test_no_pcm_or_source_identifier_in_report(self):
        monitor = Stream()
        for i in range(200):
            monitor.add(packet(i, 0, extra=i), i * 1000000, None)
        report = monitor.report(0, 1, False, 1)
        self.assertEqual(len(report["incidents"]), 64)
        self.assertEqual(report["ts"], 199)
        self.assertEqual(report["active"], [0] * 8)
        self.assertNotIn("previous", report)
        self.assertNotIn("stamp", report)


if __name__ == "__main__":
    unittest.main()
