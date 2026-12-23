import socket, json
from fastapi import HTTPException


def request(op, **fields):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(45)
            s.connect("/run/player-agent/host.sock")
            s.sendall(json.dumps(dict(version=1, op=op, **fields)).encode() + b"\n")
            with s.makefile("rb") as stream:
                reply = json.loads(stream.readline(65536))
            if reply.get("version") != 1:
                raise HTTPException(503, "Несовместимая версия службы хоста")
            if "error" in reply:
                raise HTTPException(422, "Операция отклонена агентом")
            return reply
    except (OSError, ValueError, AttributeError):
        raise HTTPException(503, "Служба хоста недоступна")
