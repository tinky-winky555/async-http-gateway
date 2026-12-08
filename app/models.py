"""Response bodies."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue


class PatchedGet(BaseModel):
    """Upstream /get answer with patched set to true."""

    model_config = ConfigDict(extra="allow")

    patched: Literal[True] = True


class ErrorResponse(BaseModel):
    """Body of 502 and 504 answers."""

    detail: str


class PostEcho(BaseModel):
    """Client JSON echoed by upstream, plus origin."""

    form: JsonValue
    origin: str
