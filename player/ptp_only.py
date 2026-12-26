"""Opt-in RAVENNA launcher for an isolated Linux frame-clock host."""

from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import urllib.request


VERSION = Path("/sys/module/MergingRavennaALSA/version")
STATE = Path("/transport/state")
STATUS = "http://127.0.0.1:18067/api/ptp/status"
LIVE_STATE_DRIVERS = ("bondagit-2.0-fc2.1", "bondagit-2.0-fc2.1-lab")


def check_driver():
    version = VERSION.read_text().strip()
    if version not in ("bondagit-2.0-fc1", "bondagit-2.0-fc2", *LIVE_STATE_DRIVERS):
        raise RuntimeError("Для запуска без ожидания NTP требуется совместимый драйвер Frame Clock")
    return version


def driver_ready(status):
    # The daemon refreshes its cache about every ten seconds. For fc2.1 a
    # valid reply confirms API availability only. The live kernel parameter
    # reports both loss and recovery, and expires when frame ticks stop.
    if status not in ("locked", "locking", "unlocked"):
        return False
    try:
        version = check_driver()
        if version == "bondagit-2.0-fc1":
            return status == "locked"
        if version not in LIVE_STATE_DRIVERS and status != "locked":
            return False
        return (VERSION.parent / "parameters/transport_state").read_bytes().strip() == b"2"
    except OSError:
        return False


def publish(stamp=0, sequence=0):
    # Keep the legacy wall-clock signal for older runtime images. Only
    # ptp.boot is authoritative for the new gate, even after a date change.
    for name, value in (("ptp.lock", str(int(time.time()) if stamp else 0)),
                        ("ptp.boot", f"{stamp} {sequence}")):
        tmp = STATE / (name + ".new")
        tmp.write_text(value + "\n")
        tmp.replace(STATE / name)


def monitor(daemon):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last = sequence = 0
    while daemon.poll() is None:
        try:
            with client.open(STATUS, timeout=1) as response:
                locked = driver_ready(json.load(response).get("status"))
        except (OSError, ValueError, AttributeError, HTTPException):
            locked = False
        if daemon.poll() is not None:
            return
        stamp = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 10_000_000
        if locked and stamp > 0:
            sequence = sequence + 1 if 0 < stamp - last <= 200 else 1
            last = stamp
        else:
            last = sequence = 0
        publish(last, sequence)
        time.sleep(1)


def main():
    publish()
    check_driver()
    nic = os.environ["AUDIO_IF"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[0-9]+)?", nic) or not (Path("/sys/class/net") / nic).is_dir():
        raise RuntimeError("Нет сетевого интерфейса AES67")
    os.chdir("/run/audio")
    shutil.copyfile("/config/status.json", "status.json")
    config = Path("/config/daemon.conf").read_bytes()
    Path("daemon.conf").write_bytes(config.replace(b"@NIC@", nic.encode("ascii")))
    daemon = subprocess.Popen(["aes67-daemon", "-a", "127.0.0.1", "-c", "daemon.conf"])

    def stop(*_):
        raise SystemExit(0)

    try:
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        monitor(daemon)
        return 1
    finally:
        daemon.terminate()
        publish()
        try:
            daemon.wait(timeout=5)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()


if __name__ == "__main__":
    raise SystemExit(main())
