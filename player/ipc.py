import os, socket, json
from pathlib import Path


class Error(Exception):
    def __init__(self, code, status=422):
        self.code = code
        self.status = status
        super().__init__(code)


def call(op, **params):
    msg = dict(op=op, version=1, **params)
    try:
        if os.name == "nt":
            s = socket.create_connection(
                ("127.0.0.1", int(os.environ["PLAYER_PORT"])), 2
            )
            msg["key"] = os.environ["PLAYER_KEY"]
        else:
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(2)
            s.connect(str(Path(os.getenv("PLAYER_HOME", ".")) / "runtime.sock"))
        with s:
            s.settimeout(90 if op == "apply" else 3)
            s.sendall(json.dumps(msg, allow_nan=False).encode() + b"\n")
            data = json.loads(s.makefile("rb").readline(4194304))
    except (OSError, ValueError, KeyError):
        raise Error("ENGINE", 503)
    if "error" in data:
        raise Error(
            data["error"],
            (
                503
                if data["error"] == "TRANSPORT"
                else 409 if data["error"] in ("CONFLICT", "STALE") else 422
            ),
        )
    return data
