"""For a disposable initramfs only. Requires dbus, NM and a dummy lab0."""

from pathlib import Path
import socket

if __name__ != "__main__" or not Path("/run/disposable-player-vm").exists():
    raise RuntimeError("isolated guest required")
if set(dict(socket.if_nameindex()).values()) != {"lo", "dummy0", "lab0"}:
    raise RuntimeError("unexpected network interface")

import subprocess as sp, os, socket, time, secrets, json, urllib.request as u

os.environ.update(
    CONTROL_UID="0",
    CONTROL_GID="0",
    AUDIO_INTERFACES="lab0",
    PLAYER_PASSWORD=secrets.token_hex(20),
    PLAYER_HOME="/tmp",
)
agent = sp.Popen(["python3.11", "/host_agent.py"])


def start():
    p = sp.Popen(
        [
            "python3.11",
            "-m",
            "uvicorn",
            "player.web:create",
            "--factory",
            "--no-access-log",
            "--host",
            "127.0.0.1",
        ]
    )
    for _ in range(200):
        assert p.poll() is None
        try:
            with socket.create_connection(("127.0.0.1", 8000)):
                break
        except OSError:
            time.sleep(0.25)
    return p


headers = {"Origin": "https://localhost:8443", "Content-Type": "application/json"}


def call(path, body=None):
    with u.urlopen(
        u.Request(
            "http://127.0.0.1:8000/api/v1/" + path,
            data=json.dumps(body).encode() if body else None,
            headers=headers,
        ),
        timeout=40,
    ) as r:
        if path == "auth/login":
            headers["Cookie"] = r.headers["Set-Cookie"].split(";")[0]
        return json.load(r)


cred = dict(password=os.environ["PLAYER_PASSWORD"])


def login():
    headers["x-csrf"] = call("auth/login", cred)["csrf"]


p = start()
login()
print(
    call(
        "network/stage",
        dict(
            profile=dict(parent="lab0", vid=30, address="192.0.2.4/24"),
            credentials=cred,
        ),
    ),
    flush=True,
)
assert socket.if_nametoindex("lab0.30")
p.kill()
p.wait()
p = start()
login()
print("RESTART", call("device"), flush=True)
for _ in range(75):
    if not call("device")["pending"]:
        break
    time.sleep(1)
assert (
    not call("device")["pending"]
    and "lab0.30" not in dict(socket.if_nameindex()).values()
)
assert "audio-lab0.30" not in sp.check_output(
    ["nmcli", "connection", "show"], text=True
)
print("PASS timeout rollback after control restart", flush=True)
p.terminate()
agent.terminate()
