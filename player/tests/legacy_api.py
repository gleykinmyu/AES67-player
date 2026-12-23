"""Exercise the retired API against legacy data only in regression tests."""

from fastapi import Request, UploadFile
from fastapi.responses import FileResponse
from common.auth import Credentials, Scope, check
from common.storage import need
from player.ipc import Error
from player.model import Document, Schedule


def create():
    from player.web import create as factory

    return factory(False)


def register(legacy, legacy_api, service, auth, library, monitor, request_key):
    @legacy.post("/auth/tokens")
    def issue(scope: Scope):
        need(scope.scenes <= service.doc.scenes.keys())
        return auth.issue(scope)

    def send(req, scene, kind, action, value):
        allowed = auth.permission(req, True)
        return service.command(scene, kind, action, value, allowed, request_key(req))

    @legacy_api.post("/schedule")
    def schedule(req: Request, body: Schedule):
        allowed = auth.permission(req, True)
        return service.schedule(body, allowed, request_key(req))

    @legacy_api.post("/scenes/{scene}/messages/{message}/play")
    def message(req: Request, scene: int, message: int):
        return send(req, scene, "messages", "play", message)

    @legacy_api.post("/scenes/{scene}/{kind}/{action}")
    def command(req: Request, scene: int, kind: str, action: str, value: float = 1):
        need(kind in ("music", "messages"))
        return send(req, scene, kind, action, value)

    @legacy.post("/outputs/{channel}/{action}")
    def output(req: Request, channel: int, action: str, value: float):
        return send(req, channel, "output", action, value)

    @legacy.put("/draft")
    def save(version: int, doc: Document):
        return service.save(version, doc)

    @legacy.post("/apply")
    def apply(version: int, confirm: bool = False):
        return service.apply(version, confirm)

    @legacy.post("/installation/reset")
    def reset_installation(
        version: int, revision: int, credentials: Credentials, confirm: bool = False
    ):
        check(confirm and auth.verify(credentials.password.get_secret_value()))
        with service.lock:
            if version != service.draft()["version"] or revision != service.rev:
                raise Error("CONFLICT", 409)
            if Document.model_validate(service.draft()["document"]) != service.doc:
                raise Error("PENDING_DRAFT", 409)
            previous = service.doc
            clean = Document(playerId=previous.playerId, nodeId=previous.nodeId)
            service.save(version, clean)
            try:
                result = service.apply(version + 1, True)
            except Exception:
                if service.rev == revision:
                    service.save(version + 1, previous)
                raise
            with auth.lock:
                auth.store({})
            monitor.record("INSTALLATION_RESET", "ok")
            return dict(**result, previous=revision)

    @legacy.post("/showfiles/{key}/activate")
    def activate(key: str, scene: int, version: int, confirm: bool = False):
        return service.activate(key, scene, version, confirm)

    @legacy.get("/revisions")
    def revisions():
        return [
            r[0]
            for r in service.db.execute(
                "select id from revisions where confirmed=1 order by id desc"
            )
        ]

    @legacy.post("/revisions/{rev}/restore")
    def restore(rev: int, version: int):
        row = service.db.execute(
            "select body from revisions where id=? and confirmed=1", (rev,)
        ).fetchone()
        need(row)
        return service.save(version, Document.model_validate_json(row[0]))

    @legacy.get("/packages")
    def export_package(show: str | None = None, media: bool = False):
        from player.packages import export_package
        from starlette.background import BackgroundTask

        path = export_package(service, show, media)
        return FileResponse(
            path,
            media_type="application/zip",
            filename="show.zip" if show else "installation.zip",
            background=BackgroundTask(path.unlink, missing_ok=True),
        )

    @legacy.post("/packages")
    def import_package(
        file: UploadFile,
        version: int,
        confirm: bool = False,
        as_name: str | None = None,
        background: bool = False,
    ):
        from player.packages import import_package, enqueue

        if background:
            need(confirm)
            return enqueue(service, library, file.file, version, as_name)

        return import_package(service, library, file.file, version, confirm, as_name)

    @legacy.post("/backup/restore")
    def recover(doc: Document, version: int):
        return service.save(version, doc)
