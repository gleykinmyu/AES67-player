import json
import unittest

from events import Journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.j = Journal()

    def kinds(self):
        return [e["kind"] for e in self.j.events]

    def test_changed_fault_is_not_recovery(self):
        for t, status in enumerate(["NO_CONNECTION", "RX_FAIL", "RX_FAIL"]):
            self.j.subscriptions(2, [[4, "error", status]], t)
        self.assertEqual(self.kinds(), ["subscription_issue", "subscription_issue"])
        self.j.subscriptions(2, [], 3)
        self.assertEqual(self.kinds()[-1], "subscription_recovered")
        self.assertEqual(self.j.events[-1]["rx"], 4)

    def test_stale_and_recovery(self):
        self.j.observe(1, {}, 0)
        self.j.tick(4.999)
        self.assertEqual(self.j.total, 0)
        self.j.tick(5)
        self.j.tick(6)
        self.j.observe(1, {}, 7)
        self.j.observe(1, {}, 8)
        self.assertEqual(self.kinds(), ["stale", "recovery"])

    def test_gap_without_tick_and_forget(self):
        self.j.observe(2, {}, 0)
        self.j.observe(2, {}, 9)
        self.j.forget(2)
        self.j.tick(60)
        self.assertEqual(self.kinds(), ["stale", "recovery"])
        self.assertEqual(self.j.events[0]["at"], 5)

    def test_traffic(self):
        for t, count in enumerate([2, 2, 3, 0, 1]):
            self.j.observe(1, dict(rx_errors=count, tx_errors=8, traffic_fresh=True), t)
        self.j.observe(1, dict(rx_errors=12, traffic_fresh=False), 5)
        self.assertEqual(self.kinds(), ["rx_errors", "tx_errors", "rx_errors", "rx_errors"])
        self.assertEqual([e["delta"] for e in self.j.events], [None, None, 1, 1])

    def test_late_dedup_and_new_epoch(self):
        for t, (count, seq, delta) in enumerate([(1, 9, None), (4, 10, 3), (4, 10, 3),
                                                (8, 11, None), (0, 12, None)]):
            path = dict(index=1, flow=4, late_fresh=True, late=count,
                        late_sequence=seq, late_delta=delta)
            self.j.observe(1, dict(paths=[path]), t)
        self.assertEqual(self.kinds(), ["late_increase"])
        self.assertEqual(self.j.events[0]["delta"], 3)

    def test_budget_transition(self):
        for t, latency in enumerate([2000, 2001, 2100, None, 2000]):
            path = dict(index=1, flow=4, budget_ns=2000000, latency_fresh=True,
                        latency_us=latency)
            self.j.observe(1, dict(paths=[path]), t)
        self.assertEqual(self.kinds(), ["over_budget", "within_budget"])

    def test_bounded_anonymous(self):
        for t in range(140):
            self.j.emit("inventory", 1, t)
        self.j.observe(1, dict(name="private", traffic_fresh=True, tx_errors=2), 141)
        self.assertEqual(len(self.j.events), 128)
        self.assertEqual(self.j.total, 141)
        self.assertEqual(self.j.events[0]["seq"], 14)
        self.assertNotIn("private", json.dumps(list(self.j.events)))


if __name__ == "__main__":
    unittest.main()
