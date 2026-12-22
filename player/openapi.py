"""Emit the API description offline, without opening a broker connection."""

import json, os, secrets, tempfile
from pathlib import Path
from player.web import create
from player.service import Service
from player.store_v2 import migrate


def export(path, v2=False):
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            PLAYER_HOME=tmp, PLAYER_PASSWORD=secrets.token_urlsafe(24), PLAYER_DEMO="1"
        )
        os.environ.pop("PLAYER_PORT", None)
        if v2:
            seed = Service(Path(tmp))
            migrate(seed.db, 0, 0)
            seed.db.close()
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
            app.state.service.monitor.db.close()


if __name__ == "__main__":
    export(Path("docs/openapi-v1.json"))
    export(Path("docs/openapi-v2.json"), v2=True)
