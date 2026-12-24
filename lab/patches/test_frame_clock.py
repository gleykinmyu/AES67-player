"""Exercise the exact frame planner shipped in frame-clock.patch without a kernel."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


def extract_header():
    patch = Path(__file__).with_name("frame-clock.patch").read_text(encoding="utf-8")
    section = patch.split("+++ b/driver/frame_clock.h\n", 1)[1].split("\ndiff --git ", 1)[0].rstrip("\n")
    hunk, *lines = section.splitlines()
    match = re.fullmatch(r"@@ -0,0 \+1,(\d+) @@", hunk)
    if not match or len(lines) != int(match[1]) or any(not s.startswith("+") for s in lines):
        raise ValueError("Expected a single complete new-file hunk for frame_clock.h")
    return "".join(line[1:] + "\n" for line in lines)


HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include "frame_clock.h"

#define MS INT64_C(1000000)
#define UNIT INT64_C(100000)
#define START (60000 * MS)
/* Large PTP epoch, with a 32-bit RTP wrap within the test. */
#define FRAME (INT64_C(4200000000000) / (1 << 28) * (1 << 28) - 100)
#define OFFSET (START / UNIT - FRAME * 10)

/* Reproduce timerProcess at 48 samples / 48 kHz. Offset changes one
 * 100 us unit per 250 ticks. The first subsequent alignment skips or
 * repeats a frame even though each tick occurs exactly 1 ms apart. */
static void legacy(int sign)
{
    uint64_t prev = FRAME + 1;
    for (int i = 1; i <= 2500; ++i) {
        uint64_t t = (START + i * MS) / UNIT - (OFFSET + sign * (i / 250));
        uint64_t samples = t * 480 / 100;
        unsigned r = samples % 48;
        uint64_t count = r < 4 ? samples / 48 + 1 :
                         r > 44 ? samples / 48 + 2 : prev + 1;
        assert((count - prev) * 48 == (i == 2500 ? (sign > 0 ? 0u : 96u) : 48u));
        prev = count;
    }
}

static void track(int sign)
{
    struct frame_clock fc = {0};
    uint64_t now = START;
    uint32_t last = 0;
    /* Ten minutes at +/-400 ppm with a quantized offset update every
     * 250 ms, then allow the phase error to settle at nominal rate. */
    for (int i = 0; i <= 615000; ++i) {
        int ticks = i < 600000 ? i : 600000;
        int64_t ideal = START + i * MS + sign * ticks * INT64_C(400);
        int64_t offset = OFFSET + sign * (ticks / 250);
        assert(llabs((int64_t)now - ideal) < 600000);
        assert(frame_plan(&fc, now, offset));
        assert(llabs((int64_t)(fc.due - now) - MS) <= 500);
        uint64_t sac = (fc.count - 1) * 48;
        assert(sac == (uint64_t)(FRAME + i) * 48);
        uint32_t ts = (uint32_t)(sac - 48);
        if (i) assert((uint32_t)(ts - last) == 48);
        last = ts;
        now = fc.due;
    }
    assert(llabs((int64_t)now - (START + 615001 * MS + sign * 600000 * INT64_C(400))) < 2000);
}

static void disturbances(int sign)
{
    struct frame_clock fc = {0};
    struct frame_clock edge = {0};
    /* Also cover a PTP origin behind RAW with a positive offset. */
    assert(frame_plan(&edge, START, 10));
    assert(edge.count == START / MS && edge.due == START + MS);
    assert(frame_plan(&edge, edge.due + sign * 5000000, 10 + sign * 50));
    assert((int64_t)edge.due == START + 2 * MS + sign * 500);
    assert(frame_plan(&fc, START + 499999, OFFSET));
    assert(fc.count == FRAME + 1 && fc.due == START + MS);
    /* A late callback cannot move the deadline grid or skip a sample block. */
    assert(frame_plan(&fc, fc.due + 1900000, OFFSET));
    assert(fc.count == FRAME + 2 && fc.due == START + 2 * MS);
    assert(frame_plan(&fc, START + 2950000, OFFSET));
    assert(fc.count == FRAME + 3 && fc.due == START + 3 * MS);
    assert(frame_plan(&fc, fc.due, OFFSET + sign * 20));
    assert((int64_t)fc.due == START + 4 * MS + sign * 500);
    assert(!frame_plan(&fc, fc.due, OFFSET + sign * 60));
    assert(fc.due == 0);
    assert(frame_plan(&fc, START + 100 * MS + 500000, OFFSET + sign * 60));
    assert(fc.count == (uint64_t)(FRAME + 102 - sign * 6));
    assert(fc.due == START + 102 * MS);
    assert(!frame_plan(&fc, fc.due + sign * 5000001, OFFSET + sign * 60));
    assert(fc.due == 0);
    assert(frame_plan(&fc, START + 200 * MS, OFFSET));
    assert(fc.count == FRAME + 201 && fc.due == START + 201 * MS);
}

int main(void)
{
    for (int sign = -1; sign <= 1; sign += 2) {
        legacy(sign);
        track(sign);
        disturbances(sign);
    }
    return 0;
}
"""


class FrameClockTest(unittest.TestCase):
    def test_planner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frame_clock.h").write_text(extract_header(), encoding="utf-8")
            (root / "test.c").write_text(HARNESS, encoding="ascii")
            exe = root / "test.exe"
            subprocess.run(
                ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "test.c", "-o", str(exe)],
                cwd=root, check=True, timeout=60,
            )
            subprocess.run([str(exe)], cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
