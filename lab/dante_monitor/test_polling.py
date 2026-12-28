import struct
import unittest
from types import SimpleNamespace

from conmon import Clocks
from events import Journal
from polling import CLOCK, LINK, STATS, Poller


class PollingTests(unittest.TestCase):
    def setUp(self):
        self.host = "192.0.2.2"
        self.local = "192.0.2.1"
        self.state = SimpleNamespace(devices={self.host: ("node", {})},
                                     numbers={self.host: 1}, stale=set())
        self.sent = []
        self.journal = Journal()
        self.clocks = Clocks(self.journal)
        self.ok = True
        self.corrupt = False
        self.poller = Poller(self.local, "02:00:00:00:00:01", lambda h: self.ok, self, self,
                             self.journal)

    def getsockname(self):
        return (self.local, 12345)

    def build_command(self, spec):
        opcode, size = {LINK: (19, 8), STATS: (65, 2), CLOCK: (33, 60),
                        "probe_aes67": (4102, 4), "probe_sample_rate": (129, 8),
                        "probe_encoding": (131, 8)}[spec["command"]]
        packet = struct.pack("!HHHH", 65535, 32 + size, spec["message_id"], 0)
        packet += bytes.fromhex("0200000000010000") + b"Audinate\x07:"
        packet += struct.pack("!HI", opcode, 0 if opcode == 65 else 100) + bytes(size)
        return packet if not self.corrupt else packet[:-1] + bytes([1])

    def sendto(self, msg, endpoint):
        self.sent.append((self.now, int.from_bytes(msg[26:28], "big"), endpoint))

    def parse_response(self, kind, data):
        return self.reply

    def tick(self, start, end):
        for quarter in range(start * 4, end * 4):
            self.now = quarter / 4
            self.poller.tick(self.now, self.state, self.clocks)

    def test_periods_and_backoff(self):
        self.tick(0, 66)
        self.assertTrue(all(ep == (self.host, 8700) for _, _, ep in self.sent))
        for opcode, times in [(19, [0, 30, 60]), (65, [.5, 30.5, 60.5]), (33, [5, 15, 35])]:
            self.assertEqual([t for t, op, _ in self.sent if op == opcode], times)
        self.assertEqual(self.poller.summary(1, 66)["requests"], 12)
        self.state.stale.add(self.host)
        self.tick(66, 90)
        self.assertEqual(len(self.sent), 12)
        self.state.stale.clear()
        self.tick(90, 93)
        self.assertEqual(len(self.sent), 17)

    def test_clock_priority(self):
        self.tick(0, 6)
        self.clocks.observe(1, {}, 5.2)
        self.tick(6, 15)
        self.assertEqual(self.poller.mode(1), "query")
        self.assertEqual([t for t, op, _ in self.sent if op == 33], [5, 14])
        for t in range(18, 42, 2):
            self.clocks.observe(1, {}, t)
            self.tick(t, t+2)
        self.assertEqual(self.poller.mode(1), "passive")
        self.assertEqual(self.poller.summary(1, 42)["clock_requests"], 2)

    def test_metadata_retry_only_missing_reply(self):
        from unittest.mock import patch
        self.tick(0, 2)
        self.poller.identify(1, "020000fffe000002", 2)
        with patch("polling.metadata.request", return_value=bytes(32)) as build:
            self.tick(2, 4)
            self.poller.peers[1].fields.update(manufacturer="M", model="N")
            self.tick(4, 23)
            self.assertEqual([c.args[1] for c in build.call_args_list],
                             ["make_model", "dante_model", "dante_model"])
            self.assertEqual(build.call_args.args[2], "020000000002")

    def test_fail_closed(self):
        self.ok = False
        self.tick(0, 4)
        self.ok = self.corrupt = True
        self.tick(4, 31)
        self.assertFalse(self.sent)
        self.assertGreater(self.poller.summary(1, 31)["request_errors"], 0)

    def test_statistics_and_expiry(self):
        self.tick(0, 2)
        self.reply = dict(errors_supported=True, utilization_supported=False,
                          interface_groups=[dict(selected_stats=dict(
                              cumulative_receive_errors=n, cumulative_transmit_errors=0))
                                            for n in [2, 3]])
        self.assertTrue(self.poller.observe(1, bytes(27)+bytes([64]), 3))
        self.assertEqual(self.poller.summary(1, 4)["rx_errors"], 5)
        self.assertIsNone(self.poller.summary(1, 4)["tx_bps"])
        self.assertIsNone(self.poller.summary(1, 63)["rx_errors"])
        self.assertFalse(self.poller.observe(1, bytes(28), 64))
