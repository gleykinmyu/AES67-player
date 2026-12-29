"""Optional out-of-band clock bounds for two existing OpenSSH profiles."""

import argparse
from contextlib import contextmanager
import json
import os
import queue
import re
import shlex
import subprocess
import threading
import time

# The wall reading lies between two remote monotonic timestamps. On Linux a
# step changes CLOCK_REALTIME - CLOCK_MONOTONIC, unlike a common frequency slew.
REMOTE = """import sys,time
for line in sys.stdin:
    a = time.monotonic_ns()
    wall = time.time_ns()
    b = time.monotonic_ns()
    print(line.strip(), a, wall, b, flush=True)
"""
PAIRS = 7
MAX_SPAN_NS = 1_000_000_000


class Invalid(Exception):
    pass


def command(alias):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", alias):
        raise Invalid("profile")
    return [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ConnectTimeout=8",
        alias,
        "python3 -IBu -c " + shlex.quote(REMOTE),
    ]


def exchange(proc, requests, replies):
    # Keep both the pipe write and the bounded read off the deadline thread.
    while (token := requests.get()) is not None:
        try:
            before = time.perf_counter_ns()
            proc.stdin.write(token + b"\n")
            proc.stdin.flush()
            line = proc.stdout.readline(129)
            after = time.perf_counter_ns()
        except (OSError, ValueError):
            replies.put(None)
            return
        replies.put((before, after, line))


class Probe:
    def __init__(self, requests, replies):
        self.requests = requests
        self.replies = replies
        self.seq = 0
        self.last = None

    def ping(self, timeout=1):
        self.seq += 1
        token = str(self.seq).encode("ascii")
        self.requests.put(token)
        try:
            answer = self.replies.get(timeout=timeout)
        except queue.Empty:
            raise Invalid("timeout") from None
        if answer is None:
            raise Invalid("connection")
        before, after, line = answer
        if not re.fullmatch(
            token + rb" [0-9]{1,20} [0-9]{1,20} [0-9]{1,20}\r?\n", line
        ):
            raise Invalid("response")
        a, wall, b = map(int, line.split()[1:])
        if not 0 < a <= b or wall <= 0 or after <= before:
            raise Invalid("timestamp")
        if self.last:
            prev_a, prev_wall, prev_b = self.last
            # Allow sampling granularity, but reject a clock step even if a
            # slow link would make the local round-trip bounds overlap.
            delta = wall - prev_wall
            if a < prev_b or not a - prev_b - 1000 <= delta <= b - prev_a + 1000:
                raise Invalid("clock_step")
        self.last = a, wall, b
        return before, wall, after


@contextmanager
def connection(alias):
    proc = subprocess.Popen(
        command(alias),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    requests, replies = queue.SimpleQueue(), queue.SimpleQueue()
    worker = threading.Thread(
        target=exchange, args=(proc, requests, replies), daemon=True
    )
    worker.start()
    try:
        probe = Probe(requests, replies)
        probe.ping(timeout=12)  # Exclude SSH setup from the bound.
        yield probe
    finally:
        requests.put(None)
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=3)
        worker.join(timeout=1)
        proc.stdin.close()
        proc.stdout.close()


def bounds(samples):
    # No symmetry assumption. For a constant offset from the local reference
    # each remote timestamp must have been taken within its round trip.
    low = max(wall - after for _, wall, after in samples)
    high = min(wall - before for before, wall, _ in samples)
    if low > high:
        raise Invalid("inconsistent")
    return low, high


def measure(tx, rx):
    pairs = [(tx.ping(), rx.ping()) for _ in range(PAIRS)]
    span = pairs[-1][1][2] - pairs[0][0][0]
    if not 0 < span <= MAX_SPAN_NS:
        raise Invalid("slow_sample")
    txs, rxs = zip(*pairs)
    a, b = bounds(txs)
    c, d = bounds(rxs)
    return dict(event="clock", wallNs=txs[PAIRS // 2][1], lowNs=c - b, highNs=d - a)


def record(tx_alias, rx_alias, path, count, interval):
    with open(
        path, "x", encoding="utf8", opener=lambda p, f: os.open(p, f, 0o600)
    ) as log:
        try:
            if tx_alias == rx_alias:
                raise Invalid("profile")
            with connection(tx_alias) as tx, connection(rx_alias) as rx:
                for i in range(count):
                    if i:
                        time.sleep(max(0, due - time.monotonic()))
                    due = time.monotonic() + interval
                    print(json.dumps(measure(tx, rx)), file=log, flush=True)
        except (Invalid, OSError, subprocess.SubprocessError) as error:
            reason = str(error) if isinstance(error, Invalid) else "connection"
            print(
                json.dumps(dict(event="clock_error", reason=reason)),
                file=log,
                flush=True,
            )
            return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="Оценка разности времени RX минус TX")
    parser.add_argument("tx", help="SSH-профиль передатчика")
    parser.add_argument("rx", help="SSH-профиль приёмника")
    parser.add_argument("log", help="Новый локальный файл JSONL")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--interval", type=int, default=10, help="Период в секундах")
    args = parser.parse_args()
    if args.count < 1 or not 1 <= args.interval <= 86400:
        parser.error("Нужны положительное число серий и интервал от 1 до 86400 с")
    try:
        return record(args.tx, args.rx, args.log, args.count, args.interval)
    except OSError:
        parser.error("Не удалось создать или записать журнал")


if __name__ == "__main__":
    raise SystemExit(main())
