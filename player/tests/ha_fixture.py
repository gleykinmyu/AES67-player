"""Print a broker replay for an isolated Home Assistant test."""

import shlex
from types import SimpleNamespace
from player.model import Document
from player.mqtt import Bridge, Broker


def fixture():
    doc = Document.model_validate(
        dict(
            shows=dict(
                main=dict(
                    name="main",
                    blocks=dict(
                        m=dict(
                            name="music",
                            kind="music",
                            tracks=[dict(id=1, file="0" * 64)],
                        )
                    ),
                    assignments={1: dict(music="m")},
                )
            )
        )
    )
    b = Bridge.__new__(Bridge)
    b.cfg = Broker(
        host="localhost",
        username="fixture",
        password="unused",
        client="fixture",
        commands=True,
        ha=True,
    )
    b.base = "aes67/player"
    b.node = b.base + "/node/A"
    b.will = b.node + "/availability"
    return b.snapshot(
        dict(
            ready=True,
            outputs=[],
            ptp="disabled",
            scenes={
                1: dict(
                    music=dict(
                        status="playing",
                        position=12,
                        duration=60,
                        gainDb=0,
                        mute=False,
                        track=1,
                    )
                )
            },
        ),
        doc,
    )


if __name__ == "__main__":
    for topic, payload in fixture().items():
        print("publish", shlex.quote(topic), shlex.quote(payload))
