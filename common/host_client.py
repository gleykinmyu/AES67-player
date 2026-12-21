import socket, json
from fastapi import HTTPException


def request(op, **fields):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(45)
            s.connect("/run/player-agent/host.sock")
            s.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
            reply = json.loads(s.makefile("rb").readline(8192))
            if "error" in reply:
                raise HTTPException(422, "Операция отклонена агентом")
            return reply
    except (OSError, ValueError, AttributeError):
        raise HTTPException(503, "Служба хоста недоступна")
