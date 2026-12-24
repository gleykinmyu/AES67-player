"""Start the transport once the host clock has settled. Linux LP64 only."""

import ctypes
import os
import time


def synchronized():
    # Read-only adjtimex (modes=0). Only its return code is needed.
    if ctypes.sizeof(ctypes.c_long) != 8:
        raise RuntimeError("Нужен 64-разрядный Linux")
    buf = (ctypes.c_long * 64)()
    rc = ctypes.CDLL(None, use_errno=True).adjtimex(ctypes.byref(buf))
    if rc < 0:
        raise OSError(ctypes.get_errno(), "adjtimex")
    return 0 <= rc < 5  # TIME_ERROR also covers STA_UNSYNC.


def sample():
    before = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    mono = time.monotonic_ns()
    after = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    if after - before > 50_000 or not synchronized():
        return None
    return (before + after) // 2, mono


def settled(samples):
    previous = None
    start = None
    for current in samples:
        if current is None:
            previous = start = None
            continue
        raw, mono = current
        if previous is not None:
            dt = raw - previous[0]
            error = abs(mono - previous[1] - dt)
            if not 900_000_000 <= dt <= 1_500_000_000 or error * 10_000 > dt:
                start = None
        if start is None:
            start = raw
        previous = current
        if raw - start >= 5_000_000_000:
            return True
    return False


def samples():
    while True:
        yield sample()
        time.sleep(1)


if __name__ == "__main__":
    print("Ожидание синхронизации часов Linux", flush=True)
    if settled(samples()):
        print("Часы стабильны, запуск RAVENNA", flush=True)
        os.execv("/bin/bash", ["bash", "/transport/run.sh"])
