"""Offline worker checks. No device input, network or configuration."""
import json
import struct
import subprocess
import time
from pathlib import Path


def check(binary, fds=()):
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, pass_fds=fds) as proc:
        def ask(kind, **args):
            print(json.dumps(dict(kind=kind, **args)), file=proc.stdin, flush=True)
            return json.loads(proc.stdout.readline())

        assert not ask("heartbeat", hex="ff")["ok"]
        assert not ask("sap", hex="00")["ok"]
        assert ask("status", code=15, rx=0)["status"]["severity"] == "error"
        assert ask("status", code=9, rx=0)["status"]["state"] == "connected"
        top = dict(inventory_family="legacy", complete=True,
                   capacity=dict(base_receive_flow_capacity=16, network_interface_count=2,
                                 resource_extension_offset=0),
                   flows=[dict(flow_number=4, latency_nanoseconds=2000000)])
        for seq, count in [(1, 0), (2, 3)]:
            words = [16, 0x8001, 4, 4, seq, 0, 0, 42,
                     28, 0x8003, 4, 12, seq, 0, 1, 3, 24, 0, 0, 48000, 0, 58,
                     24, 0x8004, 4, 8, seq, 0, 1, 3, 20, 0, 0, count]
            data = bytearray(32) + struct.pack("!34H", *words)
            struct.pack_into("!HH", data, 0, 0xfffe, len(data))
            data[15] = 1
            row = ask("heartbeat", hex=data.hex(), topology=top)
            path = row["paths"][0]
            assert path["flow"] == 4 and path["late"] == count and row["clock_ppb"] == 42
        assert path["late_delta"] == 3 and path["late_increase"] == 3
        time.sleep(5.1)
        stale = ask("refresh")["devices"][0]
        assert not stale["rx_fresh"] and not stale["clock_fresh"]
        print("offline_checks_ok")


if __name__ == "__main__":
    check(str(Path(__file__).resolve().with_name("monitor")))
