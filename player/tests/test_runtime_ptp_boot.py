"""Linux only. Set PLAYER_TEST_RUNTIME to the runtime binary built with ALSA."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from player.ipc import Error, call


@unittest.skipUnless(
    sys.platform == "linux" and os.getenv("PLAYER_TEST_RUNTIME"),
    "Requires a Linux runtime binary and ALSA null",
)
class RuntimeLockTest(unittest.TestCase):
    def test_lock_sources(self):
        binary = Path(os.environ["PLAYER_TEST_RUNTIME"]).resolve(strict=True)
        for mode in ("1", "0"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as home:
                transport = Path(home) / "transport"
                transport.mkdir()
                wall = transport / "ptp.lock"
                boot = transport / "ptp.boot"
                with patch.dict(os.environ, PLAYER_HOME=home, PLAYER_PTP_ONLY=mode):
                    process = subprocess.Popen([binary, "alsa:null"], cwd=home)
                    try:
                        for _ in range(100):
                            self.assertIsNone(process.poll())
                            try:
                                call("status")
                                break
                            except Error:
                                time.sleep(0.05)
                        else:
                            self.fail("Runtime did not start")

                        def check(locked):
                            state = call("status")
                            self.assertEqual(
                                state["ptp"], "locked" if locked else "unknown"
                            )
                            self.assertEqual(state["ready"], locked)

                        wall.write_text(f"{int(time.time())}\n")
                        check(mode == "0")
                        cs = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 10_000_000
                        for record in (
                            f"{cs} 0\n",
                            f"{cs} 1 extra\n",
                            f"{cs + 6000} 1\n",
                            f"{cs - 201} 1\n",
                            "0 0\n",
                            "bad\n",
                        ):
                            boot.write_text(record)
                            check(mode == "0")
                        wall.write_text("0\n")
                        boot.write_text(f"{cs} 1\n")
                        check(mode == "1")
                    finally:
                        process.terminate()
                        process.wait(timeout=5)
