"""Historical scene topics, kept for offline v1 regression tests."""

import json, re, time
from player.ipc import Error
from player.mqtt_transport import Connection, Transport, mqtt, parse, persist, stringify


class Broker(Connection):
    scenes: set[int] | None = None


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


class Bridge(Transport):
    def addresses(self, s, cfg):
        base = cfg.prefix + "/" + s.doc.playerId
        return base, base + "/node/" + s.doc.nodeId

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
