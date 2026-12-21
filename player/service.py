import json, sqlite3, threading, math, time
from player.model import Document
from player.ipc import call, Error


class Service:
    def __init__(self, home):
        self.home = home
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            home / "library.db", isolation_level=None, check_same_thread=False
        )
        if self.db.execute("PRAGMA user_version").fetchone()[0] > 1:
            self.db.close()
            raise Error("NEWER_SCHEMA", 409)
        self.db.executescript("""
  PRAGMA journal_mode=WAL;
  PRAGMA synchronous=FULL;
  BEGIN IMMEDIATE;
  CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,body TEXT,confirmed INTEGER);
  CREATE TABLE IF NOT EXISTS draft(id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER,body TEXT);
  CREATE TABLE IF NOT EXISTS files(hash TEXT,storage TEXT,name TEXT,size INTEGER,PRIMARY KEY(hash,storage));
  CREATE TABLE IF NOT EXISTS analysis(hash TEXT,mode TEXT,body TEXT,PRIMARY KEY(hash,mode));
  CREATE TABLE IF NOT EXISTS scene_sequence(id INTEGER PRIMARY KEY CHECK(id=1),highest INTEGER NOT NULL);
  CREATE TABLE IF NOT EXISTS message_sequence(id INTEGER PRIMARY KEY CHECK(id=1),highest INTEGER NOT NULL);
  PRAGMA user_version=1;
  COMMIT;
  """)
        initial = Document().model_dump_json()
        self.db.execute("INSERT OR IGNORE INTO draft VALUES(1,0,?)", (initial,))
        if not self.db.execute("select count(*) from revisions").fetchone()[0]:
            self.db.execute("insert into revisions values(0,?,1)", (initial,))
        # Keep the high-water mark after revision pruning and across clients.
        highest = {"scenes": 0, "messages": 0}
        for (body,) in self.db.execute(
            "select body from revisions union all select body from draft"
        ):
            document = json.loads(body)
            for field in highest:
                highest[field] = max(
                    highest[field], max(map(int, document.get(field, {})), default=0)
                )
        self.db.execute(
            "insert into scene_sequence values(1,?) on conflict(id) do update set highest=max(highest,excluded.highest)",
            (highest["scenes"],),
        )
        self.db.execute(
            "insert into message_sequence values(1,?) on conflict(id) do update set highest=max(highest,excluded.highest)",
            (highest["messages"],),
        )
        self.sync()

    def sync(self):
        with self.lock:
            try:
                rev = call("status")["revision"]
            except Error:
                rev = -1
            row = self.db.execute(
                "select id,body from revisions where id=?", (rev,)
            ).fetchone()
            if row:
                self.db.execute("update revisions set confirmed=1 where id=?", (rev,))
            else:
                row = self.db.execute(
                    "select id,body from revisions where confirmed=1 order by id desc limit 1"
                ).fetchone()
            self.rev, self.doc = row[0], Document.model_validate_json(row[1])

    def draft(self):
        with self.lock:
            rev, body = self.db.execute("select rev,body from draft").fetchone()
            highest = self.db.execute("select highest from scene_sequence").fetchone()[
                0
            ]
            message_highest = self.db.execute(
                "select highest from message_sequence"
            ).fetchone()[0]
            return dict(
                version=rev,
                document=json.loads(body),
                activeRevision=self.rev,
                nextMessageId=message_highest + 1 if message_highest < 65535 else None,
                nextSceneId=highest + 1 if highest < 65535 else None,
            )

    def save(self, version, doc):
        with self.lock:
            self.db.execute("begin immediate")
            try:
                if not self.db.execute(
                    "update draft set rev=rev+1,body=? where rev=?",
                    (doc.model_dump_json(), version),
                ).rowcount:
                    raise Error("CONFLICT", 409)
                self.db.execute(
                    "update scene_sequence set highest=max(highest,?)",
                    (max(doc.scenes, default=0),),
                )
                self.db.execute(
                    "update message_sequence set highest=max(highest,?)",
                    (max(doc.messages, default=0),),
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            return self.draft()

    def metadata(self, key, storage, mode):
        row = self.db.execute(
            "select body from analysis where hash=? and mode=?", (key, mode)
        ).fetchone()
        return json.loads(row[0]) if row else {}

    def apply(self, version, confirm=False):
        with self.lock:
            draft = self.draft()
            if draft["version"] != version:
                raise Error("CONFLICT", 409)
            doc = Document.model_validate(draft["document"])
            for uid, users in self.doc.users().items():
                show, key = uid.split(":")
                if (
                    len(users) > 1
                    and not confirm
                    and (
                        show not in doc.shows
                        or self.doc.shows[show].blocks[key]
                        != doc.shows[show].blocks.get(key)
                        or self.doc.routes.get(show) != doc.routes.get(show)
                    )
                ):
                    raise Error("SHARED_CONFIRM", 409)
            revision = self.db.execute("select max(id)+1 from revisions").fetchone()[0]
            program = doc.program(revision, self.metadata)
            self.db.execute(
                "insert into revisions values(?,?,0)", (revision, doc.model_dump_json())
            )
            try:
                call("apply", config=program)
            except Error:
                self.sync()
                raise
            self.db.execute("update revisions set confirmed=1 where id=?", (revision,))
            self.rev, self.doc = revision, doc
            self.db.execute(
                "delete from revisions where confirmed=1 and id not in(select id from revisions where confirmed=1 order by id desc limit 10)"
            )
            self.db.execute(
                "delete from revisions where confirmed=0 and id<?", (revision,)
            )
            return dict(revision=revision)

    def activate(self, key, scene, version, confirm):
        with self.lock:
            d = self.draft()
            if d["version"] != version:
                raise Error("CONFLICT", 409)
            doc = Document.model_validate(d["document"])
            if key not in doc.shows or scene not in doc.shows[key].assignments:
                raise Error("ASSIGNMENT")
            if doc != self.doc:
                raise Error("PENDING_DRAFT", 409)
            doc.active[scene] = key
            self.save(version, doc)
            return self.apply(version + 1, confirm)

    def command(self, scene, kind, action, value=1, allowed=None, request="", **timing):
        with self.lock:
            validate = timing.pop("_validate", False)
            params = (
                {} if validate else dict(revision=self.rev, requestId=request, **timing)
            )
            if allowed is not None and (scene not in allowed or kind == "output"):
                raise Error("FORBIDDEN", 403)
            if kind == "output":
                if scene not in range(1, 9):
                    raise Error("OUTPUT")
                params.update(output=scene)
            else:
                uid, b = self.doc.resolve(scene, kind)
                if allowed is not None and not set(self.doc.users()[uid]) <= set(
                    allowed
                ):
                    raise Error("SHARED", 403)
                params.update(block=uid)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise Error("VALUE")
            if action in ("gainDb", "volume", "mute"):
                if action == "mute":
                    if value not in (0, 1):
                        raise Error("VALUE")
                    params.update(value=bool(value))
                else:
                    if action == "volume":
                        if not 0 <= value <= 100:
                            raise Error("VALUE")
                        action = "gainDb"
                        value = 0.8 * value - 80
                    if not -80 <= value <= (0 if kind == "output" else 12):
                        raise Error("VALUE")
                    params.update(value=value)
            elif kind == "messages" and action == "play":
                if value not in self.doc.messages:
                    raise Error("MESSAGE_NOT_FOUND")
                if not any(t.id == value for t in b.tracks):
                    raise Error("MESSAGE_NOT_ASSIGNED")
                params.update(message=int(value))
            elif kind == "music" and action == "seek":
                if value < 0:
                    raise Error("VALUE")
                params["position"] = round(value * 48000)
            elif (
                value != 1
                or kind == "output"
                or action
                not in (
                    ("stop",)
                    if kind == "messages"
                    else (
                        "play",
                        "random",
                        "stop",
                        "restart",
                        "reshuffle",
                        "pause",
                        "resume",
                    )
                )
            ):
                raise Error("ACTION")
            if kind == "messages" and not b.tracks:
                raise Error("MESSAGE_NOT_ASSIGNED")
            if validate:
                return dict(action=action, **params)
            return call("command", action=action, **params)

    def schedule(self, schedule, allowed, request):
        with self.lock:
            batch = [
                self.command(
                    x.scene, x.kind, x.action, x.value, allowed, _validate=True
                )
                for x in schedule.orders
            ]
            if len({x["block"] for x in batch}) != len(batch):
                raise Error("BATCH")
            timing = schedule.model_dump(exclude_none=True, exclude={"orders"})
            return call(
                "command", batch=batch, requestId=request, revision=self.rev, **timing
            )

    def preflight(self):
        status = self.state()
        checks = {
            "engine": status["ready"],
            "revision": status["revision"] == self.rev,
            "ptp": status["ptp"] == "locked",
            "media": not status["degraded"],
            "routes": bool(self.doc.users()),
            "rtp": None,
            "receiver": None,
        }
        for uid, scenes in self.doc.users().items():
            show, key = uid.split(":")
            if not self.doc.shows[show].blocks[key].tracks or not any(
                r.block == key and not r.mute for r in self.doc.routes.get(show, [])
            ):
                checks["routes"] = False
        return dict(
            checks=checks,
            local=all(checks[k] for k in ["engine", "revision", "media", "routes"]),
            verified=all(checks.values()),
        )

    def state(self, allowed=None, since=None):
        with self.lock:
            status = call("status", **({} if since is None else dict(since=since)))
            if status.get("configSource") == "diagnostic":
                return (
                    dict(scenes={}) if allowed is not None else dict(status, scenes={})
                )
            if status["revision"] != self.rev:
                self.sync()
            if status["revision"] != self.rev:
                raise Error("REVISION", 503)
            scenes = {}
            for scene, key in self.doc.active.items():
                if allowed is not None and scene not in allowed:
                    continue
                scenes[scene] = {
                    kind: status["blocks"].get(key + ":" + v)
                    for kind, v in self.doc.shows[key]
                    .assignments[scene]
                    .model_dump()
                    .items()
                    if v
                }
            return (
                dict(scenes=scenes)
                if allowed is not None
                else dict(status, scenes=scenes)
            )
