import ssl, os, secrets, time, subprocess, socket, json, pytest, shutil
from pathlib import Path
from player.mqtt import Bridge, Broker, mqtt
from player.model import Document
from player.service import Service


def wait(predicate):
    for _ in range(140):
        if predicate():
            return
        time.sleep(0.05)
    assert predicate()


def test_broker(player, tmp_path):
    p, start, h = player
    s = Service(tmp_path)
    doc = Document.model_validate(
        dict(
            messages={1: "a", 2: "b"},
            shows=dict(
                main=dict(
                    name="main",
                    blocks=dict(
                        s=dict(
                            kind="messages", name="bell", tracks=[dict(id=1, file=h)]
                        )
                    ),
                    assignments={1: dict(messages="s")},
                )
            ),
        )
    )
    s.save(0, doc)
    s.apply(1)
    folder = Path(os.getenv("MOSQUITTO_BIN", "state/mosq")).resolve()

    def exe(name):
        return shutil.which(name, path=str(folder)) or shutil.which(name)

    if not exe("mosquitto"):
        pytest.skip("Mosquitto")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    pw = secrets.token_hex(16)
    for user in ("app", "desk", "readonly"):
        subprocess.run(
            [
                exe("mosquitto_passwd"),
                "-H",
                "sha512-pbkdf2",
                *(["-c"] if user == "app" else []),
                "-b",
                "pw",
                user,
                pw,
            ],
            cwd=tmp_path,
            check=True,
        )
    (tmp_path / "acl").write_text(
        "user app\ntopic readwrite #\nuser desk\ntopic readwrite #\nuser readonly\ntopic read #\n"
    )
    (tmp_path / "broker.conf").write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous false\npassword_file pw\nacl_file acl\n"
    )
    processes = []
    clients = []
    events = []

    def launch(config="broker.conf"):
        broker = subprocess.Popen([exe("mosquitto"), "-c", config], cwd=tmp_path)
        processes.append(broker)
        time.sleep(0.4)
        assert broker.poll() is None
        return broker

    def client(name, pwd, address=port):
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        c.username_pw_set(name, pwd)
        c.on_connect = lambda c, u, f, r, p: (
            c.subscribe("#") if not r.is_failure else events.append(("denied", ""))
        )
        c.on_message = lambda c, u, m: events.append((m.topic, m.payload.decode()))
        if address != port:
            c.tls_set(ca_certs=str(tmp_path / "mqtt-ca.crt"))
        c.connect("127.0.0.1", address)
        c.loop_start()
        clients.append(c)
        return c

    bridge = second = None
    try:
        broker = launch()
        client("desk", "wrong")
        wait(lambda: ("denied", "") in events)
        c = client("desk", pw)
        wait(c.is_connected)
        path = "aes67/player/scene/1/messages/"
        topic = path + "cmd/play"
        c.publish(topic, "1", retain=True).wait_for_publish(2)
        bridge = Bridge(
            s,
            Broker(
                host="127.0.0.1",
                port=port,
                tls=False,
                client="bridge",
                username="app",
                password=pw,
                commands=True,
                wb=True,
                ha=True,
            ),
        )
        bridge.start()
        wait(lambda: any(t.startswith("homeassistant/button/") for t, v in events))
        wait(
            lambda: (
                "/devices/player_scene_1/controls/message_1/meta/type",
                "pushbutton",
            )
            in events
        )

        def status():
            return s.state()["scenes"][1]["messages"]

        assert status()["status"] == "stopped"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            another = sock.getsockname()[1]
        openssl = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
        subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=local-test",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                "test.key",
                "-out",
                "mqtt-ca.crt",
            ],
            check=True,
            cwd=tmp_path,
            stderr=subprocess.DEVNULL,
        )
        (tmp_path / "second.conf").write_text(
            (tmp_path / "broker.conf")
            .read_text()
            .replace(f"listener {port}", f"listener {another}")
            + "\ncertfile mqtt-ca.crt\nkeyfile test.key\n"
        )
        isolated = launch("second.conf")
        with pytest.raises(ssl.SSLCertVerificationError):
            with socket.create_connection(("127.0.0.1", another), timeout=3) as conn:
                ssl.create_default_context().wrap_socket(
                    conn, server_hostname="127.0.0.1"
                )
        observer = client("desk", pw, another)
        second = Bridge(
            s,
            bridge.cfg.model_copy(
                update=dict(
                    client="restricted",
                    port=another,
                    tls=True,
                    scenes={2},
                    prefix="other",
                    wb=False,
                    ha=False,
                )
            ),
        )
        second.start()
        wait(lambda: second.online and observer.is_connected())
        wait(lambda: (second.will, "online") in events)
        observer.publish("other/player/scene/1/messages/cmd/play", "1", qos=1)
        wait(
            lambda: ("other/player/scene/1/messages/event/errorCode", "FORBIDDEN")
            in events
        )
        assert status()["status"] == "stopped"
        isolated.terminate()
        isolated.wait()
        wait(lambda: not second.online)
        assert bridge.online
        ro = client("readonly", pw)
        wait(ro.is_connected)
        ro.publish(topic, "1")
        c.publish(topic, "1", retain=True)
        time.sleep(0.4)
        assert status()["status"] == "stopped"
        for val, err in [
            ("2", "MESSAGE_NOT_ASSIGNED"),
            ("3", "MESSAGE_NOT_FOUND"),
            ("nan", "VALUE"),
        ]:
            c.publish(topic, val)
            wait(lambda: (path + "event/errorCode", err) in events)
        c.publish("/devices/player_scene_1/controls/message_1/on", "1")
        wait(lambda: status()["status"] == "playing")
        first = status()["playbackId"]
        c.publish(topic, "1")
        time.sleep(0.2)
        assert first == status()["playbackId"]
        wait(lambda: (path + "event/started", "1") in events)
        c.publish(path + "cmd/stop", "1")
        wait(lambda: status()["status"] == "stopped")
        bridge.client.socket().shutdown(socket.SHUT_RDWR)
        wait(lambda: (bridge.will, "offline") in events)
        wait(lambda: bridge.online and bridge.client.is_connected())
        time.sleep(0.4)
        assert status()["status"] == "stopped"
        broker.terminate()
        broker.wait()
        wait(lambda: not bridge.online)
        launch()
        wait(lambda: bridge.online)
        assert status()["status"] == "stopped"
    finally:
        if second:
            second.close()
        if bridge:
            bridge.close()
        for c in clients:
            c.disconnect()
            c.loop_stop()
        for p in processes:
            if p.poll() == None:
                p.terminate()
            p.wait()
