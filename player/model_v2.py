"""Versioned control documents. No Runtime state, credentials or device paths."""

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from player.types_shared import Gain, Id, Key, Ms, Name, Output, Strict, Track
from player.ipc import Error


class Record(Strict):
    model_config = ConfigDict(strict=True)


class Device(Record):
    schemaVersion: Literal[2]
    nodeId: Key


class MediaTrack(Track):
    model_config = ConfigDict(strict=True)


class Channel(Output):
    model_config = ConfigDict(strict=True)


def unique(values, error):
    seen = set()
    for value in values:
        if value in seen:
            raise ValueError(error)
        seen.add(value)
    return seen


class Slot(Record):
    """Exactly the fields transferable in a show."""

    model_config = ConfigDict(revalidate_instances="subclass-instances")
    id: Id
    role: Literal["music", "messages"]
    mode: Literal["playlist", "single"]
    tracks: list[MediaTrack] = Field(max_length=4096)
    gainDb: Gain = 0
    mute: bool = False
    normalize: bool = False
    loop: bool = False
    startup: Literal["stop", "always", "restore", "random"] = "stop"
    inMs: Ms | None = None
    outMs: Ms | None = None

    @model_validator(mode="after")
    def check_tracks(self):
        unique((t.id for t in self.tracks), "TRACK_ID")
        if self.role == "messages" and self.startup != "stop":
            raise ValueError("MESSAGE_START")
        return self


class Player(Slot):
    name: Name
    protected: bool = False


class Group(Record):
    id: Id
    name: Name
    players: list[Id]


class Message(Record):
    id: Id
    name: Name
    category: Name | None = None
    favorite: bool = False


class Route(Record):
    player: Id
    output: Id
    gainDb: Gain = 0
    mute: bool = False
    effect: Literal["OFF", "DUCK", "MUTE"] = "OFF"
    depthDb: float = Field(default=-20, ge=-80, le=0)
    trigger: Literal["AUTO", "MANUAL"] = "AUTO"
    sources: list[Id] = []
    attackMs: Ms = 200
    holdMs: Ms = 300
    releaseMs: Ms = 1500
    before: bool = True


class Showfile(Record):
    schemaVersion: Literal[2]
    installationId: Key
    players: list[Slot] = Field(min_length=1)

    @model_validator(mode="after")
    def distinct(self):
        unique((p.id for p in self.players), "PLAYER_ID")
        return self


class Installation(Record):
    schemaVersion: Literal[2]
    installationId: Key
    players: list[Player] = Field(max_length=64)
    groups: list[Group]
    messages: list[Message]
    outputs: list[Channel] = Field(min_length=8, max_length=8)
    routes: list[Route] = Field(max_length=256)

    @model_validator(mode="after")
    def references(self):
        players = unique((p.id for p in self.players), "PLAYER_ID")
        speech = {p.id for p in self.players if p.role == "messages"}
        messages = unique((m.id for m in self.messages), "MESSAGE_ID")
        for p in self.players:
            if p.id in speech and any(t.id not in messages for t in p.tracks):
                raise ValueError("MESSAGE")
        unique((g.id for g in self.groups), "GROUP_ID")
        for group in self.groups:
            if not unique(group.players, "DUPLICATE_MEMBER") <= players:
                raise ValueError("MEMBER")
        unique(((r.player, r.output) for r in self.routes), "ROUTE")
        for route in self.routes:
            if route.player not in players or route.output > len(self.outputs):
                raise ValueError("ENDPOINT")
            if route.effect != "OFF" and route.player in speech:
                raise ValueError("DUCK")
            if not unique(route.sources, "DUPLICATE_TRIGGER") <= speech:
                raise ValueError("TRIGGER")
            if route.trigger == "AUTO" and route.sources:
                raise ValueError("AUTO_SOURCES")
        return self

    def program(self, revision, metadata):
        """Compile the installation once per player, regardless of group membership."""
        blocks = {}
        for player in self.players:
            data = player.model_dump(
                exclude={"id", "name", "protected", "role"}, exclude_none=True
            )
            data["kind"] = player.role
            for track in data["tracks"]:
                info = metadata(track["file"], track["storage"], track["mode"])
                if track["stream"] and not info.get("frames"):
                    raise Error("ANALYSIS_REQUIRED")
                for key in ("frames", "lufs", "truePeak"):
                    if key in info:
                        track[key] = info[key]
            blocks[str(player.id)] = data
        links = [
            dict(
                block=str(r.player),
                sources=[str(i) for i in r.sources],
                **r.model_dump(exclude={"player", "sources"}),
            )
            for r in self.routes
        ]
        return dict(
            schemaVersion=2,
            revision=revision,
            installationId=self.installationId,
            blocks=blocks,
            links=links,
            outputs=[o.model_dump() for o in self.outputs],
        )

    def select(self, players=(), groups=(), *, intersection=False):
        """Resolve the group filter once, then include explicit player IDs."""
        by_id = {g.id: set(g.players) for g in self.groups}
        players, groups = tuple(players), tuple(groups)
        if any(type(i) is not int for i in (*players, *groups)):
            raise ValueError("UNKNOWN_TARGET")
        selected, targets = set(players), set(groups)
        if not selected <= {p.id for p in self.players} or not targets <= by_id.keys():
            raise ValueError("UNKNOWN_TARGET")
        if targets:
            combine = set.intersection if intersection else set.union
            selected.update(combine(*(by_id[i] for i in targets)))
        return sorted(selected)

    def showfile(self, players=(), groups=(), *, intersection=False):
        ids = set(self.select(players, groups, intersection=intersection))
        return Showfile(
            schemaVersion=2,
            installationId=self.installationId,
            players=[
                Slot.model_validate(p.model_dump(include=set(Slot.model_fields)))
                for p in self.players
                if p.id in ids
            ],
        )
