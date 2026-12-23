"""MQTT v2 adapter. Brokers share neither command topics nor credentials."""

import json
import hashlib
import os
import tempfile
import re
import time
from collections import deque, OrderedDict
from contextlib import nullcontext
from threading import Event, Lock, Thread

from pydantic import ConfigDict

from player.control_v2 import Order
from player.ipc import Error
from player.types_shared import Id
from player.mqtt_transport import (
    Transport as Base,
    Connection,
    mqtt,
    parse,
    stringify,
    persist as store,
)


class Broker(Connection):
    model_config = ConfigDict(extra="forbid")
    players: set[Id] | None = None


class Bridge(Base):
    def __init__(self, s, cfg):
        super().__init__(s, cfg)
        self.denied = 0
        self.client.on_publish = self.published
        self.requests = OrderedDict()
        self.records = deque(maxlen=100)
        self.record_lock = Lock()
        self.manifest = None
        self.owned = set()
        if hasattr(s, "home"):
            identity = json.dumps(
                [cfg.host, cfg.port, cfg.client, cfg.tls, cfg.username, cfg.bind]
            )
            name = hashlib.sha256(identity.encode()).hexdigest()[:32]
            self.manifest = s.home / ("mqtt-retained-" + name + ".json")
            if self.manifest.exists():
                topics = json.loads(self.manifest.read_bytes())
                if not isinstance(topics, list) or not all(
                    isinstance(t, str)
                    and t
                    and not any(c in t for c in ("+", "#", "\0"))
                    for t in topics
                ):
                    raise ValueError("MQTT_MANIFEST")
                self.owned = set(topics)

    def start(self):
        # The broker may publish the will before the first state refresh.
        self.save_topics(self.owned | {self.will, self.node + "/health"})
        super().start()

    def published(self, client, userdata, mid, reason, properties):
        # Paho marks a QoS 1 message as published even after a negative PUBACK.
        if reason.is_failure:
            self.denied += 1
            self.record("publishDenied")

    def save_topics(self, topics):
        if topics == self.owned:
            return
        if self.manifest is not None:
            with tempfile.NamedTemporaryFile(
                dir=self.s.home, mode="w", delete=False
            ) as f:
                json.dump(sorted(topics), f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(f.name, self.manifest)
        self.owned = topics

    def record(self, kind):
        with self.record_lock:
            self.records.append(
                dict(time=int(time.time()), type=kind, client=self.cfg.client)
            )

    def journal(self):
        with self.record_lock:
            return list(self.records)

    def disconnected(self, *args):
        super().disconnected(*args)
        self.record("disconnected")

    def inherit_topics(self, old):
        keys = ("host", "port", "client", "tls", "username", "bind")
        if all(getattr(self.cfg, key) == getattr(old.cfg, key) for key in keys):
            self.last = old.last.copy()
            self.owned = old.owned.copy()

    def addresses(self, s, cfg):
        base = f"{cfg.prefix}/{s.doc.installationId}/v2"
        return base, base + "/node/" + s.node

    def connected(self, c, userdata, flags, reason, properties):
        if reason.is_failure:
            self.record("authError")
            self.error = "AUTH"
            return
        self.reconnect = getattr(self, "reconnect", 0) + 1
        self.record("connected")
        self.error = None
        if self.cfg.commands:
            topics = [
                self.base + "/" + kind + "/+/cmd/+"
                for kind in ("player", "group", "output")
            ]
            if self.cfg.wb:
                topics.append("/devices/+/controls/+/on")
            for topic in topics:
                c.subscribe(
                    topic,
                    options=mqtt.SubscribeOptions(
                        qos=1, noLocal=True, retainAsPublished=True, retainHandling=2
                    ),
                )
        self.online = True

    def receive(self, c, userdata, msg):
        issued = time.perf_counter_ns()
        key = ""
        if (
            self.stop.is_set()
            or not self.cfg.commands
            or msg.retain
            or len(msg.payload) > 4096
        ):
            return
        m = re.fullmatch(
            re.escape(self.base)
            + r"/(player|group|output)/([1-9][0-9]{0,4})/cmd/([A-Za-z]+)",
            msg.topic,
        )
        if m:
            kind, number, action = m.groups()
        elif self.cfg.wb:
            pattern = (
                "/devices/"
                + re.escape(self.s.doc.installationId)
                + r"_p([1-9][0-9]{0,4})/controls/(play|stop|pause|resume|mute|gainDb)/on"
            )
            m = re.fullmatch(pattern, msg.topic)
            if not m:
                return
            number, action = m.groups()
            kind = "player"
        else:
            return
        try:
            target = (
                {"players": [int(number)]}
                if kind == "player"
                else (
                    {"groups": [int(number)]}
                    if kind == "group"
                    else {"output": int(number)}
                )
            )
            payload = msg.payload
            fields = {}
            if payload.startswith(b"{"):
                fields = json.loads(payload)
                if set(fields) - {
                    "track",
                    "position",
                    "value",
                    "revision",
                    "requestId",
                }:
                    raise ValueError()
                key = fields.pop("requestId", "")
                if not isinstance(key, str) or len(key) > 128:
                    raise ValueError()
            elif action == "gainDb":
                fields["value"] = parse(payload)
            elif action == "mute" and payload in (b"0", b"1"):
                fields["value"] = payload == b"1"
            elif payload != b"1":
                raise ValueError()
            if msg.dup and not key:
                return
            with self.s.lock:
                fields.setdefault("revision", self.s.rev)
                order = Order(action=action, **target, **fields)
                reply = self.s.command(
                    order,
                    self.cfg.players,
                    f"mqtt:{self.cfg.client}:{key}" if key else "",
                    issued=issued,
                )
                if key:
                    identity = (reply["engine"], reply["commandId"])
                    self.requests[identity] = key
                    if len(self.requests) > 1024:
                        self.requests.popitem(last=False)
                    reply = dict(reply, requestId=key)
            self.record("accepted")
            self.event(self.base + "/event/accepted", reply)
        except (ValueError, Error, TypeError) as exc:
            self.record("error")
            code = getattr(exc, "code", "VALUE")
            self.event(self.base + "/event/error", code)
            if isinstance(key, str) and 0 < len(key) <= 128:
                self.event(
                    self.base + "/event/rejected", dict(requestId=key, code=code)
                )

    def refresh(self):
        generation = getattr(self, "reconnect", 0)
        resend = generation != getattr(self, "sent", None)
        with self.s.lock:
            status = self.s.state(since=self.since)
            doc = self.s.doc
            requests = {
                e["commandId"]: self.requests.get((status["engine"], e["commandId"]))
                for e in status.get("events", [])
                if "commandId" in e
            }
        health = self.node + "/health"
        items = {self.will: "online", health: "ok" if status["ready"] else "critical"}
        if self.cfg.states:
            items[self.node + "/ptp"] = status["ptp"]
            items[self.base + "/revision"] = status["revision"]
            monitor = getattr(self.s, "monitor", None)
            if monitor is not None:
                summary = monitor.summary()
                active = [row["severity"] for row in summary["issues"] if row["active"]]
                items[self.node + "/hasUnacknowledged"] = summary["hasUnacknowledged"]
                items[self.node + "/hasProblems"] = bool(active) or not status["ready"]
                for severity, suffix in (
                    ("warning", "Warnings"),
                    ("error", "Errors"),
                    ("critical", "Critical"),
                ):
                    items[self.node + "/has" + suffix] = severity in active
                    items[self.node + "/" + severity + "Count"] = active.count(severity)
                if status["ready"] and active:
                    items[health] = summary["health"]
            if self.cfg.players is None:
                for number, output in enumerate(status.get("outputs", []), 1):
                    for field in ("gainDb", "mute"):
                        if field in output:
                            items[f"{self.base}/output/{number}/state/{field}"] = (
                                output[field]
                            )
        permitted = self.cfg.players
        for p in doc.players:
            if permitted is not None and p.id not in permitted:
                continue
            root = f"{self.base}/player/{p.id}"
            row = status["players"][str(p.id)]
            dev = f"{doc.installationId}_p{p.id}"
            if self.cfg.states:
                for field in (
                    "status",
                    "track",
                    "gainDb",
                    "mute",
                    "position",
                    "duration",
                ):
                    if field in row:
                        items[root + "/state/" + field] = row[field]
                if self.cfg.wb:
                    wb = "/devices/" + dev
                    items[wb + "/meta/name"] = p.name
                    for control in (
                        "play",
                        "pause",
                        "resume",
                        "stop",
                        "gainDb",
                        "mute",
                        "status",
                    ):
                        typ = {
                            "status": "text",
                            "gainDb": "value",
                            "mute": "switch",
                        }.get(control, "pushbutton")
                        items[wb + "/controls/" + control + "/meta"] = {
                            "type": typ,
                            "readonly": control == "status" or not self.cfg.commands,
                        }
                        items[wb + "/controls/" + control] = row.get(control, 0)
                if self.cfg.ha:
                    info = dict(identifiers=[dev], name=p.name)
                    items["homeassistant/sensor/" + dev + "/state/config"] = dict(
                        name="Состояние",
                        unique_id=dev + "_state",
                        device=info,
                        state_topic=root + "/state/status",
                        availability_topic=self.will,
                    )
                    if self.cfg.commands:
                        for action in ("play", "stop", "pause", "resume"):
                            items[f"homeassistant/button/{dev}/{action}/config"] = dict(
                                name=action,
                                unique_id=dev + "_" + action,
                                device=info,
                                command_topic=root + "/cmd/" + action,
                                payload_press="1",
                                availability_topic=self.will,
                            )
        if not resend and self.instance == status["engine"] and self.since is not None:
            for event in status["events"]:
                key = requests.get(event.get("commandId"))
                if key:
                    event = dict(event, requestId=key)
                    self.record(event["type"])
                    if "player" not in event:
                        self.event(self.base + "/event/" + event["type"], event)
                if "player" in event and (
                    permitted is None or event["player"] in permitted
                ):
                    self.event(
                        self.base + f"/player/{event['player']}/event/" + event["type"],
                        event,
                    )
        self.since = status["seq"]
        self.instance = status["engine"]
        items = {k: stringify(v) for k, v in items.items()}
        with getattr(self.s, "mqtt_owners", nullcontext()):
            if not self.stop.is_set():
                self.publish_snapshot(items, health, resend, generation)

    def publish_snapshot(self, items, health, resend, generation):
        retained = {p for p in items if not p.endswith("/position")}
        obsolete = (
            self.owned | {p for p in self.last if not p.endswith("/position")}
        ) - retained
        # Keep tombstones until delivery is acknowledged, including across restart.
        self.save_topics(self.owned | obsolete | retained)
        self.delete_topics(obsolete, getattr(self.s, "mqtt_bridges", ()))
        self.save_topics(retained)
        for path, value in items.items():
            if (
                resend
                or self.last.get(path) != value
                or (path == health and self.error)
            ):
                receipt = self.client.publish(
                    path, value, retain=not path.endswith("/position")
                )
                if isinstance(receipt.rc, int) and receipt.rc != mqtt.MQTT_ERR_SUCCESS:
                    raise Error("MQTT_PUBLISH")
        self.last = items
        self.sent = generation

    def same_broker(self, other):
        return all(
            getattr(other.cfg, k) == getattr(self.cfg, k)
            for k in ("host", "port", "tls")
        )

    def delete_topics(self, paths, peers, *, retiring=False):
        obsolete = set(paths)
        for peer in tuple(peers):
            if (retiring or peer is not self) and self.same_broker(peer):
                # Discovery URLs can differ even if the retained path is shared.
                # Reassert the surviving bridge's last snapshot before retiring.
                shared = obsolete & peer.owned
                if shared and peer.online:
                    peer.confirm_topics(
                        {p: peer.last[p] for p in shared if p in peer.last}
                    )
                obsolete.difference_update(peer.owned)
        self.confirm_topics(dict.fromkeys(obsolete, b""))

    def confirm_topics(self, values):
        denied = self.denied
        receipts = [
            self.client.publish(path, value, qos=1, retain=True)
            for path, value in values.items()
        ]
        deadline = time.monotonic() + 2
        for info in receipts:
            info.wait_for_publish(max(0.001, deadline - time.monotonic()))
            if not info.is_published() or self.denied != denied:
                raise Error("MQTT_ACK")


def persist(service, configs):
    store(service, configs, "mqtt-v2.json")


def load(service):
    path = service.home / "mqtt-v2.json"
    configs = (
        [Broker.model_validate(x) for x in json.loads(path.read_text(encoding="utf8"))]
        if path.exists()
        else []
    )
    if len({c.client for c in configs}) != len(configs):
        raise ValueError("Client ID")
    return [Bridge(service, c) for c in configs]


class Retirements:
    """Write intent before removing a connection. Retry without a will or subscriptions."""

    def __init__(self, service, lock):
        self.s = service
        self.lock = lock
        self.s.mqtt_owners = Lock()
        self.path = service.home / "mqtt-retiring.json"
        self.done = Event()
        self.worker = Thread(target=self.retry, daemon=True)
        self.pending = {}

    def start(self):
        if self.path.exists():
            active = {b.manifest for b in self.s.mqtt_bridges}
            for data in json.loads(self.path.read_bytes()):
                b = Bridge(self.s, Broker.model_validate(data))
                if b.manifest not in active and b.owned:
                    self.pending[b.manifest] = b.cfg
            self.save()
        self.s.monitor.flag("MQTT_CLEANUP", bool(self.pending))
        self.worker.start()

    def stop(self):
        self.done.set()
        if self.worker.is_alive():
            self.worker.join()

    def save(self):
        if self.pending:
            store(self.s, self.pending.values(), self.path.name)
        else:
            self.path.unlink(missing_ok=True)

    def clean(self, old, peers, sender):
        with self.s.mqtt_owners:
            if not sender.online:
                raise Error("MQTT_OFFLINE")
            sender.delete_topics(old.owned, peers, retiring=True)
            old.save_topics(set())
        self.pending.pop(old.manifest, None)
        self.save()

    def retry(self):
        while not self.done.wait(2):
            with self.lock:
                for cfg in list(self.pending.values()):
                    if self.done.is_set():
                        return
                    try:
                        self.reconnect(cfg)
                    except (Error, RuntimeError, OSError, ValueError):
                        continue
                self.s.monitor.flag("MQTT_CLEANUP", bool(self.pending))

    def reconnect(self, cfg):
        old = Bridge(self.s, cfg)
        peers = self.s.mqtt_bridges
        for peer in peers:
            if peer.same_broker(old) and peer.cfg.client == cfg.client:
                # A second connection with this ID would disconnect the live bridge.
                self.clean(old, peers, peer)
                return
        connected = Event()

        def ready(c, userdata, flags, reason, properties):
            old.online = not reason.is_failure
            connected.set()

        old.client.will_clear()
        old.client.on_connect = ready
        old.client.on_message = None
        old.client.loop_start()
        try:
            if connected.wait(2):
                self.clean(old, peers, old)
        finally:
            old.client.disconnect()
            old.client.loop_stop()

    def replace(self, old, new, config):
        previous = self.pending.copy()
        retiring = old and (not config or old.manifest != new[-1].manifest)
        try:
            if retiring:
                self.pending[old.manifest] = old.cfg
                self.save()
            persist(self.s, [b.cfg for b in new])
        except Exception:
            self.pending = previous
            self.save()
            raise
        if config and self.pending.pop(new[-1].manifest, None):
            self.save()
        if retiring:
            old.stop.set()
            old.worker.join(3)
            try:
                self.clean(old, new, old)
            except (Error, RuntimeError, OSError, ValueError):
                self.s.monitor.record("MQTT_CLEANUP", "pending")
            finally:
                old.close(offline=False)
        elif old:
            old.close()
            if config:
                new[-1].inherit_topics(old)
        self.s.monitor.flag("MQTT_CLEANUP", bool(self.pending))
