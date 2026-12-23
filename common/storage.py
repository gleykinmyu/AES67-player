import os, tempfile, hashlib, json, subprocess, shutil, uuid, re, threading
import errno
import sqlite3
import time
from collections import deque
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi import HTTPException


def need(condition):
    if not condition:
        raise HTTPException(422, "Проверьте имя, носитель и содержимое файла")


def safe_name(name):
    need(
        name
        and len(name) <= 200
        and name not in (".", "..")
        and not re.search(r"[\\/:\x00-\x1f]", name)
    )
    return name


def volume(root, storage):
    need(storage in ("ram", "media", "usb"))
    path = root / storage
    if storage == "media":
        path.mkdir(exist_ok=True)
    elif storage == "usb" and os.getenv("PLAYER_USB_LATE") == "1":
        need(not path.is_symlink())
        marker = path / "device.json"
        need(not marker.is_symlink())
        try:
            device = json.loads(marker.read_text(encoding="ascii"))
            path = path / "volume"
            expected = os.getenv("PLAYER_USB_UUID", "")
            need(
                re.fullmatch("[a-fA-F0-9-]+", expected)
                and device["uuid"] == expected
                and path.is_mount()
                and device["dev"] == path.stat().st_dev
            )
        except (OSError, KeyError, ValueError, TypeError):
            need(False)
    else:
        need(path.is_mount())
        if storage == "usb":
            uuid = os.getenv("PLAYER_USB_UUID")
            need(
                uuid
                and re.fullmatch("[a-fA-F0-9-]+", uuid)
                and os.getenv("PLAYER_USB_DEV") == str(path.stat().st_dev)
            )
    need(path.is_dir() and not path.is_symlink())
    return path


def location(root, key, storage):
    need(re.fullmatch("[a-f0-9]{64}", key))
    p = volume(root, storage) / key
    need(not p.is_symlink())
    return p


class Catalog:
    def metadata(self, key, storage, mode):
        row = self.db.execute(
            "SELECT body FROM analysis WHERE hash=? AND mode=?", (key, mode)
        ).fetchone()
        return json.loads(row[0]) if row else {}


class Library:
    def __init__(self, service):
        self.s = service
        self.root = service.home
        self._jobs = {}
        self._finished = deque()
        self._jobs_lock = threading.Lock()
        self.workers = ThreadPoolExecutor(2)

    def _prune(self, now):
        while self._finished and (
            len(self._finished) > 100 or self._finished[0][0] <= now - 86400
        ):
            _, job = self._finished.popleft()
            del self._jobs[job]

    @property
    def jobs(self):
        # Replace rows on transition, so a slow WS sender retains a stable snapshot.
        with self._jobs_lock:
            self._prune(time.monotonic())
            return self._jobs.copy()

    def update_job(self, job, status, **fields):
        with self._jobs_lock:
            if status == "queued" and len(self._jobs) - len(self._finished) >= 128:
                status = "failed"
                fields["code"] = "QUEUE_FULL"
            self._jobs[job] = dict(self._jobs.get(job, {}), status=status, **fields)
            if status in ("completed", "failed"):
                now = time.monotonic()
                self._finished.append((now, job))
                self._prune(now)
        if status == "failed" and hasattr(self.s, "monitor"):
            self.s.monitor.record("JOB_FAILED", fields.get("code", "ANALYSIS"))
        return status != "failed"

    def list(self):
        with self.s.lock:
            rows = self.s.db.execute(
                "select hash,storage,name,size from files order by name"
            ).fetchall()
            return [
                dict(
                    file=h,
                    storage=v,
                    name=n,
                    size=z,
                    analysis=self.s.metadata(h, v, "mix"),
                    used=self.users(h, v),
                )
                for h, v, n, z in rows
            ]

    def users(self, h, v):
        users = set()
        for doc in [self.s.doc.model_dump(), self.s.draft()["document"]]:
            if "players" in doc:
                for p in doc["players"]:
                    if any(t["file"] == h and t["storage"] == v for t in p["tracks"]):
                        users.add(f"P{p['id']} · {p['name']}")
                continue
            for name, show in doc["shows"].items():
                for b in show["blocks"].values():
                    if any(t["file"] == h and t["storage"] == v for t in b["tracks"]):
                        users.add(name)
        return sorted(users)

    def upload(self, name, fp, storage, expected=None):
        safe_name(name)
        need(storage in ("ram", "media", "usb"))
        monitor = getattr(self.s, "monitor", None)
        issue = "STORAGE_WRITE_" + storage.upper()
        try:
            result = self._upload(name, fp, storage, expected)
        except (OSError, sqlite3.Error) as error:
            if monitor is not None:
                monitor.flag(issue, True)
            if (
                getattr(error, "errno", None)
                in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
                or getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
            ):
                raise HTTPException(507, "Недостаточно места на накопителе") from error
            raise HTTPException(503, "Ошибка записи в хранилище") from error
        if monitor is not None:
            monitor.flag(issue, False)
        return result

    def _upload(self, name, fp, storage, expected):
        directory = volume(self.root, storage)
        sha = hashlib.sha256()
        size = 0
        path = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
                path = Path(f.name)
                while piece := fp.read(1024 * 1024):
                    size += len(piece)
                    need(size <= 2**31)
                    f.write(piece)
                    sha.update(piece)
                f.flush()
                os.fsync(f.fileno())
                identity = os.fstat(f.fileno())
            need(size)
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-format_whitelist",
                    "wav,mp3,flac,aac,mov,ogg,aiff",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=channels,sample_rate,codec_name,bits_per_sample:format=duration",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                timeout=20,
            )
            info = json.loads(result.stdout or b"{}")
            need(
                not result.returncode
                and info.get("streams")
                and info["streams"][0]["channels"] in (1, 2)
            )
            digest = sha.hexdigest()
            need(expected is None or digest == expected)
            with self.s.lock:
                dest = location(self.root, digest, storage)
                need(os.path.samestat(path.lstat(), identity))
                present = dest.exists()
                if present:
                    need(dest.is_file())
                    with dest.open("rb") as old:
                        need(hashlib.file_digest(old, "sha256").hexdigest() == digest)
                    path.unlink()
                    path = None
                published = False
                try:
                    # Reserve the DB write before publishing a new object. Undo
                    # only this upload's inode if the final commit fails.
                    with self.s.db:
                        self.s.db.execute("BEGIN IMMEDIATE")
                        self.s.db.execute(
                            "insert or ignore into files values(?,?,?,?)",
                            (digest, storage, name, size),
                        )
                        if not present:
                            path.replace(dest)
                            path = None
                            published = True
                except Exception:
                    if published and os.path.samestat(dest.lstat(), identity):
                        dest.unlink()
                    raise
            return dict(
                file=digest,
                name=name,
                storage=storage,
                info=info,
                job=self._analyse(digest, storage, "mix", dest),
            )
        finally:
            if path is not None:
                path.unlink(missing_ok=True)

    def analyse(self, key, storage, mode):
        need(mode in ("mix", "equal", "left", "right"))
        return self._analyse(key, storage, mode, location(self.root, key, storage))

    def _analyse(self, key, storage, mode, path):
        job = uuid.uuid4().hex
        if not self.update_job(job, "queued", file=key, storage=storage):
            return job

        def run():
            try:
                self.update_job(job, "running")
                if os.getenv("ANALYSE"):
                    data = json.loads(
                        subprocess.check_output(
                            [os.environ["ANALYSE"], str(path), mode], timeout=3600
                        )
                    )
                else:
                    # Windows test host has only FFmpeg CLI.
                    need(mode == "mix")
                    cmd = [
                        "ffmpeg",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-protocol_whitelist",
                        "file",
                        "-format_whitelist",
                        "wav,mp3,flac,aac,mov,ogg,aiff",
                        "-i",
                        str(path),
                        "-vn",
                        "-ar",
                        "48000",
                        "-ac",
                        "1",
                        "-f",
                        "f32le",
                        "-",
                    ]
                    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
                        total = sum(map(len, iter(lambda: p.stdout.read(65536), b"")))
                        need(not p.wait() and total)
                        data = {"frames": total // 4}
                with self.s.lock:
                    self.s.db.execute(
                        "insert or replace into analysis values(?,?,?)",
                        (key, mode, json.dumps(data)),
                    )
                self.update_job(job, "completed", result=data)
            except Exception:
                self.update_job(job, "failed")

        try:
            self.workers.submit(run)
        except RuntimeError:
            self.update_job(job, "failed")
        return job

    def change(self, key, storage, action, name, target):
        path = location(self.root, key, storage)
        if action == "copy":
            need(storage != target)
            with path.open("rb") as f:
                return self.upload(name, f, target, expected=key)
        with self.s.lock:
            if action == "rename":
                self.s.db.execute(
                    "update files set name=? where hash=? and storage=?",
                    (safe_name(name), key, storage),
                )
            elif action == "delete":
                if self.users(key, storage):
                    raise HTTPException(409, "Файл используется")
                state = self.s.state()
                if any(
                    b.get("previousMedia") == path.relative_to(self.root).as_posix()
                    for b in state.get("blocks", state.get("players", {})).values()
                ):
                    raise HTTPException(409, "Дождитесь завершения старой версии трека")
                path.unlink()
                self.s.db.execute(
                    "delete from files where hash=? and storage=?", (key, storage)
                )
            else:
                need(False)
        return {"ok": True}
