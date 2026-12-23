"""Emit the API description offline, without opening a broker connection."""

import json, os, secrets, tempfile
from pathlib import Path
from player.web import create


def export(path, v2=False):
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            PLAYER_HOME=tmp, PLAYER_PASSWORD=secrets.token_urlsafe(24), PLAYER_DEMO="1"
        )
        os.environ.pop("PLAYER_PORT", None)
        app = create(v2=v2)
        try:
            path.write_text(
                json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
                newline="\n",
            )
        finally:
            app.state.service.db.close()
            if app.state.service.monitor.db is not None:
                app.state.service.monitor.db.close()


if __name__ == "__main__":
    export(Path("docs/openapi-v1.json"))
    export(Path("docs/openapi-v2.json"), v2=True)
