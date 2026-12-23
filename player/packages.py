"""Portable, content-addressed show and installation packages."""

import hashlib, json, os, shutil, tempfile, zipfile, uuid
from pathlib import Path
from pydantic import BaseModel, Field, ValidationError
from common.storage import location, safe_name
from player.model import Document, Digest, Name, Key
from player.ipc import Error

MAX_BYTES = 2**31


def enqueue(service, library, fp, version, as_name):
    job = uuid.uuid4().hex
    staging = tempfile.TemporaryFile(dir=service.home)
    try:
        while piece := fp.read(1024 * 1024):
            check(staging.tell() + len(piece) <= MAX_BYTES + 2**23, "LIMIT")
            staging.write(piece)
        staging.seek(0)
        if not library.update_job(job, "queued", kind="import"):
            staging.close()
            return dict(job=job)

        def worker():
            with staging:
                library.update_job(job, "running")
                try:
                    result = import_package(
                        service, library, staging, version, True, as_name
                    )
                    library.update_job(job, "completed", version=result["version"])
                except Exception as exc:
                    library.update_job(job, "failed", code=getattr(exc, "code", "PACKAGE"))

        try:
            library.workers.submit(worker)
        except RuntimeError:
            library.update_job(job, "failed", code="PACKAGE")
            raise
    except BaseException:
        staging.close()
        raise
    return dict(job=job)


class Manifest(BaseModel):
    schemaVersion: int = 1
    show: Key | None = None
    document: Document
    files: dict[Digest, Name]
    includesMedia: bool


def dependencies(doc):
    return {
        (t.file, t.storage, t.mode)
        for s in doc.shows.values()
        for b in s.blocks.values()
        for t in b.tracks
    }


def check(ok, code="PACKAGE"):
    if not ok:
        raise Error(code)


def export_package(service, show=None, media=False):
    with service.lock:
        d = service.doc.model_copy(deep=True)
        if show:
            check(show in d.shows, "SHOW")
            d.shows = {show: d.shows[show]}
            d.routes = {show: d.routes.get(show, [])}
            d.active = {}
            d.playerId = "player"
            d.nodeId = "A"
            d.scenes = {i: d.scenes[i] for i in d.shows[show].assignments}
            mids = {
                t.id
                for b in d.shows[show].blocks.values()
                if b.kind == "messages"
                for t in b.tracks
            }
            d.messages = {k: v for k, v in d.messages.items() if k in mids}
        rows = service.db.execute("select hash,storage,name from files").fetchall()
        names = {(h, s): name for h, s, name in rows}
    sources = {h: (s, names.get((h, s), h)) for h, s, _ in dependencies(d)}
    if not show:
        for h, s, n in rows:
            sources.setdefault(h, (s, n))
    manifest = Manifest(
        show=show,
        document=d,
        files={h: v[1] for h, v in sources.items()},
        includesMedia=media,
    )
    fd, path = tempfile.mkstemp(dir=service.home, suffix=".zip")
    os.close(fd)
    try:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr("manifest.json", manifest.model_dump_json())
            total = 0
            if media:
                for h, (s, _) in sources.items():
                    p = location(service.home, h, s)
                    check(p.is_file(), "MISSING")
                    total += p.stat().st_size
                    check(total <= MAX_BYTES, "LIMIT")
                    with p.open("rb") as src:
                        check(
                            hashlib.file_digest(src, "sha256").hexdigest() == h, "HASH"
                        )
                        src.seek(0)
                        with z.open("media/" + h, "w") as out:
                            shutil.copyfileobj(src, out)
        return Path(path)
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def inspect(archive):
    items = archive.infolist()
    check(0 < len(items) <= 4097)
    check(sum(i.file_size for i in items) <= MAX_BYTES + 2**21, "LIMIT")
    check(len({i.filename for i in items}) == len(items))
    check(
        all(
            not i.is_dir()
            and not i.flag_bits & 1
            and i.compress_type in (0, 8)
            and i.external_attr >> 28 in (0, 8)
            for i in items
        )
    )
    check(archive.getinfo("manifest.json").file_size <= 2**21)
    manifest = Manifest.model_validate_json(archive.read("manifest.json"))
    check(manifest.schemaVersion == 1)
    expected = {"manifest.json"}
    if manifest.includesMedia:
        expected.update("media/" + h for h in manifest.files)
    check(set(archive.namelist()) == expected)
    check({h for h, _, _ in dependencies(manifest.document)} <= manifest.files.keys())
    for name in manifest.files.values():
        safe_name(name)
    return manifest


def import_package(service, library, fp, version, confirm=False, as_name=None):
    try:
        with tempfile.TemporaryDirectory(dir=service.home) as tmp, zipfile.ZipFile(
            fp
        ) as z:
            m = inspect(z)
            draft = service.draft()
            check(draft["version"] == version, "CONFLICT")
            doc = Document.model_validate(draft["document"])
            inc = m.document
            conflicts = []
            missing = []
            if m.show:
                check(list(inc.shows) == [m.show])
                key = as_name or m.show
                if key in doc.shows:
                    conflicts.append("SHOW")
                for field in ("scenes", "messages"):
                    for id, name in getattr(inc, field).items():
                        if getattr(doc, field).get(id) != name:
                            conflicts.append(field + "/" + str(id))
                for i, output in enumerate(inc.outputs):
                    if output.name != doc.outputs[i].name:
                        conflicts.append("output/" + str(i + 1))
                doc.shows[key] = inc.shows[m.show]
                doc.routes[key] = inc.routes.get(m.show, [])
            else:
                doc = inc
            for h in m.files:
                dst = location(service.home, h, "media")
                if dst.exists():
                    with dst.open("rb") as f:
                        check(hashlib.file_digest(f, "sha256").hexdigest() == h, "HASH")
                elif not m.includesMedia:
                    missing.append(h)
                if m.includesMedia:
                    with z.open("media/" + h) as src, (Path(tmp) / h).open("wb") as out:
                        shutil.copyfileobj(src, out)
                    with (Path(tmp) / h).open("rb") as f:
                        check(hashlib.file_digest(f, "sha256").hexdigest() == h, "HASH")
            report = dict(
                missing=missing, conflicts=conflicts, show=m.show, files=len(m.files)
            )
            if not confirm:
                return report
            if conflicts or missing:
                raise Error("DEPENDENCIES", 409)
            for show in ([doc.shows[key]] if m.show else doc.shows.values()):
                for b in show.blocks.values():
                    for track in b.tracks:
                        track.storage = "media"
            doc = Document.model_validate(doc.model_dump())
            if m.includesMedia:
                for h, name in m.files.items():
                    with (Path(tmp) / h).open("rb") as f:
                        library.upload(name, f, "media")
            return service.save(version, doc)
    except (
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        ValidationError,
        EOFError,
        RuntimeError,
    ) as e:
        raise Error("PACKAGE") from e
