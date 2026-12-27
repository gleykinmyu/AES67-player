import json
import unittest

from conmon import Clocks, reference
from events import Journal


GM = "0011223344556677"
OTHER = "8899aabbccddeeff"
SDP = {"ptp_reference": "ptp=IEEE1588-2008:00-11-22-33-44-55-66-77:0",
       "ptp_domain_token": "0"}


class ConMonTests(unittest.TestCase):
    def setUp(self):
        self.clocks = Clocks(Journal())
        self.status = dict(status_supported=True, ptpv2_grandmaster_identity=GM,
                           ptpv2_domain=0)

    def test_reference(self):
        self.assertEqual(reference(SDP), (GM, 0))
        for audio in ({}, dict(SDP, ptp_reference=None),
                      dict(SDP, ptp_reference="ptp=IEEE1588-2008:00-11:0"),
                      dict(SDP, ptp_reference="local")):
            with self.subTest(audio=audio):
                self.assertIsNone(reference(audio))

    def test_compare_both_fields(self):
        c = self.clocks
        c.observe(1, self.status, 0)
        self.assertIs(c.match(1, reference(SDP), 1), True)
        self.assertIs(c.match(1, (OTHER, 0), 1), False)
        self.assertIs(c.match(1, (GM, 1), 1), False)
        self.assertIsNone(c.match(1, None, 1))
        self.assertIsNone(c.match(2, (GM, 0), 1))

    def test_extended_zero_domain(self):
        self.clocks.observe(1, dict(self.status, extended_ptpv2_domain=0, ptpv2_domain=2), 1)
        self.assertIs(self.clocks.match(1, (GM, 0), 2), True)

    def test_expiry_and_recovery(self):
        c = self.clocks
        c.observe(1, self.status, 2)
        self.assertIs(c.summary(1, 11.99)["fresh"], True)
        self.assertIs(c.summary(1, 12)["fresh"], False)
        self.assertIsNone(c.match(1, (GM, 0), 12))
        c.observe(1, dict(self.status, ptpv2_grandmaster_identity=OTHER), 15)
        self.assertIs(c.match(1, (OTHER, 0), 16), True)
        self.assertEqual(c.summary(1, 16)["samples"], 2)

    def test_summary_hides_identifiers(self):
        self.clocks.observe(1, dict(self.status, ptpv2_device_identity=OTHER), 2)
        output = json.dumps(self.clocks.summary(1, 3)).lower().replace("-", "").replace(":", "")
        for token in (GM, OTHER):
            self.assertNotIn(token, output)

    def test_transition_journal(self):
        c = self.clocks
        c.observe(1, self.status, 1)
        c.observe(1, self.status, 2)
        c.tick(12)
        c.tick(13)
        c.observe(1, dict(self.status, ptpv2_domain=1), 14)
        self.assertEqual([e["kind"] for e in c.journal.events],
                         ["clock_status_seen", "clock_status_stale",
                          "clock_status_recovered", "clock_reference_changed"])
        c.forget(1)
        self.assertIsNone(c.match(1, (GM, 1), 15))


if __name__ == "__main__":
    unittest.main()
