import json, os, time, re, threading, math, tempfile
from pydantic import BaseModel, Field, SecretStr
import paho.mqtt.client as mqtt
from player.ipc import Error
from player.model import Key


class Connection(BaseModel):
    host: str = Field(pattern=r"^[a-zA-Z0-9_.:-]+$")
    port: int = Field(ge=1, le=65535, default=8883)
    client: Key
    username: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)
    prefix: str = Field(
        pattern=r"^[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*$", default="aes67"
    )
    tls: bool = True
    bind: str = ""
    commands: bool = False
    states: bool = True
    events: bool = True
    wb: bool = False
    ha: bool = False


class Broker(Connection):
    scenes: set[int] | None = None


def stringify(x):
    if isinstance(x, bool):
        return str(int(x))
    if isinstance(x, float):
        return str(round(x, 4))
    if isinstance(x, dict):
        return json.dumps(x, ensure_ascii=False)
    return str(x)


def parse(value):
    if len(value) > 32 or not re.fullmatch(rb"-?(0|[1-9][0-9]*)(\.[0-9]+)?", value):
        raise Error("VALUE")
    return float(value)


def controls(doc, scene):
    for kind in ("music", "messages"):
        try:
            uid, b = doc.resolve(scene, kind)
        except Error:
            continue
        if kind == "music":
            for action in (
                "play",
                "random",
                "pause",
                "resume",
                "stop",
                "restart",
                "reshuffle",
            ):
                yield "music_" + action, kind, action, 1
        else:
            yield "messages_stop", kind, "stop", 1
            for m in doc.messages:
                yield "message_" + str(m), kind, "play", m
        for a in ("mute", "volume"):
            yield kind + "_" + a, kind, a, None


class Bridge:
    def addresses(self, s, cfg):
        base = cfg.prefix + "/" + s.doc.playerId
        return base, base + "/node/" + s.doc.nodeId

    def __init__(self, s, cfg):
        self.s = s
        self.cfg = cfg
        self.base, self.node = self.addresses(s, cfg)
        self.will = self.node + "/availability"
        self.online = False
        self.error = None
        self.last = {}
        self.seen = {}
        self.since = None
        self.instance = None
        self.stop = threading.Event()
        c = self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.client, protocol=mqtt.MQTTv5
        )
        c.username_pw_set(cfg.username, cfg.password.get_secret_value())
        if cfg.tls:
            ca = s.home / "mqtt-ca.crt"
            c.tls_set(ca_certs=str(ca) if ca.is_file() else None)
        c.will_set(self.will, "offline", qos=1, retain=True)
        c.reconnect_delay_set(1, 30)
        c.on_connect = self.connected
        c.on_disconnect = self.disconnected
        c.on_message = self.receive
        c.connect_async(
            cfg.host, cfg.port, keepalive=12, bind_address=cfg.bind, clean_start=True
        )
        self.worker = threading.Thread(target=self.poll, daemon=True)

    def start(self):
        self.client.loop_start()
        self.worker.start()

    def close(self):
        self.stop.set()
        self.worker.join(3)
        if self.online:
            try:
                self.client.publish(
                    self.will, "offline", qos=1, retain=True
                ).wait_for_publish(2)
            except RuntimeError:
                pass
        self.client.disconnect()
        self.client.loop_stop()

    def connected(self, c, userdata, flags, reason, properties):
        if reason.is_failure:
            self.error = "AUTH"
            return
        self.last = {}
        self.since = None
        self.error = None
        if self.cfg.commands:
            topics = [self.base + "/scene/+/+/cmd/+", self.base + "/output/+/cmd/+"]
            topics.append(self.base + "/system/cmd/preflight")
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

    def disconnected(self, *_):
        self.online = False

    def event(self, topic, value):
        if self.online and self.cfg.events:
            self.client.publish(topic, stringify(value), retain=False)

    def receive(self, c, userdata, msg):
        if msg.retain or msg.dup or not self.cfg.commands:
            return
        topic = msg.topic
        if topic == self.base + "/system/cmd/preflight":
            if msg.payload == b"1" and self.cfg.scenes is None:
                try:
                    self.event(
                        self.base + "/system/event/preflight", self.s.preflight()
                    )
                except Error:
                    self.event(self.base + "/system/event/errorCode", "ENGINE")
            return
        prefix = self.base + "/system/event/"
        try:
            if topic.startswith(self.base + "/"):
                parts = topic[len(self.base) + 1 :].split("/")
                if (
                    len(parts) == 5
                    and parts[0] == "scene"
                    and parts[2] in ("music", "messages")
                    and parts[3] == "cmd"
                ):
                    scene = int(parts[1])
                    kind = parts[2]
                    action = parts[4]
                elif len(parts) == 4 and parts[0] == "output" and parts[2] == "cmd":
                    scene = int(parts[1])
                    kind = "output"
                    action = parts[3]
                else:
                    raise Error("TOPIC")
                if kind != "output":
                    prefix = f"{self.base}/scene/{scene}/{kind}/event/"
                value = parse(msg.payload)
            elif self.cfg.wb:
                m = re.fullmatch(
                    "/devices/"
                    + re.escape(self.s.doc.playerId)
                    + r"_scene_([0-9]+)/controls/([a-zA-Z0-9_]+)/on",
                    topic,
                )
                if not m:
                    return
                scene = int(m[1])
                options = {
                    name: (kind, op, x)
                    for name, kind, op, x in controls(self.s.doc, scene)
                }
                if m[2] not in options:
                    raise Error("CONTROL")
                kind, action, arg = options[m[2]]
                value = parse(msg.payload)
                if arg is not None:
                    if value != 1:
                        raise Error("VALUE")
                    value = arg
            else:
                return
            if kind != "output":
                prefix = f"{self.base}/scene/{scene}/{kind}/event/"
            if action not in (
                "play",
                "stop",
                "pause",
                "resume",
                "random",
                "restart",
                "reshuffle",
                "gainDb",
                "volume",
                "mute",
            ):
                raise Error("ACTION")
            now = time.monotonic()
            if (
                action in ("restart", "reshuffle")
                and now - self.seen.get(topic, 0) < 0.2
            ):
                return
            self.s.command(scene, kind, action, value, self.cfg.scenes)
            if action in ("restart", "reshuffle"):
                self.seen[topic] = now
            self.event(prefix + "accepted", value)
        except (Error, ValueError, OverflowError) as e:
            self.event(prefix + "errorCode", getattr(e, "code", "VALUE"))
            self.event(prefix + "failed", 0)

    def snapshot(self, state, doc):
        b = self.base
        cfg = self.cfg
        items = {self.will: "online"}
        if not cfg.states:
            return items
        health = "ok" if state["ready"] else "critical"
        for path in (b + "/system", self.node):
            items.update(
                {
                    path + "/health": health,
                    path + "/hasCritical": not state["ready"],
                    path + "/availability": "online",
                }
            )
        monitor = getattr(getattr(self, "s", None), "monitor", None)
        if monitor:
            report = monitor.summary()
            for path in (b + "/system", self.node):
                items[path + "/health"] = report["health"]
                items[path + "/hasUnacknowledged"] = report["hasUnacknowledged"]
                for severity, label in (
                    ("warning", "Warnings"),
                    ("error", "Errors"),
                    ("critical", "Critical"),
                ):
                    count = sum(
                        1
                        for i in report["issues"]
                        if i["active"] and i["severity"] == severity
                    )
                    items[path + "/" + severity + "Count"] = count
                    items[path + "/has" + label] = count > 0
        items[b + "/system/redundancy"] = "standalone"
        items[self.node + "/ptp"] = state["ptp"]

        def put(topic, row):
            for name in ("status", "position", "duration", "gainDb", "mute", "track"):
                if name in row:
                    items[
                        topic
                        + "/"
                        + (
                            "current"
                            if name == "track" and "/messages/" in topic
                            else name
                        )
                    ] = row[name]
            items[topic + "/volume"] = round(
                min(100, max(0, (row["gainDb"] + 80) / 0.8))
            )

        if cfg.scenes is None:
            for i, row in enumerate(state["outputs"], 1):
                put(f"{b}/output/{i}/state", row)
        for scene, blocks in state["scenes"].items():
            if cfg.scenes is not None and scene not in cfg.scenes:
                continue
            root = f"{b}/scene/{scene}"
            dev = f"{doc.playerId}_scene_{scene}"
            wb = "/devices/" + dev
            items[root + "/show/state/id"] = doc.active[scene]
            if cfg.wb:
                items[wb + "/meta/name"] = doc.scenes[scene]
            for kind, row in blocks.items():
                if row is None:
                    continue
                put(f"{root}/{kind}/state", row)
                if kind == "messages":
                    for msg in doc.messages:
                        items[root + "/messages/state/available/" + str(msg)] = any(
                            t.id == msg for t in doc.resolve(scene, kind)[1].tracks
                        )

            def discovery(domain, name, opts):
                uid = dev + "_" + name
                items[f"homeassistant/{domain}/{uid}/config"] = dict(
                    unique_id=uid,
                    name=name,
                    device=dict(identifiers=[dev], name=doc.scenes[scene]),
                    availability_topic=self.will,
                    **opts,
                )

            for name, kind, action, arg in controls(doc, scene):
                cmd = f"{root}/{kind}/cmd/{action}"
                base = f"{root}/{kind}/state/"
                available = not name.startswith("message_") or items.get(
                    base + "available/" + str(arg)
                )
                if cfg.wb:
                    ctrl = wb + "/controls/" + name
                    items[ctrl + "/meta/type"] = (
                        "pushbutton"
                        if arg != None
                        else "switch" if action == "mute" else "range"
                    )
                    items[ctrl + "/meta/readonly"] = not cfg.commands or not available
                    items[ctrl] = 0 if arg != None else items.get(base + action, 0)
                if cfg.ha and cfg.commands and available:
                    if arg != None:
                        discovery(
                            "button",
                            name,
                            dict(command_topic=cmd, payload_press=str(arg)),
                        )
                    elif action == "mute":
                        discovery(
                            "switch",
                            name,
                            dict(
                                state_topic=base + action,
                                command_topic=cmd,
                                payload_on="1",
                                payload_off="0",
                            ),
                        )
                    else:
                        discovery(
                            "number",
                            name,
                            dict(
                                state_topic=base + action,
                                command_topic=cmd,
                                min=0,
                                max=100,
                            ),
                        )
            for kind in blocks:
                for field in ("status", "position", "duration"):
                    path = f"{root}/{kind}/state/{field}"
                    if cfg.ha:
                        discovery("sensor", kind + "_" + field, dict(state_topic=path))
                    if cfg.wb:
                        ctrl = wb + "/controls/" + kind + "_" + field
                        items[ctrl + "/meta/type"] = (
                            "text" if field == "status" else "value"
                        )
                        items[ctrl] = items.get(path, "")
            if cfg.ha:
                discovery(
                    "binary_sensor",
                    "fault",
                    dict(
                        state_topic=b + "/system/hasCritical",
                        payload_on="1",
                        payload_off="0",
                        device_class="problem",
                    ),
                )
        return {k: stringify(v) for k, v in items.items()}

    def refresh(self):
        with self.s.lock:
            state = self.s.state(since=self.since)
            doc = self.s.doc
        items = self.snapshot(state, doc)
        if self.instance == state["engine"] and self.since != None:
            ids = sorted(state["blocks"])
            for event in state["events"]:
                slot = event["slot"]
                if slot < 0 or slot >= len(ids) or event["type"] == "applied":
                    continue
                uid = ids[slot]
                for scene in doc.users().get(uid, []):
                    if self.cfg.scenes is not None and scene not in self.cfg.scenes:
                        continue
                    k, key = uid.split(":")
                    block = doc.shows[k].blocks[key]
                    index = event["track"]
                    number = (
                        block.tracks[index].id if 0 <= index < len(block.tracks) else 0
                    )
                    self.event(
                        f"{self.base}/scene/{scene}/{block.kind}/event/{event['type']}",
                        number,
                    )
        self.since = state["seq"]
        self.instance = state["engine"]
        for path in self.last.keys() - items.keys():
            self.client.publish(path, b"", retain=True)
        for path, value in items.items():
            if self.last.get(path) != value:
                self.client.publish(
                    path, value, retain=not path.endswith(("/position", "_position"))
                )
        self.last = items

    def poll(self):
        while not self.stop.wait(0.25):
            if self.online:
                try:
                    self.refresh()
                    self.error = None
                except Exception:
                    self.error = "STATE"
                    self.client.publish(self.node + "/health", "error", retain=True)


def persist(service, configs, filename="mqtt.json"):
    data = [
        dict(
            c.model_dump(mode="json", exclude={"password"}),
            password=c.password.get_secret_value(),
        )
        for c in configs
    ]
    with tempfile.NamedTemporaryFile(
        dir=service.home, mode="w", encoding="utf-8", delete=False
    ) as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, service.home / filename)


def load(service):
    path = service.home / "mqtt.json"
    configs = (
        [Broker.model_validate(v) for v in json.loads(path.read_text())]
        if path.exists()
        else []
    )
    if len({c.client for c in configs}) != len(configs):
        raise ValueError("Client ID")
    return [Bridge(service, c) for c in configs]
