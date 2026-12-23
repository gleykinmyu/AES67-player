"""Exercise the packaged service in a disposable, NIC-less ARM64 guest only."""

import json
import os
from pathlib import Path
import socket
import subprocess
import time

if (
    __name__ != "__main__"
    or not Path("/run/disposable-player-vm").exists()
    or set(dict(socket.if_nameindex()).values()) != {"lo", "dummy0", "lab0"}
):
    raise RuntimeError("disposable lab0 guest required")

sock = Path("/run/player-agent/host.sock")
assert not sock.exists()


def call(op, port=9001, **fields):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(10)
        s.connect(str(sock))
        request = dict(version=1, op=op, peer="198.51.100.1", port=port, **fields)
        s.sendall(json.dumps(request).encode() + b"\n")
        with s.makefile("rb") as stream:
            reply = json.loads(stream.readline(65536))
        assert reply["version"] == 1
        return reply


def start():
    proc = subprocess.Popen(
        ["/usr/bin/python3", "-IB", "-m", "player_host.host_agent"],
        env=dict(os.environ, CONTROL_UID="0", CONTROL_GID="0", AUDIO_INTERFACES="lab0"),
    )
    for _ in range(100):
        assert proc.poll() is None
        try:
            assert call("status")["interfaces"]
            return proc
        except OSError:
            time.sleep(0.1)
    raise AssertionError("no socket")


def configured(vid):
    profiles = subprocess.check_output(
        ["nmcli", "-t", "-f", "NAME", "connection", "show"], text=True
    )
    return f"audio-lab0.{vid}" in profiles.splitlines()


def stage(vid):
    profile = dict(parent="lab0", vid=vid, address="192.0.2.4/24")
    result = call("stage", profile=profile)
    token = result["pending"]
    assert call("status")["pending"] and configured(vid)
    time.sleep(2)
    assert socket.if_nametoindex(f"lab0.{vid}")
    assert "error" in call("confirm", name=token)
    return token


proc = start()
directory = sock.parent.stat().st_ino
token = stage(30)
proc.kill()
proc.wait()
time.sleep(61)
assert not configured(30) and "lab0.30" not in dict(socket.if_nameindex()).values()
print("PASS network rollback after SIGKILL and 60s", flush=True)
proc = start()
assert sock.parent.stat().st_ino == directory
assert "error" in call("confirm", name=token, port=9002)
assert call("rollback", name=stage(31))["ok"]
assert not configured(31)
assert call("confirm", name=stage(32), port=9002)["ok"]
assert not call("status")["pending"]
assert configured(32)
assert (
    subprocess.check_output(
        [
            "nmcli",
            "-g",
            "connection.autoconnect",
            "connection",
            "show",
            "audio-lab0.32",
        ],
        text=True,
    ).strip()
    == "yes"
)
assert list(Path("/etc/NetworkManager/system-connections").glob("*lab0.32*"))
proc.terminate()
proc.wait()
print("PASS package, socket restart, cancel, confirmation, persistence", flush=True)
