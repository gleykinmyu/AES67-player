from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from player.ipc import Error

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,40}$")]
Id = Annotated[int, Field(ge=1, le=65535)]
Gain = Annotated[float, Field(ge=-80, le=12)]
Ms = Annotated[int, Field(ge=0, le=60000)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Order(Strict):
    scene: Id
    kind: Literal["music", "messages"]
    action: Literal[
        "play",
        "random",
        "stop",
        "pause",
        "resume",
        "restart",
        "reshuffle",
        "gainDb",
        "volume",
        "mute",
        "seek",
    ]
    value: float = 1


class Schedule(Strict):
    orders: list[Order] = Field(min_length=1, max_length=16)
    relative: int | None = Field(default=None, ge=0, le=4147200000)
    frame: int | None = Field(default=None, ge=0, le=2**63 - 1)


class Track(Strict):
    id: Id
    file: Digest
    mode: Literal["mix", "left", "right", "equal"] = "mix"
    storage: Literal["media", "ram", "usb"] = "media"
    stream: bool = False
    gainDb: Gain = 0


class Block(Strict):
    kind: Literal["music", "messages"]
    name: Name
    tracks: list[Track] = Field(max_length=4096)
    gainDb: Gain = 0
    mute: bool = False
    normalize: bool = False
    loop: bool = False
    startup: Literal["stop", "always", "restore", "random"] = "stop"
    inMs: Ms | None = None
    outMs: Ms | None = None

    @model_validator(mode="after")
    def unique(self):
        if len({t.id for t in self.tracks}) != len(self.tracks):
            raise ValueError("ID")
        if self.kind == "music" and not self.tracks:
            raise ValueError("EMPTY_PLAYLIST")
        if self.kind == "messages" and self.startup != "stop":
            raise ValueError("START")
        return self


class Link(Strict):
    block: Key
    output: int = Field(ge=1, le=8)
    gainDb: Gain = 0
    mute: bool = False
    effect: Literal["OFF", "DUCK", "MUTE"] = "OFF"
    depthDb: float = Field(default=-20, ge=-80, le=0)
    trigger: Literal["AUTO", "MANUAL"] = "AUTO"
    sources: list[Key] = []
    attackMs: Ms = 200
    holdMs: Ms = 300
    releaseMs: Ms = 1500
    before: bool = True


class Output(Strict):
    name: Name
    gainDb: float = Field(default=0, ge=-80, le=0)
    mute: bool = False
    bypass: bool = False
    ceiling: float = Field(default=-1, ge=-24, le=0)


class Assignment(Strict):
    music: Key | None = None
    messages: Key | None = None


class Show(Strict):
    name: Name
    blocks: dict[Key, Block] = {}
    assignments: dict[Id, Assignment] = {}


class Document(Strict):
    schemaVersion: Literal[1] = 1
    playerId: Key = "player"
    nodeId: Key = "A"
    scenes: dict[Id, Name] = {1: "Сцена 1"}
    messages: dict[Id, Name] = {1: "Звонок"}
    outputs: list[Output] = Field(
        default_factory=lambda: [Output(name=f"CH{i}") for i in range(1, 9)],
        min_length=8,
        max_length=8,
    )
    shows: dict[Key, Show] = {
        "main": Show(name="Основное", assignments={1: Assignment()})
    }
    active: dict[Id, Key] = {1: "main"}
    routes: dict[Key, list[Link]] = {}

    @model_validator(mode="after")
    def integrity(self):
        for scene, show in self.active.items():
            if (
                scene not in self.scenes
                or show not in self.shows
                or scene not in self.shows[show].assignments
            ):
                raise ValueError("ASSIGNMENT")
        if not self.routes.keys() <= self.shows.keys():
            raise ValueError("SHOW")
        for key, show in self.shows.items():
            for scene, a in show.assignments.items():
                if scene not in self.scenes:
                    raise ValueError("SCENE")
                for k, v in a.model_dump().items():
                    if v is not None and (
                        v not in show.blocks or show.blocks[v].kind != k
                    ):
                        raise ValueError("BLOCK")
            for b in show.blocks.values():
                if b.kind == "messages" and any(
                    t.id not in self.messages for t in b.tracks
                ):
                    raise ValueError("MESSAGE")
            seen = set()
            for r in self.routes.get(key, []):
                if r.block not in show.blocks or (r.block, r.output) in seen:
                    raise ValueError("ROUTE")
                seen.add((r.block, r.output))
                if r.effect != "OFF" and show.blocks[r.block].kind != "music":
                    raise ValueError("DUCK")
                if any(
                    s not in show.blocks or show.blocks[s].kind != "messages"
                    for s in r.sources
                ):
                    raise ValueError("TRIGGER")
        return self

    def resolve(self, scene, kind):
        if scene not in self.active or kind not in ("music", "messages"):
            raise Error("SCENE")
        show = self.active[scene]
        key = getattr(self.shows[show].assignments[scene], kind)
        if not key:
            raise Error("BLOCK_NOT_ASSIGNED")
        return show + ":" + key, self.shows[show].blocks[key]

    def users(self):
        result = {}
        for scene, show in self.active.items():
            for k in self.shows[show].assignments[scene].model_dump().values():
                if k:
                    result.setdefault(show + ":" + k, []).append(scene)
        return result

    def program(self, revision, metadata):
        blocks = {}
        links = []
        for uid, scenes in self.users().items():
            show, key = uid.split(":")
            b = self.shows[show].blocks[key]
            if not b.tracks:
                continue
            data = b.model_dump(exclude_none=True)
            for t in data["tracks"]:
                meta = metadata(t["file"], t["storage"], t["mode"])
                if t["stream"] and not meta.get("frames"):
                    raise Error("ANALYSIS_REQUIRED")
                t.update(meta)
            blocks[uid] = data
        for show in sorted(set(self.active.values())):
            for r in self.routes.get(show, []):
                uid = show + ":" + r.block
                if uid not in blocks:
                    continue
                row = r.model_dump()
                row["block"] = uid
                row["sources"] = [
                    show + ":" + s for s in r.sources if show + ":" + s in blocks
                ]
                links.append(row)
        return dict(
            revision=revision,
            schemaVersion=1,
            blocks=blocks,
            links=links,
            outputs=[o.model_dump() for o in self.outputs],
        )
