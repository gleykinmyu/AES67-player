import json
import unittest
from tools.check_trial import check, COUNTERS


def log(hours=24, rate=1000, wraps=True, broken=False):
    for t in range(0, 3600 * hours + 1, 60):
        last = t == 3600 * hours
        row = dict.fromkeys(COUNTERS, 0)
        row.update(elapsed=t, time=t+100000, samples=1+t//10, packets=17+rate*t,
                   frame=42+48000*t, wraps=3+(rate*t*48//2**32 if wraps else 0),
                   locked=True, ready=True, rtp=True, programActive=True, signal=True,
                   complete=last, passed=True if last else None, errors=[], programErrors=[])
        if broken and t == 120:
            row["timestamps"] = 1
        yield json.dumps(row)+"\n"


class Trial(unittest.TestCase):
    def test_valid(self):
        for hours in (24, 72):
            self.assertEqual(check(log(hours), hours)["result"], "PASS")

    def test_slow(self):
        self.assertEqual(check(log(rate=100), 24)["result"], "FAIL")

    def test_wraps(self):
        self.assertEqual(check(log(72, wraps=False), 72)["result"], "FAIL")

    def test_midrun_failure(self):
        self.assertEqual(check(log(broken=True), 24)["result"], "FAIL")

    def test_truncated(self):
        self.assertEqual(check([next(log()), '{"time":'], 24)["result"], "REVIEW")

    def test_missing(self):
        self.assertEqual(check([], 72)["result"], "REVIEW")
