"""Optional BE-008 relay with local per-block traces. Never logs the wire payload."""

import argparse
import os
from pathlib import Path
import queue
import signal
import sys
import threading
import time

if __name__ == "__main__" and not __package__:
    # The forced SSH command runs a file with python3 -IB, outside the repo.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import receiver_feed as feed
else:
    from tools import receiver_feed as feed


def stamp():
    return dict(wallNs=time.time_ns(), monoNs=time.monotonic_ns())


def ns(seconds):
    return round(seconds * 1_000_000_000)


class Journal:
    """The relay must never wait for a disk write between receiving and publishing."""

    def __init__(self, path):
        self.queue = queue.Queue(maxsize=64)
        self.error = None
        self.stream = open(path, "xb", buffering=0, opener=self._private)
        self.worker = threading.Thread(target=self._write, daemon=True)
        self.worker.start()

    @staticmethod
    def _private(path, flags):
        return os.open(path, flags, 0o600)

    def _write(self):
        try:
            with self.stream as stream:
                while (item := self.queue.get()) is not None:
                    line = (feed.compact(item) + "\n").encode()
                    if stream.write(line) != len(line):
                        raise OSError("short trace write")
        except Exception as exc:
            self.error = exc

    def __call__(self, item):
        if self.error:
            raise OSError("trace write") from self.error
        try:
            self.queue.put_nowait(item)
        except queue.Full as exc:
            raise OSError("trace queue full") from exc

    def close(self):
        try:
            self.queue.put(None, timeout=1)
        except queue.Full as exc:
            raise OSError("trace unavailable") from exc
        self.worker.join(timeout=5)
        if self.error or self.worker.is_alive():
            raise OSError("trace incomplete") from self.error


class Sender:
    """Observe the original send() at its actual writes, not a second file poll."""

    def __init__(self, stream, record):
        self.stream = stream
        self.record = record
        self.parts = []

    def write(self, text):
        if not self.parts:
            self.start = stamp()
        self.parts.append(text)
        return self.stream.write(text)

    def flush(self):
        self.stream.flush()
        end = stamp()
        row = feed.parse("".join(self.parts).encode())
        self.parts.clear()
        self.record(
            dict(
                event="send",
                block=row["blocks"],
                endNs=ns(row["end"]),
                **self.start,
                flushedNs=end["wallNs"],
                flushNs=end["monoNs"] - self.start["monoNs"],
            )
        )


def discontinuities(old, new):
    if old is None:
        return ["first_block"] if new["blocks"] != 1 else []
    delta = new["blocks"] - old["blocks"]
    checks = (
        ("observer_changed", new["observer"] != old["observer"]),
        ("start_changed", new["start"] != old["start"]),
        ("end_not_increasing", new["end"] <= old["end"]),
        ("block_gap", delta > 1),
        ("block_repeated", delta == 0),
        ("block_reversed", delta < 0),
        ("gaps_reset", new["gaps"] < old["gaps"]),
        ("errors_reset", any(x < y for x, y in zip(new["errors"], old["errors"]))),
    )
    return [key for key, failed in checks if failed]


class RelayError(Exception):
    pass


def receive(path, source, record):
    """Match RC1's checks and atomic publication, adding no fields to rx.json."""
    with path.open("xb"):
        pass
    previous = None
    failures = 0
    try:
        while True:
            data = source.readline(feed.MAX_LINE + 1)
            arrived = stamp()
            if not data:
                raise RelayError("eof")
            if len(data) > feed.MAX_LINE:
                raise RelayError("oversized")
            if not data.endswith(b"\n"):
                raise RelayError("partial")
            row = feed.parse(data)
            ordered = feed.contiguous(previous, row)
            checked = time.time()
            valid = ordered and 0 <= checked - row["end"] < 1
            failures += int(not valid)
            old, previous = previous, row
            before = time.monotonic_ns()
            try:
                published = feed.publish(path, row, failures)
                duration = time.monotonic_ns() - before
                if valid and not 0 <= published - row["end"] < 1:
                    failures += 1
                    feed.publish(path, row, failures)
            except OSError as exc:
                raise RelayError("publish_error") from exc
            reasons = []
            if not ordered:
                reasons = discontinuities(old, row)
            if not 0 <= checked - row["end"] < 1:
                reasons.append(
                    "future_at_check" if checked < row["end"] else "late_at_check"
                )
            elif valid and not 0 <= published - row["end"] < 1:
                reasons.append(
                    "future_at_publish" if published < row["end"] else "late_at_publish"
                )
            record(
                dict(
                    event="receive",
                    block=row["blocks"],
                    endNs=ns(row["end"]),
                    **arrived,
                    checkedNs=ns(checked),
                    publishedNs=ns(published),
                    writeNs=duration,
                    deliveryErrors=failures,
                    reasons=reasons,
                    gaps=row["gaps"],
                    errors=row["errors"],
                )
            )
    finally:
        if previous is not None:
            try:
                feed.publish(path, previous, failures + 1)
            except OSError:
                path.unlink(missing_ok=True)
                raise


def terminate(*_):
    raise RelayError("terminated")


def run(mode, path, record):
    reason = "source_error"
    record(dict(event="start", reason=mode, **stamp()))
    try:
        if mode == "send":
            feed.send(path, Sender(sys.stdout, record))
        else:
            receive(path, sys.stdin.buffer, record)
    except RelayError as exc:
        reason = str(exc)
    except KeyboardInterrupt:
        reason = "interrupted"
    except (ValueError, OverflowError, RecursionError) as exc:
        reason = {
            "stale or inconsistent block": "stale_or_inconsistent",
            "oversized report": "oversized",
        }.get(str(exc), "invalid")
    except FileNotFoundError:
        reason = "source_missing" if mode == "send" else "io_error"
    except BrokenPipeError:
        reason = "broken_pipe"
    except OSError:
        reason = "io_error"
    finally:
        record(dict(event="stop", reason=reason, **stamp()))
    return reason


def main():
    parser = argparse.ArgumentParser(
        description="Локальный журнал доставки блоков BE-008"
    )
    parser.add_argument(
        "mode", choices=["send", "receive"], help="отправка с RX или приём на TX"
    )
    parser.add_argument(
        "path", type=Path, help="сводка rx.json в закрытом каталоге tmpfs"
    )
    parser.add_argument("trace", type=Path, help="новый локальный журнал JSONL")
    args = parser.parse_args()
    try:
        feed.private_directory(args.path)
        if args.path.resolve() == args.trace.resolve():
            parser.error("Для журнала нужен отдельный файл")
        log = Journal(args.trace)
        try:
            signal.signal(signal.SIGTERM, terminate)
            reason = run(args.mode, args.path, log)
        finally:
            log.close()
    except (OSError, ValueError):
        print("Ошибка каталога или журнала диагностики", file=sys.stderr)
        return 1
    print(f"Доставка остановлена ({reason})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
