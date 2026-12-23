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
from tools.check_trial import check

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


def qualify(folder, guard, player, outputs):
    for hours in (24, 72):
        log = folder / f"{hours}h.jsonl"
        write(
            folder / "status.json",
            dict(hours=hours, result="RUNNING", start=int(time.time())),
        )
        with log.open("x", encoding="utf-8") as out:
            rc = soak.run(
                out, hours * 3600, player=player, outputs=outputs, guard=guard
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
        summary = dict(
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
                    player=args.player,
                    outputs=args.output_channel,
                    start=int(time.time()),
                ),
            )
            guard = Guard(names, home, containers)
            return qualify(folder, guard, args.player, args.output_channel)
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
    parser.add_argument("--player", type=int)
    parser.add_argument(
        "--output-channel", type=int, choices=range(1, 9), action="append"
    )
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
        not args.output_channel
        or not re.fullmatch(r"[0-9a-f]{40}", args.sha or "")
        or not 1 <= (args.player or 0) <= 65535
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
