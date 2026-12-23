from collections import deque
import os, asyncio, time, hashlib, threading
from common.diagnostics import Monitor
from pathlib import Path
from typing import Literal
from contextlib import asynccontextmanager
from fastapi import (
    FastAPI,
    APIRouter,
    Request,
    Response,
    WebSocket,
    UploadFile,
    HTTPException,
    Depends,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse, FileResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from common.auth import Auth, Credentials, Scope, PlayerScope, check
from common.storage import Library, location, need, volume
from common.host_client import request as agent
from player.service import Service
from player.model import Document, Schedule
from player.control_v2 import Control, Order, Recall, Selection
from player.model_v2 import Installation, Showfile
from player.ipc import Error, call


class Snapshots:
    """One in-flight read per application, for full cookie sessions only."""

    def __init__(self, read, events=False):
        self.read = read
        self.history = deque(maxlen=2048) if events else None
        self.cursor = None
        self.task = None
        self.until = 0

    async def fetch(self):
        if self.history is None:
            return await asyncio.to_thread(self.read)
        since = self.cursor[1] if self.cursor else 0
        data = await asyncio.to_thread(self.read, since=since)
        if self.cursor and self.cursor[0] != data["engine"]:
            self.history.clear()
        self.cursor = data["engine"], data["seq"]
        self.history.extend(data["events"])
        return data

    async def get(self, cursor=None):
        now = time.monotonic()
        if self.task is None or (self.task.done() and now >= self.until):
            self.until = now + 0.05
            self.task = asyncio.create_task(self.fetch())
        data = dict(await asyncio.shield(self.task))
        if self.history is not None:
            seq = data["seq"]
            start = cursor[1] if cursor else seq
            events = [e for e in self.history if start < e["seq"] <= seq]
            data["resync"] = bool(
                cursor and (cursor[0] != data["engine"] or seq - start != len(events))
            )
            data["events"] = [] if data["resync"] else events
        return data


def create(v2=None):
    if v2 is None:
        v2 = os.getenv("PLAYER_V2", "1") == "1"
    if v2:
        from player.mqtt_v2 import Broker, Bridge, persist, load
    else:
        from player.mqtt import Broker, Bridge, persist, load
    root = Path(os.getenv("PLAYER_HOME", ".")).resolve()
    service = Control(root) if v2 else Service(root)
    auth = Auth(root, v2=v2)
    library = Library(service)
    monitor = service.monitor = Monitor(root)
    mqtt_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(app):
        app.state.bridges = (
            [] if os.environ.get("PLAYER_DEMO") == "1" else load(service)
        )
        if v2:
            service.mqtt_bridges = app.state.bridges
        for b in app.state.bridges:
            b.start()
        watcher = threading.Thread(
            target=monitor.loop, args=(service, app.state.bridges), daemon=True
        )
        watcher.start()
        yield
        monitor.stop.set()
        watcher.join(2)
        with mqtt_lock:
            for b in app.state.bridges:
                b.close()
        library.workers.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(
        title="Управление AES67", version="2.0" if v2 else "1.0", lifespan=lifespan
    )
    app.state.service = service
    snapshots = Snapshots(service.state, events=v2)
    app.state.auth = auth
    api = APIRouter(prefix="/api/v2" if v2 else "/api/v1")

    def admin(req: Request):
        # Never elevate a scoped bearer request using an ambient admin cookie.
        check(not req.headers.get("authorization"))
        return auth.session(req)

    def host(op, **fields):
        check(os.getenv("PLAYER_DEMO") != "1")
        return agent(op, **fields)

    private = APIRouter(dependencies=[Depends(admin)])
    legacy = APIRouter() if v2 else private
    legacy_api = APIRouter() if v2 else api

    @app.exception_handler(Error)
    async def on_error(req, e):
        return JSONResponse(
            {
                "code": e.code,
                "detail": "Проверьте состояние, версию и параметры команды",
            },
            status_code=e.status,
        )

    @app.exception_handler(RequestValidationError)
    async def validation(req, e):
        return JSONResponse(
            {
                "code": "VALIDATION",
                "detail": "Некорректные параметры",
                "fields": [x["loc"] for x in e.errors()],
            },
            422,
        )

    @api.post("/auth/login")
    def login(req: Request, response: Response, body: Credentials):
        try:
            reply = auth.login(req, response, body)
        except HTTPException:
            monitor.record("LOGIN", "denied")
            raise
        monitor.record("LOGIN", "ok")
        return reply

    @private.get("/auth/session")
    def session(req: Request):
        return {"csrf": admin(req)["csrf"]}

    @private.get("/auth/sessions")
    def sessions(req: Request):
        with auth.lock:
            return [
                dict(
                    id=v["id"],
                    ip=v["ip"],
                    client=v["client"],
                    current=k == req.cookies.get("sid"),
                    idle=int(time.monotonic() - v["last"]),
                )
                for k, v in list(auth.sessions.items())
                if auth.valid(k)
            ]

    @private.delete("/auth/sessions/{key}")
    def revoke(key: str):
        with auth.lock:
            for k, v in list(auth.sessions.items()):
                if key == v["id"]:
                    auth.sessions.pop(k)

    @private.post("/auth/logout")
    def logout(req: Request, res: Response):
        auth.sessions.pop(req.cookies.get("sid"), None)
        res.delete_cookie("sid")

    @private.post("/auth/password")
    def password(old: Credentials, new: Credentials):
        check(auth.verify(old.password.get_secret_value()))
        auth.change(new.password.get_secret_value())

    @legacy.post("/auth/tokens")
    def issue(scope: Scope):
        need(scope.scenes <= service.doc.scenes.keys())
        return auth.issue(scope)

    @private.get("/auth/tokens")
    def tokens():
        return list(auth.tokens.values())

    @private.delete("/auth/tokens/{key}")
    def revoke_token(key: str):
        auth.revoke(key)

    @api.get(
        "/state",
        description=(
            "В полном состоянии outputs содержит измерения выходов. "
            "pre.peak — пик до фейдера, preLimiterPeak — после фейдера и Mute "
            "(отсутствует у ранних Runtime), post.peak — после лимитера и защиты. "
            "Пики линейные, единица соответствует 0 дБFS. "
            "reduction — максимальная доля ослабления за блок. "
            "В режиме Bypass не интерпретировать её как работу лимитера."
            if v2
            else None
        ),
    )
    def state(req: Request):
        return service.state(auth.permission(req))

    def request_key(req):
        key = req.headers.get("idempotency-key", "")
        need(len(key) <= 128)
        if key:
            key = (
                hashlib.sha256(
                    (req.headers.get("authorization") or req.cookies["sid"]).encode()
                ).hexdigest()
                + ":"
                + key
            )
        return key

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

    @private.post("/stopAll")
    def stop():
        return call("stopAll")

    @private.get("/draft")
    def draft():
        return service.draft()

    @legacy.put("/draft")
    def save(version: int, doc: Document):
        return service.save(version, doc)

    @legacy.post("/apply")
    def apply(version: int, confirm: bool = False):
        return service.apply(version, confirm)

    @private.get("/installation")
    def active():
        return service.doc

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

    @private.get("/files")
    def files():
        return library.list()

    @private.post("/files")
    def upload(file: UploadFile, storage: str = "media"):
        return library.upload(file.filename, file.file, storage)

    @private.get("/files/{key}")
    def download(key: str, storage: str = "media"):
        path = location(root, key, storage)
        need(path.is_file())
        return FileResponse(
            path,
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @private.post("/files/{key}/{action}")
    def edit(
        key: str,
        action: str,
        storage: str = "media",
        name: str = "",
        target: str = "media",
        mode: str = "mix",
    ):
        if action == "analyse":
            return {"job": library.analyse(key, storage, mode)}
        return library.change(key, storage, action, name, target)

    @private.get("/jobs")
    def jobs():
        return library.jobs.copy()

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

    @private.get("/backup")
    def backup():
        return Response(
            service.doc.model_dump_json(),
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=installation.json"},
        )

    @legacy.post("/backup/restore")
    def recover(doc: Document, version: int):
        return service.save(version, doc)

    if v2:

        @private.post("/backup/restore")
        def restore_backup(revision: int, version: int, doc: Installation):
            return service.restore_backup(revision, version, doc)

        @private.post("/device/action")
        def device_action(
            action: Literal[
                "restart-control",
                "restart-engine",
                "restart-aes67",
                "reboot",
                "poweroff",
                "eject-usb",
            ],
            confirm: bool,
            credentials: Credentials,
        ):
            check(confirm and auth.verify(credentials.password.get_secret_value()))
            if action == "eject-usb":
                with service.lock:
                    state = service.state()
                    if any(
                        (voice := state["players"].get(str(p.id)))
                        and voice["status"] in ("playing", "paused")
                        and any(t.storage == "usb" for t in p.tracks)
                        for p in service.doc.players
                    ) or any(
                        job.get("storage") == "usb"
                        and job["status"] in ("queued", "running")
                        for job in library.jobs.copy().values()
                    ):
                        raise Error("USB_BUSY", 409)
            monitor.record("HOST_REQUEST", action)
            return host("action", action=action)

        @private.post("/network/rollback")
        def rollback_network(name: str):
            return host("rollback", name=name)

        @private.post("/auth/tokens")
        def issue_players(scope: PlayerScope):
            need(scope.players <= {p.id for p in service.doc.players})
            return auth.issue(scope)

        @api.post("/command")
        def player_command(req: Request, body: Order):
            return service.command(body, auth.permission(req, True), request_key(req))

        @private.put("/draft")
        def save_players(revision: int, version: int, doc: Installation):
            return service.save(revision, version, doc)

        @private.post("/apply")
        def apply_players(revision: int, version: int):
            return service.apply(revision, version)

        @private.post("/shows/export")
        def show(selection: Selection):
            try:
                return service.doc.showfile(
                    selection.players,
                    selection.groups,
                    intersection=selection.intersection,
                )
            except ValueError:
                raise Error("TARGET")

        @private.post("/shows/preview")
        def preview(show: Showfile):
            return service.preview(show)

        @private.post("/shows/recall")
        def recall(body: Recall):
            return service.recall(body)

    @app.websocket("/ws/v2" if v2 else "/ws/v1")
    async def ws(socket: WebSocket):
        sid = socket.cookies.get("sid")
        if socket.headers.get("origin") != auth.origin or not auth.valid(sid):
            return await socket.close(code=4403)
        await socket.accept()
        try:
            sub = await asyncio.wait_for(socket.receive_json(), 5)
            if sub.get("action") != "subscribe":
                return await socket.close(code=4400)
            channels = set(sub["channels"])
            last = None
            cursor = None
            if (
                v2
                and isinstance(sub.get("engine"), str)
                and type(sub.get("since")) is int
            ):
                cursor = sub["engine"], sub["since"]
            while auth.valid(sid):
                try:
                    data = await snapshots.get(cursor)
                    if v2:
                        cursor = data["engine"], data["seq"]
                    if "jobs" in channels:
                        data["jobs"] = library.jobs.copy()
                except Error as e:
                    data = {"error": e.code}
                if not auth.valid(sid):
                    break
                if data != last:
                    await asyncio.wait_for(socket.send_json(data), 2)
                last = data
                await asyncio.sleep(0.05 if "meters" in channels else 0.25)
            await socket.close(code=4401)
        except (
            WebSocketDisconnect,
            RuntimeError,
            asyncio.TimeoutError,
            ValueError,
            KeyError,
        ):
            pass

    @private.get("/mqtt")
    def mqtt_status():
        return [
            dict(
                **b.cfg.model_dump(mode="json", exclude={"password"}),
                online=b.online,
                error=b.error,
                **({"journal": b.journal()} if v2 else {}),
            )
            for b in app.state.bridges
        ]

    @private.put("/mqtt/{client}")
    def broker(client: str, credentials: Credentials, config: Broker | None = None):
        check(os.environ.get("PLAYER_DEMO") != "1")
        check(auth.verify(credentials.password.get_secret_value()))
        need(config is None or config.client == client)
        with mqtt_lock:
            bridges = app.state.bridges
            old = next((b for b in bridges if b.cfg.client == client), None)
            new = [b for b in bridges if b is not old]
            need(config is not None or old is not None)
            if config:
                need(len(new) < 16)
                if v2 and config.players is not None:
                    need(config.players <= {p.id for p in service.doc.players})
                if not v2 and config.scenes is not None:
                    need(config.scenes <= service.doc.scenes.keys())
                new.append(Bridge(service, config))
            persist(service, [b.cfg for b in new])
            if old:
                old.close()
                if v2 and config:
                    new[-1].inherit_topics(old)
            bridges[:] = new
            if config:
                new[-1].start()
            monitor.record("MQTT_CONFIG", "changed")
            return mqtt_status()

    @private.post("/generator")
    def generator(
        channel: int,
        confirm: bool,
        kind: int = 0,
        hz: int = 400,
        seconds: int = 5,
        gainDb: float = -30,
    ):
        need(
            confirm
            and -80 <= gainDb <= -12
            and 1 <= seconds <= 60
            and 1 <= channel <= 8
            and kind in range(3)
            and 20 <= hz <= 20000
        )
        return call(
            "generator",
            channel=channel,
            kind=kind,
            hz=hz,
            seconds=seconds,
            gainDb=gainDb,
        )

    @private.post("/generator/stop")
    def generator_stop():
        return call("generator", stop=True)

    @private.get("/device")
    def device():
        return host("status")

    @private.get("/storage")
    def storage():
        import shutil

        result = []
        for key in ("media", "ram", "usb"):
            try:
                path = volume(root, key)
                result.append(
                    dict(
                        storage=key,
                        available=True,
                        temporary=key == "ram",
                        free=shutil.disk_usage(path).free,
                    )
                )
            except (HTTPException, OSError):
                result.append(dict(storage=key, available=False))
        return result

    @private.post("/network/plan")
    def plan(profile: dict):
        return host("plan", profile=profile)

    @private.post("/network/stage")
    def stage(
        req: Request, response: Response, profile: dict, credentials: Credentials
    ):
        check(auth.verify(credentials.password.get_secret_value()))
        response.headers["Connection"] = "close"
        return host(
            "stage", profile=profile, peer=req.client.host, port=req.client.port
        )

    @private.post("/network/confirm")
    def confirm(req: Request, name: str):
        return host("confirm", name=name, peer=req.client.host, port=req.client.port)

    @private.get("/diagnostics")
    def diagnostics():
        return monitor.summary()

    @private.post("/diagnostics/{code}/ack")
    def ack(code: str):
        monitor.ack(code)
        return monitor.summary()

    @private.get("/diagnostics/export")
    def export():
        return Response(
            monitor.archive(),
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=health.zip"},
        )

    @private.post("/preflight")
    def preflight():
        monitor.sample(service, app.state.bridges)
        return service.preflight()

    api.include_router(private)
    app.include_router(api)
    app.mount(
        "/",
        StaticFiles(
            directory=Path(__file__).resolve().parents[1]
            / ("common/ui2" if v2 else "common/ui"),
            html=True,
        ),
    )
    return app
