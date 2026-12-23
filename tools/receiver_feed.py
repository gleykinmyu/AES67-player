"""One-way JSONL relay. The operator provides the pipe and private tmpfs directories."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time

FIELDS = {"observer", "start", "end", "blocks", "gaps", "errors"}
MAX_LINE = 1024


def private_directory(path):
    if sys.platform != "linux":
        return
    directory = path.parent.stat()
    device = f"{os.major(directory.st_dev)}:{os.minor(directory.st_dev)}"
    if directory.st_uid != os.getuid() or directory.st_mode & 0o077:
        raise ValueError("private directory required")
    with open("/proc/self/mountinfo", encoding="utf8", errors="replace") as mounts:
        if not any(
            line.split()[2] == device and " - tmpfs " in line for line in mounts
        ):
            raise ValueError("tmpfs required")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def parse(data, *, local=False):
    row = json.loads(data.decode("utf8"), object_pairs_hook=unique)
    if not isinstance(row, dict):
        raise ValueError("object required")
    if local and "timing" in row:
        # Detailed local diagnostics must not cross the pipe.
        if not isinstance(row.pop("timing"), dict):
            raise ValueError("timing")
    if row.keys() != FIELDS:
        raise ValueError("schema")
    if not isinstance(row["observer"], str) or not re.fullmatch(
        "[0-9a-f]{32}", row["observer"]
    ):
        raise ValueError("observer")
    a, b = row["start"], row["end"]
    if (
        not all(type(v) in (int, float) and math.isfinite(v) for v in (a, b))
        or not 0 < a < b
    ):
        raise ValueError("clock")
    if not isinstance(row["errors"], list) or len(row["errors"]) != 8:
        raise ValueError("channels")
    if (
        not all(
            type(v) is int and 0 <= v < 2**63
            for v in (row["blocks"], row["gaps"], *row["errors"])
        )
        or not row["blocks"]
    ):
        raise ValueError("counters")
    return row


def compact(row):
    return json.dumps(row, separators=(",", ":"), allow_nan=False)


def send(path, output):
    previous = None
    retry = False
    while True:
        try:
            with path.open("rb") as src:
                data = src.read(65537)
        except FileNotFoundError:
            if previous is not None:
                raise
        except PermissionError:
            # Windows may briefly deny a reader while replacing a file.
            if os.name != "nt" or retry:
                raise
            retry = True
        else:
            retry = False
            if len(data) > 65536:
                raise ValueError("oversized report")
            row = parse(data, local=True)
            if previous is not None and row["blocks"] == previous["blocks"]:
                if row != previous or time.time() - row["end"] >= 2:
                    raise ValueError("stale or inconsistent block")
            else:
                print(compact(row), file=output, flush=True)
                previous = row
        time.sleep(0.05)


def publish(path, row, failures):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        tmp.write(compact(dict(row, deliveryErrors=failures)))
    try:
        for attempt in range(6):
            try:
                os.replace(tmp.name, path)
                return time.time()
            except PermissionError:
                if os.name != "nt" or attempt == 5:
                    raise
                time.sleep(0.01)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def contiguous(old, new):
    if old is None:
        return new["blocks"] == 1
    return (
        new["observer"] == old["observer"]
        and new["start"] == old["start"]
        and new["end"] > old["end"]
        and new["blocks"] == old["blocks"] + 1
        and new["gaps"] >= old["gaps"]
        and all(x >= y for x, y in zip(new["errors"], old["errors"]))
    )


def receive(path, source):
    # Reserve this run's name exclusively. Until the first report there is no
    # valid JSON, and a restart can never reset the cumulative error counter.
    with path.open("xb"):
        pass
    previous = None
    failures = 0
    try:
        while True:
            data = source.readline(MAX_LINE + 1)
            if not data or len(data) > MAX_LINE or not data.endswith(b"\n"):
                raise EOFError("partial or closed feed")
            row = parse(data)
            valid = contiguous(previous, row) and 0 <= time.time() - row["end"] < 1
            failures += int(not valid)
            previous = row
            delivered = publish(path, row, failures)
            if valid and not 0 <= delivered - row["end"] < 1:
                # Include time spent in local serialization and atomic replace.
                failures += 1
                publish(path, row, failures)
    finally:
        if previous is not None:
            try:
                publish(path, previous, failures + 1)
            except OSError:
                path.unlink(missing_ok=True)
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("send", "receive"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        private_directory(args.path)
        if args.mode == "send":
            send(args.path, sys.stdout)
        else:
            receive(args.path, sys.stdin.buffer)
    except (EOFError, OSError, ValueError, OverflowError, RecursionError):
        print(
            "Доставка сводки прервана. Проверьте канал и каталог прогона.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
