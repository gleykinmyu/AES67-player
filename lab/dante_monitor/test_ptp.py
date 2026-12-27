import json
import unittest

from ptp import Ptp


def announcement(gm=1, domain=0, source=2):
    packet = bytearray(64)
    packet[:5] = bytes((11, 2, 0, 64, domain))
    packet[20:28] = bytes([source]) * 8
    packet[53:61] = bytes([gm]) * 8
    return packet


class PtpTest(unittest.TestCase):
    def test_age_and_no_identifiers(self):
        p = Ptp()
        self.assertFalse(p.summary(0)["fresh"])
        self.assertTrue(p.observe(announcement(32), 1))
        self.assertEqual(json.loads(json.dumps(p.summary(10.99))), {
            "announces": 1, "grandmasters": 1, "active_grandmasters": 1,
            "changes": 0, "domains": [0], "fresh_domains": [0],
            "fresh": True, "overflow": 0,
        })
        self.assertFalse(p.summary(11)["fresh"])
        self.assertEqual(p.summary(11)["active_grandmasters"], 0)

    def test_domain_and_source_independence(self):
        p = Ptp()
        p.observe(announcement(1, 0, 1), 0)
        p.observe(announcement(2, 1, 2), 1)
        p.observe(announcement(1, 0, 3), 2)
        self.assertEqual(p.summary(2)["changes"], 0)
        p.observe(announcement(2, 0, 3), 3)
        self.assertEqual(p.summary(3)["changes"], 1)
        self.assertEqual(p.summary(3)["grandmasters"], 2)
        self.assertEqual(p.summary(11)["fresh_domains"], [0])

    def test_filter(self):
        p = Ptp()
        for value in (b"", announcement()[:-1], announcement(0), announcement(255)):
            self.assertFalse(p.observe(value, 0))
        for index, val in ((0, 8), (1, 1), (3, 63), (3, 65)):
            data = announcement()
            data[index] = val
            self.assertFalse(p.observe(data, 0))
        self.assertEqual(p.summary(1)["announces"], 0)
        data = announcement()
        data[:4] = bytes((27, 18, 0, 68))
        self.assertTrue(p.observe(data + bytes(4), 1))

    def test_cap(self):
        p = Ptp()
        p.LIMIT = 1
        self.assertTrue(p.observe(announcement(), 0))
        self.assertFalse(p.observe(announcement(2), 1))
        self.assertTrue(p.observe(announcement(), 2))
        self.assertEqual(p.summary(2)["overflow"], 1)


if __name__ == "__main__":
    unittest.main()
