from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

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


class Track(Strict):
    id: Id
    file: Digest
    mode: Literal["mix", "left", "right", "equal"] = "mix"
    storage: Literal["media", "ram", "usb"] = "media"
    stream: bool = False
    gainDb: Gain = 0


class Output(Strict):
    name: Name
    gainDb: float = Field(default=0, ge=-80, le=0)
    mute: bool = False
    bypass: bool = False
    ceiling: float = Field(default=-1, ge=-24, le=0)
