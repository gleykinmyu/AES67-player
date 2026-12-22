"""One host process for the bounded switch check, never a Docker healthcheck."""
import http.client
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from .ipc import Error, call


def api_ready(origin, context):
    conn = http.client.HTTPSConnection(origin.hostname, origin.port, context=context, timeout=2)
    try:
        conn.request("GET", "/api/v2/state" if os.getenv("PLAYER_V2")=="1" else "/api/v1/state")
        return conn.getresponse().status == 401
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def wait(engine, transport):
    if not engine or not transport:
        return False
    origin = urlsplit(os.environ.get("PLAYER_ORIGIN", "https://localhost:8443"))
    if origin.scheme != "https" or not origin.hostname:
        return False
    ca = Path(os.environ["PLAYER_HOME"]).parent / "cert" / "server.crt"
    context = ssl.create_default_context(cafile=ca)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        # Read container metadata from the host during cutover only.
        check = subprocess.run(
            ["docker", "inspect", "-f", "{{.RestartCount}}", engine, transport],
            capture_output=True, text=True, timeout=4,
        )
        if check.returncode or check.stdout.split() != ["0", "0"]:
            return False
        try:
            state = call("status")
            if (state["ready"] and state["ptp"] == "locked" and state["frame"] > 0
                    and state["revision"] > 0 and not state["degraded"]
                    and not state["fallback"] and api_ready(origin, context)):
                return True
        except Error:
            pass
        time.sleep(5)
    return False


if __name__ == "__main__":
    raise SystemExit(0 if wait(*sys.argv[1:]) else 1)
