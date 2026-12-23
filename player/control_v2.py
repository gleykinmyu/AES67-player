"""Transactional v2 control plane. The only writer of the live Runtime graph."""

import json
import secrets
import sqlite3
import threading
from pathlib import Path
import time
from typing import Literal
from pydantic import Field, ValidationError
from common.storage import Catalog, location
from player import store_v2 as store
from player.ipc import Error, call
from player.types_shared import Id
from player.model_v2 import Installation, Record
from fastapi import HTTPException


class Selection(Record):
    players: list[Id] = Field(default_factory=list, max_length=64)
    groups: list[Id] = Field(default_factory=list, max_length=65535)
    intersection: bool = False


class Order(Selection):
    revision: int = Field(ge=1)
    action: Literal[
        "play",
        "stop",
        "pause",
        "resume",
        "restart",
        "random",
        "reshuffle",
        "seek",
        "gainDb",
        "mute",
    ]
    track: Id | None = None
    value: bool | float | None = None
    position: int | None = Field(default=None, ge=0, le=2**63 - 1)
    output: int | None = Field(default=None, ge=1, le=8)
    relative: int | None = Field(default=None, ge=0, le=4147200000)


class Recall(Record):
    sourceName: str = Field(default="", max_length=255, pattern=r"^[^/\\\x00-\x1f]*$")
    ticket: str
    players: list[Id] = Field(min_length=1, max_length=64)


def ensure(condition, code="CONFLICT", status=409):
    if not condition:
        raise Error(code, status)


class Control(Catalog):
    def __init__(self, home):
        self.home = home
        self.lock = threading.RLock()
        store.initialize(home)
        self.db = sqlite3.connect(
            home / "library.db", isolation_level=None, check_same_thread=False
        )
        if store.version(self.db) != 2:
            self.db.close()
            raise Error("MIGRATION_REQUIRED", 409)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS v2_pending(id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER,body TEXT,replace_draft INTEGER);
            CREATE TABLE IF NOT EXISTS v2_history(rev INTEGER PRIMARY KEY,body TEXT);
        """)
        store.init_origins(self.db)
        self.rev, self.doc = store.read(self.db, "active")
        self.node = json.loads(
            self.db.execute("SELECT device FROM v2_origin").fetchone()[0]
        )["nodeId"]
        self.supports_issued_ns = None
        self.tickets = {}
        self.telemetry = {}
        self.next_probe = 0

    def draft(self):
        with self.lock:
            v, doc = store.read(self.db, "draft")
            marks = store.high_water(self.db)
            return dict(
                version=v,
                document=doc.model_dump(),
                activeRevision=self.rev,
                active=self.doc.model_dump(),
                origins=store.origins(self.db, self.doc),
                nextId={k: n + 1 if n < 65535 else None for k, n in marks.items()},
            )

    def save(self, revision, version, doc):
        with self.lock:
            self.state()
            try:
                store.save_draft(self.db, revision, version, doc)
            except ValueError as exc:
                raise Error(str(exc), 409) from exc
            return self.draft()

    def restore_backup(self, revision, version, doc):
        """Stage a settings export without applying it or rebinding foreign IDs."""
        with self.lock:
            self.state()
            ensure(doc.installationId == self.doc.installationId, "IDENTITY_CONFLICT")
            current, draft = store.read(self.db, "draft")
            ensure((revision, version) == (self.rev, current), "REVISION_CONFLICT")
            for kind in ("players", "groups", "messages"):
                known = {p.id for d in (self.doc, draft) for p in getattr(d, kind)}
                ensure(all(p.id in known for p in getattr(doc, kind)), "RESERVED_ID")
            for player in doc.players:
                ensure(self._available(player), "MISSING_MEDIA", 422)
            doc.program(self.rev + 1, self.metadata)
            return self.save(revision, version, doc)

    def _available(self, player):
        try:
            return all(
                location(self.home, t.file, t.storage).is_file() for t in player.tracks
            )
        except (OSError, ValueError, HTTPException):
            return False

    def _finish(self, actual):
        row = self.db.execute(
            "SELECT rev,body,replace_draft FROM v2_pending"
        ).fetchone()
        if not row:
            return
        rev, body, replace = row
        ensure(actual in (self.rev, rev), "REVISION", 503)
        with store.writing(self.db):
            if actual == rev:
                self.db.execute(
                    "INSERT OR REPLACE INTO v2_history VALUES(?,?)",
                    (self.rev, self.doc.model_dump_json()),
                )
                self.db.execute(
                    "DELETE FROM v2_history WHERE rev NOT IN (SELECT rev FROM v2_history ORDER BY rev DESC LIMIT 10)"
                )
                self.db.execute(
                    "UPDATE v2_documents SET rev=?,body=? WHERE slot='active'",
                    (rev, body),
                )
                store.commit_origins(self.db, rev, Installation.model_validate_json(body))
                if replace:
                    self.db.execute(
                        "UPDATE v2_documents SET rev=rev+1,body=? WHERE slot='draft'",
                        (body,),
                    )
            self.db.execute("DELETE FROM v2_pending")
        self.rev, self.doc = store.read(self.db, "active")

    def state(self, allowed=None, since=None):
        with self.lock:
            state = call("status", **({} if since is None else dict(since=since)))
            if (
                state["revision"] == 0
                and not state.get("configReadOnly")
                and not state.get("fallback")
            ):
                # Seed only a new, empty Runtime. Never replace an unknown graph.
                if self.rev == 0:
                    self.db.execute("UPDATE v2_documents SET rev=1 WHERE slot='active'")
                    self.rev = 1
                call("apply", config=self.doc.program(self.rev, self.metadata))
                state = call("status")
            ensure(
                state.get("installationId") == self.doc.installationId, "IDENTITY", 503
            )
            self.supports_issued_ns = state.pop("supportsIssuedNs", False)
            self._finish(state["revision"])
            ensure(
                "players" in state and self.rev == state["revision"], "REVISION", 503
            )
            if allowed is not None:
                return dict(
                    revision=self.rev,
                    players={
                        i: {k: v for k, v in p.items() if k != "previousMedia"}
                        for i, p in state["players"].items()
                        if int(i) in allowed
                    },
                )
            if state["ptp"] != "disabled":
                if time.monotonic() >= self.next_probe:
                    self.next_probe = time.monotonic() + 0.5
                    self.telemetry = {}
                    try:
                        data = json.loads(
                            Path("/run/player-telemetry/status.json").read_bytes()
                        )
                        if 0 <= time.time() - data["timestamp"] < 4:
                            self.telemetry = {
                                k: data[k]
                                for k in (
                                    "rtp",
                                    "packetRate",
                                    "packets",
                                    "rtpGaps",
                                    "rtpTimestamps",
                                    "streamChanges",
                                    "gmChanges",
                                    "jitter",
                                )
                            }
                    except (ValueError, OSError, KeyError, TypeError):
                        pass
                state.update(self.telemetry)
            return state

    def apply(self, revision, version):
        with self.lock:
            self.state()
            v, doc = store.read(self.db, "draft")
            ensure((revision, version) == (self.rev, v))
            return self._apply(doc, False)

    def _apply(self, doc, replace, source_name=None, selected_ids=()):
        if self.doc != doc:
            rev = self.rev + 1
            config = doc.program(rev, self.metadata)
            with store.writing(self.db):
                self.db.execute(
                    "INSERT INTO v2_pending VALUES(1,?,?,?)",
                    (rev, doc.model_dump_json(), replace),
                )
                store.stage_origins(self.db, rev, source_name, selected_ids)
            try:
                call("apply", config=config)
            except Error:
                self._finish(call("status")["revision"])
                if self.rev != rev:
                    raise
            self._finish(rev)
            self.monitor.record("V2_APPLY", str(rev))
        return self.draft()

    def command(self, order, allowed=None, key="", *, issued=None):
        if issued is None:
            issued = time.perf_counter_ns()
        with self.lock:
            # A keyed request can arrive before the first status poll at startup.
            if key and self.supports_issued_ns is None:
                self.state()
            ensure(order.revision == self.rev, "STALE")
            action = order.action
            params = dict(action=action)
            if action == "mute":
                ensure(type(order.value) is bool, "VALUE", 422)
                params["value"] = order.value
            elif action == "gainDb":
                ensure(
                    type(order.value) is float
                    and -80 <= order.value <= (0 if order.output else 12),
                    "VALUE",
                    422,
                )
                params["value"] = order.value
            else:
                ensure(order.value is None, "VALUE", 422)
            if action == "seek":
                ensure(order.position is not None, "POSITION", 422)
                params["position"] = order.position
            else:
                ensure(order.position is None, "POSITION", 422)
            if order.track is not None:
                ensure(action in ("play", "restart", "seek"), "TRACK", 422)
                params["track"] = order.track
            args = dict(revision=self.rev, requestId=key)
            if not key or self.supports_issued_ns:
                args["issuedNs"] = issued
            if order.relative is not None:
                args["relative"] = order.relative
            ids = []
            if order.output:
                ensure(allowed is None, "FORBIDDEN", 403)
                ensure(
                    not order.groups
                    and not order.players
                    and action in ("mute", "gainDb"),
                    "TARGET",
                    422,
                )
                args.update(output=order.output, **params)
            else:
                try:
                    ids = self.doc.select(
                        order.players, order.groups, intersection=order.intersection
                    )
                except ValueError:
                    raise Error("TARGET", 422)
                ensure(allowed is None or set(ids) <= allowed, "FORBIDDEN", 403)
                ensure(1 <= len(ids) <= 64, "BATCH", 422)
                for p in self.doc.players:
                    if p.id in ids:
                        if p.role == "messages" and order.track is not None:
                            ensure(
                                any(m.id == order.track for m in self.doc.messages),
                                "MESSAGE_NOT_FOUND",
                                422,
                            )
                            ensure(
                                any(t.id == order.track for t in p.tracks),
                                "MESSAGE_NOT_ASSIGNED",
                                422,
                            )
                        ensure(
                            p.tracks or action in ("stop", "pause", "resume", "mute", "gainDb"),
                            "UNAVAILABLE",
                            422,
                        )
                        if order.track is not None:
                            ensure(
                                any(t.id == order.track for t in p.tracks), "TRACK", 422
                            )
                args["batch"] = [dict(player=i, **params) for i in ids]
            reply = call("command", **args)
            self.monitor.record("V2_" + action.upper(), str(reply["commandId"]))
            return dict(**reply, players=ids)

    def preflight(self):
        with self.lock:
            s = self.state()
            outputs = s.get("outputs") or [o.model_dump() for o in self.doc.outputs]
            audible = {i for i, o in enumerate(outputs, 1) if not o.get("mute")}
            populated = [p for p in self.doc.players if p.tracks]
            checks = dict(
                engine=s["ready"],
                revision=self.rev == s["revision"],
                ptp=s["ptp"] == "locked",
                media=not s["degraded"],
                routes=bool(populated)
                and all(
                    not s.get("players", {}).get(str(p.id), {}).get("mute", p.mute)
                    and any(
                        r.player == p.id and not r.mute and r.output in audible
                        for r in self.doc.routes
                    )
                    for p in populated
                ),
                rtp=s.get("rtp"),
                receiver=None,
            )
            local = all(checks[k] for k in ("engine", "revision", "media", "routes"))
            tx = checks["rtp"]
            return dict(
                checks=checks,
                local=local,
                transmission="UNKNOWN" if tx is None else "PASS" if tx else "FAIL",
                ready=local and checks["ptp"] and tx is True,
                verified=False,
            )

    def _compare(self, show):
        state = self.state()
        version, draft = store.read(self.db, "draft")
        ensure(draft == self.doc, "PENDING_DRAFT")
        ensure(show.installationId == draft.installationId, "INSTALLATION", 422)
        existing = {p.id: p for p in draft.players}
        rows = []
        for slot in show.players:
            original = existing.get(slot.id)
            reason = None
            if not original:
                reason = "unknown"
            elif original.protected:
                reason = "protected"
            elif draft.showfile([slot.id]).players[0] == slot:
                reason = "same"
            else:
                if slot.role == "messages" and any(
                    t.id not in {m.id for m in draft.messages} for t in slot.tracks
                ):
                    reason = "message"
                if not self._available(slot):
                    reason = "media"
            runtime = state["players"].get(str(slot.id), {})
            rows.append(
                dict(
                    id=slot.id,
                    name=original.name if original else "",
                    reason=reason,
                    before=len(original.tracks) if original else 0,
                    after=len(slot.tracks),
                    groups=[g.id for g in draft.groups if slot.id in g.players],
                    status=runtime.get("status"),
                    playbackId=runtime.get("playbackId"),
                )
            )
        return dict(
            version=version, revision=self.rev, engine=state["engine"], rows=rows
        )

    def preview(self, show):
        with self.lock:
            result = self._compare(show)
            now = time.monotonic()
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now}
            while len(self.tickets) >= 8:
                self.tickets.pop(next(iter(self.tickets)))
            ticket = secrets.token_urlsafe(24)
            self.tickets[ticket] = (now + 180, show, result)
            return dict(ticket=ticket, **result)

    def recall(self, request):
        with self.lock:
            item = self.tickets.pop(request.ticket, None)
            ensure(item and item[0] > time.monotonic(), "EXPIRED")
            _, show, result = item
            ensure(result == self._compare(show), "STALE")
            ids = set(request.players)
            ensure(
                len(ids) == len(request.players)
                and ids <= {r["id"] for r in result["rows"] if not r["reason"]},
                "PROTECTED",
                409,
            )
            selected = {s.id: s for s in show.players if s.id in ids}
            data = self.doc.model_dump()
            for p in data["players"]:
                if p["id"] in selected:
                    p.update(selected[p["id"]].model_dump())
            try:
                candidate = Installation.model_validate(data)
            except ValidationError:
                raise Error("ROUTES", 422)
            return self._apply(candidate, True, request.sourceName, ids)
