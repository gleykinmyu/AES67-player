import unittest
from cycles import InventoryState, Sessions
from events import Journal


def snapshot(code=9, errors=()):
    return {"peer": ("name", dict(rx=[dict(number=1, subscription_status_code=code)],
                                  flows=[], errors=errors))}


class Cycles(unittest.TestCase):
    def setUp(self):
        self.j = Journal()
        self.state = InventoryState(self.j)

    def kinds(self):
        return [event["kind"] for event in self.j.events]

    def test_rename_keeps_device_number_and_history(self):
        self.state.update(snapshot(), 0)
        number = self.state.numbers["peer"]
        self.state.update({"peer": ("new-name", snapshot()["peer"][1])}, 30)
        self.assertEqual(self.state.numbers["peer"], number)
        self.assertEqual(self.kinds(), ["device_seen", "device_name_changed"])

    def test_identical_and_change(self):
        for t, code in enumerate([9, 9, 0, 0]):
            self.state.update(snapshot(code), t)
        self.assertEqual(self.kinds(), ["device_seen", "routes_changed"])

    def test_partial_does_not_erase_previous(self):
        self.state.update(snapshot(), 0)
        self.state.update(snapshot(0, ["arc_rx"]), 1)
        self.assertIn("peer", self.state.stale)
        self.assertEqual(self.state.devices, snapshot())
        self.state.update(snapshot(), 2)
        self.assertFalse(self.state.stale)
        self.assertEqual(self.kinds(), ["device_seen", "inventory_partial", "inventory_recovered"])

    def test_missing_and_recovery(self):
        self.state.update(snapshot(), 0)
        self.state.update(None, 1)
        self.state.update({}, 2)
        self.state.update(snapshot(14), 3)
        self.assertEqual(self.state.failed, 1)
        self.assertEqual(self.kinds(), ["device_seen", "scan_failed", "inventory_missing",
                                        "inventory_recovered", "routes_changed"])

    def test_sap_refresh_delete_expire(self):
        sap = Sessions(self.j)
        row = dict(source_ipv4="192.0.2.1", session_id="77", message_hash=100,
                   delete=False, routable=True)
        sap.observe(row, 0)
        sap.observe(row.copy(), 10)
        self.assertFalse(sap.observe(dict(row, delete=True, message_hash=99), 20))
        sap.tick(54)
        self.assertTrue(sap.active)
        sap.tick(55)
        self.assertFalse(sap.active)
        sap.observe(row, 56)
        sap.observe(dict(row, message_hash=101), 57)
        sap.observe(dict(row, delete=True, message_hash=101), 58)
        self.assertEqual(self.kinds(), ["sap_seen", "sap_expired", "sap_seen", "sap_changed", "sap_removed"])
