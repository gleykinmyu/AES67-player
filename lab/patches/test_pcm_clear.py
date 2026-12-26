"""Compile both sides of pcm-clear.patch against an instrumented ALSA stub."""

from pathlib import Path
import subprocess
import tempfile
import unittest


def callbacks(after):
    patch = Path(__file__).with_name("pcm-clear.patch").read_text(encoding="ascii")
    lines = patch.split("@@\n", 1)[1].splitlines()
    body = "\n".join(line[1:] for line in lines if line.startswith((" ", "+" if after else "-")))
    # Only a separator comment lies between the two context hunks.
    return body[:body.rindex("}") + 1]


STUB = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define nullptr NULL
#define MTAL_DP(...) ((void)0)
#define MAX_NUMBEROFINPUTS 64u
#define MAX_NUMBEROFOUTPUTS 64u
static int32_t ring[64 * RINGBUFFERSIZE + 1];
static int held, playback, absent;
static uint32_t length;
static unsigned char silence;
struct frontend {
    void (*lock_capture_buffer)(void *);
    void (*unlock_capture_buffer)(void *);
    void (*lock_playback_buffer)(void *);
    void (*unlock_playback_buffer)(void *);
    uint32_t (*get_capture_buffer_size_in_frames)(void *);
    uint32_t (*get_playback_buffer_size_in_frames)(void *);
    void *(*get_capture_buffer)(void *);
    void *(*get_playback_buffer)(void *);
};
struct TManager {
    struct frontend *m_alsa_driver_frontend;
    void *m_pALSAChip;
    uint32_t m_NumberOfInputs, m_NumberOfOutputs;
};
static void lock(void *p) { assert(p == ring && !held); held = 1; }
static void unlock(void *p) { assert(p == ring && held); held = 0; }
static uint32_t frames(void *p) { assert(p == ring && (!FIXED || held)); return length; }
static void *get(void *p) { assert(p == ring && held); return absent ? NULL : p; }
static unsigned char get_live_in_mute_pattern(struct TManager *m, unsigned i)
{ assert(!playback && m && i == 0); return silence; }
static unsigned char get_live_out_mute_pattern(struct TManager *m, unsigned i)
{ assert(playback && m && i == 0); return silence; }
"""

MAIN = r"""
static void exercise(unsigned channels, unsigned frames_used, unsigned char pattern)
{
    struct frontend front = {lock, unlock, lock, unlock, frames, frames, get, get};
    struct TManager m = {&front, ring, playback ? 0 : channels, playback ? channels : 0};
    memset(ring, 0x73, sizeof ring);
    length = frames_used;
    silence = pattern;
    if (playback)
        MuteOutputBuffer(&m);
    else
        MuteInputBuffer(&m);
    assert(!held);
    if (!FIXED) {
        /* RTP consumes each packet before the ALSA tick replaces its slot.
         * With 1920 frames, channel 8 can retain 40 packets on reopen. */
        for (unsigned packet = 0; packet < 40; packet++)
            for (unsigned sample = 0; sample < 48; sample++)
                assert(ring[7 * RINGBUFFERSIZE + packet * 48 + sample] == 0x73737373);
        assert(!ring[0]);
        return;
    }
    /* Check every plane, its unused tail, and an extra end sentinel. */
    for (unsigned i = 0; i < sizeof ring / sizeof *ring; i++) {
        unsigned c = i / RINGBUFFERSIZE;
        int muted = !absent && c < 64 && c < channels && i % RINGBUFFERSIZE < frames_used;
        assert(ring[i] == (muted ? pattern * 0x01010101 : 0x73737373));
    }
}

int main(void)
{
    for (playback = 0; playback <= 1; playback++) {
        exercise(64, 1920, 0);
        if (!FIXED)
            continue;
        exercise(8, 1920, 0);
        exercise(64, RINGBUFFERSIZE, 0x55);
        exercise(1, 48, 0);
        exercise(8, 0, 0);
        exercise(0, 1920, 0);
        exercise(65, RINGBUFFERSIZE + 1, 0);
        absent = 1;
        exercise(8, 1920, 0);
        absent = 0;
    }
    return 0;
}
"""


class PcmClearTest(unittest.TestCase):
    def test_capture_and_playback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for fixed in (0, 1):
                source = STUB + callbacks(fixed) + MAIN
                (root / "test.c").write_text(source, encoding="ascii")
                for stride in (48 * 64 * 8, 48 * 64 * 16):
                    with self.subTest(fixed=fixed, stride=stride):
                        exe = root / "test.exe"
                        subprocess.run(
                            ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                             f"-DFIXED={fixed}", f"-DRINGBUFFERSIZE={stride}",
                             "test.c", "-o", str(exe)], cwd=root, check=True, timeout=60,
                        )
                        subprocess.run([str(exe)], cwd=root, check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
