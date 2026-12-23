"""Host-side supervisor for one uninterrupted 24 h then 72 h sender trial."""

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from player import soak
from tools.check_trial import check, sink_error

SERVICES = ("engine", "control", "aes67")
ROOT = Path("/var/lib/aes67-qualification")
LOCK = Path("/run/aes67-qualification/owner")
INSPECT = (
    "[{{json .Id}},{{json .Image}},{{json .State.StartedAt}},"
    "{{.RestartCount}},{{.State.Running}},{{json .State.Status}},"
    '{{range .Mounts}}{{if eq .Destination "/data"}}{{json .Source}},{{end}}{{end}}null]'
)


def docker(*args):
    try:
        return subprocess.run(
            ["/usr/bin/docker", "--host=unix:///var/run/docker.sock", *args],
            capture_output=True,
            timeout=3,
            check=True,
            text=True,
        ).stdout
    except subprocess.SubprocessError:
        raise OSError("DOCKER_UNAVAILABLE") from None


def inspect(names):
    lines = docker("inspect", "--type=container", "--format", INSPECT, *names)
    containers = {}
    homes = []
    for service, line in zip(SERVICES, lines.splitlines(), strict=True):
        cid, image, started, restarts, running, status, source, *tail = json.loads(line)
        if service != "aes67":
            if not source or tail != [None]:
                raise ValueError("DATA_MOUNT")
            homes.append(source)
        containers[service] = dict(
            id=cid,
            image=image,
            started=started,
            restarts=restarts,
            running=running is True and status == "running",
        )
    if homes[0] != homes[1]:
        raise ValueError("DATA_MOUNT")
    return Path(homes[0]), containers


class Guard:
    def __init__(self, names, home, containers):
        self.names, self.home, self.containers = names, home, containers
        self.sink = None
        self.identity = self.last = self.overruns = None

    def __call__(self, sample):
        errors = []
        home, containers = inspect(self.names)
        if home != self.home:
            errors.append("mountChanged")
        for service in SERVICES:
            if containers[service] != self.containers[service]:
                errors.append(service + "Changed")
        identity = sample["engine"], sample["observer"], sample["revision"]
        if self.identity is None:
            self.identity = identity
        if self.identity != identity:
            errors.append("identityChanged")
        error = sink_error(self.sink, sample.get("sink"))
        if error:
            errors.append(error)
        self.sink = sample.get("sink")
        count = (sample.get("timing") or {}).get("renderOverruns")
        if type(count) is not int or count < 0:
            errors.append("coverageGap")
        elif self.overruns is None:
            self.overruns = count
        elif self.overruns != count:
            errors.append("renderOverruns")
        now = time.monotonic()
        if now - sample["sampleTime"] > 4 or (
            self.last is not None and now - self.last > 15
        ):
            errors.append("coverageGap")
        self.last = now
        return errors


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf-8") as out:
        print(json.dumps(obj, allow_nan=False), file=out)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def receiver_result(path, start, end):
    """Read only the independent host's cumulative report, never infer it from TX."""
    return _receiver_report(path, start, end, live=False)


def _receiver_report(path, start, end, *, live):
    try:
        row = json.loads(path.read_bytes())
        a, b = row["start"], row["end"]
        errors = row["errors"]
        now = time.time()
        delivery = row.get("deliveryErrors", None if live else 0)
        if (
            not isinstance(errors, list) or len(errors) != 8
            or not isinstance(row["observer"], str) or not row["observer"].strip()
            or any(
                type(n) is not int or n < 0
                for n in (*errors, row["gaps"], row["blocks"], delivery)
            )
            or row["blocks"] == 0
            or type(a) not in (int, float) or type(b) not in (int, float)
            or not (0 < a < b <= now + .25 and a <= start)
            or (end is not None and not start <= end <= b)
            or abs(row["blocks"] - (b - a)) > 1 + .001 * (b - a)
        ):
            return {"result": "UNKNOWN"}
        result = dict(
            result="FAIL" if any(errors) or row["gaps"] or delivery else "PASS",
            **{k: row[k] for k in ("observer", "start", "end", "errors", "gaps", "blocks")},
        )
        if live:
            result["deliveryErrors"] = delivery
            # One second of PCM per block plus strictly less than one second in transit.
            if now - b >= 2 and result["result"] == "PASS":
                return {"result": "UNKNOWN"}
        return result
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return {"result": "UNKNOWN"}


class ReceiverGuard:
    """One cumulative observer across both windows, including their boundary."""

    def __init__(self, path, begin):
        self.path, self.begin = path, begin
        self.last = None

    def read(self, end=None):
        prev = self.last
        if prev and prev["result"] != "PASS":
            return prev
        row = _receiver_report(self.path, self.begin, end, live=True)
        if prev and row["result"] == "PASS":
            dt = row["end"] - prev["end"]
            count = row["blocks"] - prev["blocks"]
            if (
                row["observer"] != prev["observer"] or row["start"] != prev["start"]
                or dt < 0 or count < 0 or (dt == 0) != (count == 0)
                # Compare two whole-block boundaries, not a partial start block.
                or abs(count - dt) >= 1
            ):
                row = {"result": "UNKNOWN"}
        self.last = row
        return row


def qualify(folder, guard, player, outputs, receiver=None):
    receiver = receiver or folder / "receiver.json"
    coverage = ReceiverGuard(receiver, time.time())

    def combined(sample):
        errors = guard(sample)
        row = coverage.read()
        sample["receiver"] = {k: v for k, v in row.items() if k != "observer"}
        if row["result"] != "PASS":
            # Stop the incomplete TX interval without attributing RX loss to the sender.
            errors.extend(("coverageGap", "receiver" + row["result"]))
        return errors

    for hours in (24, 72):
        log = folder / f"{hours}h.jsonl"
        write(
            folder / "status.json",
            dict(hours=hours, result="RUNNING", start=int(time.time())),
        )
        with log.open("x", encoding="utf-8") as out:
            rc = soak.run(
                out, hours * 3600, player=player, outputs=outputs, guard=combined
            )
            os.fsync(out.fileno())
        with log.open(encoding="utf-8") as source:
            report = check(source, hours, qualification=True)
        now = time.time()
        fresh = 0 <= now - report.get("lastUnix", 0) <= 15
        if rc == 2:
            verdict = "UNKNOWN"
        elif rc == 1 or report["result"] == "FAIL":
            verdict = "FAIL"
        elif rc == 0 and report["result"] == "PASS" and fresh:
            verdict = "PASS"
        else:
            verdict = "UNKNOWN"
        sender = verdict
        rx = {"result": "UNKNOWN"}
        if coverage.last and coverage.last["result"] != "PASS":
            rx = coverage.last
            verdict = rx["result"]
        elif sender == "PASS" and coverage.last:
            # Wait for the first full receiver block covering the final sender sample.
            time.sleep(3)
            rx = coverage.read(now)
            verdict = rx["result"]
        elif sender == "PASS":
            verdict = "UNKNOWN"
        summary = dict(sender=sender, receiver=rx,
            hours=hours, result=verdict, monitor=rc, check=report, fresh=fresh
        )
        write(folder / f"{hours}h.json", summary)
        if verdict != "PASS" or hours == 72:
            write(folder / "status.json", summary)
        if verdict != "PASS":
            return 1 if verdict == "FAIL" else 2
    return 0


def start(args):
    import fcntl

    os.umask(0o077)
    with LOCK.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = ROOT / args.run
        folder.mkdir()
        lock.seek(0)
        lock.truncate()
        lock.write(args.run)
        lock.flush()

        def interrupted(*_):
            raise InterruptedError

        signal.signal(signal.SIGTERM, interrupted)
        try:
            # The older pilot uses a separate container; never overlap it.
            running = docker("ps", "--format", "{{.Names}} {{.Command}}", "--no-trunc")
            if any(
                line.split()[0] in ("player-stage6-music", "player-sender-trial")
                or "player.soak" in line
                for line in running.splitlines()
                if line.strip()
            ):
                raise ValueError("OTHER_TRIAL")
            names = [getattr(args, service) for service in SERVICES]
            if len(set(names)) != len(names):
                raise ValueError("CONTAINERS")
            home, containers = inspect(names)
            for service, container in containers.items():
                image = getattr(args, service + "_image")
                if not container["running"] or (image and container["image"] != image):
                    raise ValueError("BASELINE")
            os.environ["PLAYER_HOME"] = str(home)
            write(
                folder / "manifest.json",
                dict(
                    sha=args.sha,
                    containers=containers,
                    players=args.sources,
                    outputs=list(range(1, 9)),
                    start=int(time.time()),
                ),
            )
            guard = Guard(names, home, containers)
            return qualify(folder, guard, tuple(args.sources), list(range(1, 9)), args.receiver)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            reason = str(exc)
            if reason not in {
                "DATA_MOUNT",
                "DOCKER_UNAVAILABLE",
                "OTHER_TRIAL",
                "CONTAINERS",
                "BASELINE",
            }:
                reason = type(exc).__name__
            write(folder / "status.json", dict(result="UNKNOWN", reason=reason))
            return 2


def status(run):
    import fcntl

    folder = ROOT / run
    result = json.loads((folder / "status.json").read_text(encoding="utf-8"))
    if result["result"] == "RUNNING":
        log = folder / f"{result['hours']}h.jsonl"
        age = time.time() - log.stat().st_mtime
        result["ageSeconds"] = round(age, 2)
        active = False
        if LOCK.is_file():
            with LOCK.open() as owner:
                try:
                    fcntl.flock(owner, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    active = owner.read() == run
        if not active or not 0 <= age <= 15:
            result["result"] = "UNKNOWN"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--sha")
    parser.add_argument("--sources", type=int, nargs=8)
    parser.add_argument("--receiver", type=Path)
    for service in SERVICES:
        parser.add_argument("--" + service, default=f"aes67-v1-{service}-1")
        parser.add_argument("--" + service + "-image")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.run):
        parser.error("Недопустимое имя прогона")
    if args.status:
        try:
            result = status(args.run)
        except (KeyError, OSError, ValueError):
            result = {"result": "UNKNOWN"}
        print(json.dumps(result, indent=2))
        return {"PASS": 0, "FAIL": 1, "RUNNING": 3}.get(result["result"], 2)
    if (
        not args.sources or not args.receiver or not args.receiver.is_file()
        or not re.fullmatch(r"[0-9a-f]{40}", args.sha or "")
        or len(set(args.sources)) != 8 or not all(1 <= i <= 65535 for i in args.sources)
    ):
        parser.error("Проверьте SHA коммита и номер плеера")
    for service in SERVICES:
        name = getattr(args, service)
        image = getattr(args, service + "_image")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]+", name):
            parser.error("Проверьте имя контейнера")
        if image and not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            parser.error("Требуется полный локальный ID образа sha256")
    try:
        return start(args)
    except (FileExistsError, BlockingIOError):
        print("Уже идёт проверка или каталог занят", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
