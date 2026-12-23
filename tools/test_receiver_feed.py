"""Deterministic pipe tests, without accessing a network or an audio device."""

import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools import receiver_feed as feed


def sample(n=1, **fields):
    return (
        dict(
            observer="a" * 32, start=100, end=100 + n, blocks=n, errors=[0] * 8, gaps=0
        )
        | fields
    )


def wire(row):
    return (json.dumps(row) + "\n").encode()


class Relay(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "rx.json"

    def read(self):
        return json.loads(self.path.read_bytes())

    def replay(self, rows, lag=0.05):
        received = []

        def next_line(limit):
            self.assertEqual(limit, feed.MAX_LINE + 1)
            if self.path.stat().st_size:
                received.append(self.read())
            if not rows:
                return b""
            row = rows.pop(0)
            clock.return_value = row["end"] + lag
            return wire(row)

        with patch.object(feed.time, "time") as clock:
            with self.assertRaises(EOFError):
                feed.receive(
                    self.path, type("Pipe", (), {"readline": staticmethod(next_line)})()
                )
        return received

    def test_ordered_and_eof(self):
        rows = self.replay([sample(1), sample(2), sample(3)])
        self.assertEqual(rows, [sample(i, deliveryErrors=0) for i in (1, 2, 3)])
        self.assertEqual(self.read(), sample(3, deliveryErrors=1))
        with self.assertRaises(FileExistsError):
            feed.receive(self.path, io.BytesIO(wire(sample())))
        self.assertEqual(self.read()["deliveryErrors"], 1)

    def test_discontinuities_persist(self):
        rows = self.replay(
            [
                sample(2),
                sample(4),
                sample(5),
                sample(5),
                sample(6, observer="b" * 32),
                sample(1),
                sample(2, start=99),
            ]
        )
        self.assertEqual([r["deliveryErrors"] for r in rows], [1, 2, 2, 3, 4, 5, 6])

    def test_diagnostics_cannot_reset(self):
        rows = self.replay(
            [sample(1, gaps=1, errors=[1] * 8), sample(2, gaps=1), sample(3)]
        )
        self.assertEqual([r["deliveryErrors"] for r in rows], [0, 1, 2])

    def test_deadline_and_future(self):
        for i, lag in enumerate((-0.001, 0.999, 1, 2)):
            self.path = self.path.with_name(str(i))
            self.assertEqual(
                self.replay([sample()], lag)[0]["deliveryErrors"], int(lag != 0.999)
            )

    def test_slow_replace(self):
        with patch.object(
            feed.time, "time", side_effect=[101.1, 102.2, 102.21, 102.22]
        ):
            with self.assertRaises(EOFError):
                feed.receive(self.path, io.BytesIO(wire(sample())))
        self.assertEqual(self.read()["deliveryErrors"], 2)

    def test_bad_input_never_leaves_clean_result(self):
        for i, invalid in enumerate(
            (
                b"x" * (feed.MAX_LINE + 3) + b"\n",
                b"{",
                b"null\n",
                b"\xff\n",
                wire(sample(extra="not allowed")),
                wire(sample(timing={})),
                wire(sample(deliveryErrors=0)),
                wire(sample(errors=[0] * 7)),
                wire(sample(errors=[False] * 8)),
                wire(sample(blocks=True)),
                wire(sample(gaps=-1)),
                wire(sample(observer="")),
                wire(sample(start=True)),
                wire(sample(end=float("nan"))),
                wire(sample(end=float("inf"))),
                wire(sample()).replace(b"{", b'{"blocks":1,', 1),
            )
        ):
            self.path = self.path.with_name(str(i))
            with patch.object(feed.time, "time", return_value=101.1):
                with self.assertRaises((ValueError, EOFError)):
                    feed.receive(self.path, io.BytesIO(wire(sample()) + invalid))
            self.assertEqual(self.read()["deliveryErrors"], 1)

    def test_send_deduplicates_and_filters(self):
        out = io.StringIO()
        changes = iter((1, 1, 2, None))

        def advance(seconds):
            self.assertEqual(seconds, 0.05)
            n = next(changes)
            if n is None:
                self.path.unlink()
            else:
                self.path.write_bytes(wire(sample(n, timing={"local": 1})))

        with patch.object(feed.time, "sleep", side_effect=advance), patch.object(
            feed.time, "time", return_value=101.2
        ):
            with self.assertRaises(FileNotFoundError):
                feed.send(self.path, out)
        self.assertEqual(
            out.getvalue().splitlines(), [feed.compact(sample(i)) for i in (1, 2)]
        )

    def test_cli_pipe_and_disconnect(self):
        base = [sys.executable, "-B", feed.__file__]
        folder = "/dev/shm" if sys.platform == "linux" else None
        with tempfile.TemporaryDirectory(dir=folder) as d:
            src, dest = Path(d) / "source", Path(d) / "destination"
            sender = subprocess.Popen(base + ["send", src], stdout=subprocess.PIPE)
            reader = subprocess.Popen(
                base + ["receive", dest], stdin=sender.stdout, stderr=subprocess.DEVNULL
            )
            sender.stdout.close()
            try:
                start = time.time()
                for n in (1, 2):
                    time.sleep(max(0, start + n - time.time()))
                    row = sample(n, start=start, end=time.time())
                    tmp = src.with_suffix(".tmp")
                    tmp.write_bytes(wire(dict(row, timing={})))
                    tmp.replace(src)
                    while time.time() - row["end"] < 1:
                        time.sleep(0.02)
                        try:
                            data = dest.read_bytes()
                        except (FileNotFoundError, PermissionError):
                            continue
                        if data and json.loads(data) == dict(row, deliveryErrors=0):
                            break
                    else:
                        self.fail("No fresh delivered block")
                sender.terminate()
                self.assertNotEqual(reader.wait(timeout=3), 0)
                self.assertEqual(json.loads(dest.read_bytes())["deliveryErrors"], 1)
            finally:
                for child in (sender, reader):
                    if child.poll() is None:
                        child.terminate()
                    child.wait(timeout=3)


if __name__ == "__main__":
    unittest.main()
