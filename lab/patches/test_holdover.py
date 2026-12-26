"""Run the candidate's exact holdover and frame planner together."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from test_frame_clock import extract_header


HARNESS = r"""
#include <stdint.h>
#include <assert.h>
#include "frame_clock.h"
#include "holdover.h"

#define MS INT64_C(1000000)
#define START (60000 * MS)
#define FRAME ((INT64_C(1) << 42) - 100)
#define OFFSET (START / 100000 - FRAME * 10)

static void outage(int sign, int duration, int announce_only)
{
    struct holdover h = {0};
    struct frame_clock fc = {0};
    uint64_t now = START;
    uint32_t rtp = (uint32_t)((FRAME - 1) * 48);
    int64_t rate = 0, accepted = OFFSET;
    int held = 0;
    assert(!fc_tick(&h, &fc, now, OFFSET, 1));
    for (int n = 0; n < 50000; n++) {
        int missing = n > 30000 && n <= 30000 + duration;
        int announced = !announce_only || !missing;
        int64_t offset = OFFSET + sign * (n / 2500);
        if (n % 125 == 0 && (!missing || announce_only)) {
            int ok = fc_pair(&h, &fc, now, offset, announced);
            assert(ok >= 0);
            if (ok)
                accepted = offset;
            if (ok && fc.due)
                assert(fc_pair(&h, &fc, now, offset, announced) == 0);
        }
        uint64_t due = fc.due;
        assert(fc_tick(&h, &fc, now, accepted, announced));
        assert(fc.count == (uint64_t)(FRAME + n + 1));
        uint32_t ts = (uint32_t)((fc.count - 1) * 48);
        assert(ts - rtp == 48);
        rtp = ts;
        if (h.state == 3) {
            if (!held)
                rate = h.rate_q16 / 65536;
            assert(rate * sign > 10 && rate * sign < 70);
            assert(fc.due - due == (uint64_t)(MS + rate));
            held++;
        }
        now = fc.due;
    }
    assert(held > 0 && h.state == 2);
    assert(fc_pair(&h, &fc, now, OFFSET + 20 * sign + 15 * sign, 1) == -1);
}

static void timeout(void)
{
    struct holdover h = {0};
    struct frame_clock fc = {0};
    assert(fc_pair(&h, &fc, START, OFFSET, 1) == 1);
    for (uint64_t i = 0; i < FC_LIMIT_NS / MS; i++) {
        uint64_t now = START + i * MS;
        if (i && !(i % 1800))
            assert(!fc_pair(&h, &fc, now, OFFSET, 1));
        assert(fc_tick(&h, &fc, now, OFFSET, 1));
    }
    assert(!fc_tick(&h, &fc, START + FC_LIMIT_NS, OFFSET, 1));
    assert(fc_pair(&h, &fc, START + FC_LIMIT_NS, OFFSET, 1) < 0);
}

static void delayed_followup(void)
{
    struct holdover h = {0};
    struct frame_clock fc = {0};
    uint64_t last = START + FC_LIMIT_NS;
    h.loss_ns = fc_loss(-3);
    /* Do not acquire from Sync alone or trust an old two-step pair. */
    assert(fc_receive_pair(&h, &fc, START, START, OFFSET, 0) < 0);
    assert(fc_receive_pair(&h, &fc, START, START - h.loss_ns, OFFSET, 1) == 0);
    assert(!h.trusted);
    assert(fc_receive_pair(&h, &fc, START, START, OFFSET, 1) == 1);
    for (uint64_t now = START; now < last; now += MS) {
        if (now >= last - 500 * MS && !((last - now) % (125 * MS)) &&
            now != last - 125 * MS)
            assert(!fc_receive_pair(&h, &fc, now, now, OFFSET, 1));
        assert(fc_tick(&h, &fc, now, OFFSET, 1));
    }
    assert(h.state == 3 && h.confirming == 1 && h.trusted == START);
    /* Last Sync was inside the window. Follow_Up arrived too late. */
    assert(fc_receive_pair(&h, &fc, last, last - 125 * MS, OFFSET, 1) < 0);
    assert(h.trusted == START);
}

static void reports(void)
{
    assert(!fc_read_report(0, START));
    assert(!fc_report(START, 0));
    assert(!fc_report(START, 1));
    for (unsigned int state = 2; state <= 3; state++) {
        uint64_t sample = fc_report(START, state);
        assert(fc_read_report(sample, START) == state);
        assert(fc_read_report(sample, START + FC_REPORT_NS - 1) == state);
        assert(!fc_read_report(sample, START + FC_REPORT_NS));
        assert(!fc_read_report(sample, START - 1));
    }
}

static void cadence(int log_interval)
{
    struct holdover h = {0};
    struct frame_clock fc = {0};
    h.loss_ns = fc_loss(log_interval);
    for (int n = 0; n < 17000; n++) {
        uint64_t now = START + n * MS;
        if (!(n % (1000 >> (-log_interval))) && (n <= 8000 || n > 13000))
            assert(fc_pair(&h, &fc, now, OFFSET, 1) >= 0);
        assert(fc_tick(&h, &fc, now, OFFSET, 1));
        if (n <= 8000 || n >= 15000)
            assert(h.state == 2);
    }
}

int main(void)
{
    reports();
    delayed_followup();
    timeout();
    for (int i = -3; i <= 0; i++)
        cadence(i);
    for (int sign = -1; sign <= 1; sign += 2) {
        outage(sign, 1000, 0);
        outage(sign, 3000, 0);
        outage(sign, 5000, 0);
        outage(sign, 2000, 1);
    }
    return 0;
}
"""


class HoldoverTest(unittest.TestCase):
    def test_gap_code_is_separate(self):
        normal = Path(__file__).with_name("holdover.patch").read_text(encoding="latin1")
        lab = Path(__file__).with_name("holdover-gap.patch").read_text(encoding="latin1")
        self.assertIn('+MODULE_VERSION("bondagit-2.0-fc2.1");', normal)
        self.assertIn('+MODULE_VERSION("bondagit-2.0-fc2.1-lab");', lab)
        for identifier in ("test_gap_ms", "fc_ignore_until", "AES67_HOLDOVER_TEST"):
            self.assertNotIn(identifier, normal)
            self.assertIn(identifier, lab)

    def test_candidate(self):
        patch = Path(__file__).with_name("holdover.patch").read_text(encoding="latin1")
        section = patch.split("+++ b/driver/holdover.h\n")[1].split("\ndiff --git ")[0]
        header = "".join(line[1:] + "\n" for line in section.splitlines()[1:])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frame_clock.h").write_text(extract_header(), encoding="ascii")
            (root / "holdover.h").write_text(header, encoding="ascii")
            (root / "test.c").write_text(HARNESS, encoding="ascii")
            exe = root / "test.exe"
            subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-O2", "test.c", "-o", str(exe)], cwd=root, check=True, timeout=60)
            subprocess.run([str(exe)], cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
