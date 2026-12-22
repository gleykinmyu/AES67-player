import os, socket, json, time
from pathlib import Path


class Error(Exception):
    def __init__(self, code, status=422):
        self.code = code
        self.status = status
        super().__init__(code)


def encode(msg):
    data = (
        json.dumps(
            msg, allow_nan=False, separators=(",", ":"), ensure_ascii=False
        ).encode()
        + b"\n"
    )
    if len(data) > 2 * 1024 * 1024:
        raise Error("IPC_SIZE", 413)
    return data


def call(op, **params):
    # Legacy engines compare the entire command body for idempotent requests.
    if op in ("generator", "command") and not params.get("requestId"):
        params.setdefault("issuedNs", time.perf_counter_ns())
    msg = dict(op=op, version=1, **params)
    try:
        if os.name == "nt":
            msg["key"] = os.getenv("PLAYER_KEY", "")
        wire = encode(msg)
        home = Path(os.getenv("PLAYER_HOME", "."))
        if os.name == "nt":
            port = int(os.environ["PLAYER_PORT"])
            s = None
            if op == "stopAll":
                try:
                    stop_port = int((home / "stop.port").read_text())
                    s = socket.create_connection(("127.0.0.1", stop_port), 0.2)
                except (OSError, ValueError):
                    pass  # Legacy Runtime has only the ordinary endpoint.
            if s is None:
                s = socket.create_connection(
                    ("127.0.0.1", port), 0.2 if op == "status" else 2
                )
        else:
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(2)
            if op == "stopAll":
                try:
                    s.connect(str(home / "stop.sock"))
                except (FileNotFoundError, ConnectionRefusedError):
                    s.connect(str(home / "runtime.sock"))
            else:
                s.connect(str(home / "runtime.sock"))
        with s:
            s.settimeout(90 if op == "apply" else 3)
            s.sendall(wire)
            data = json.loads(s.makefile("rb").readline(4194304))
    except (OSError, ValueError, KeyError):
        raise Error("ENGINE", 503)
    if "error" in data:
        raise Error(
            data["error"],
            (
                503
                if data["error"] in ("TRANSPORT", "OUTPUT_STALLED")
                else 409 if data["error"] in ("CONFLICT", "STALE") else 422
            ),
        )
    return data
