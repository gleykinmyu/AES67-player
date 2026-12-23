import json, os, re, threading, tempfile
from pydantic import BaseModel, Field, SecretStr
import paho.mqtt.client as mqtt
from player.ipc import Error
from player.types_shared import Key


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


class Transport:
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

    def close(self, *, offline=True):
        self.stop.set()
        self.worker.join(3)
        if self.online and offline:
            try:
                self.client.publish(
                    self.will, "offline", qos=1, retain=True
                ).wait_for_publish(2)
            except RuntimeError:
                pass
        self.client.disconnect()
        self.client.loop_stop()

    def disconnected(self, *_):
        self.online = False

    def event(self, topic, value):
        if self.online and self.cfg.events:
            self.client.publish(topic, stringify(value), retain=False)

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
