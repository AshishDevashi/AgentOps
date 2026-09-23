"""Typed protocol for the bounded reasoning step."""

from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, StringConstraints, TypeAdapter

from agentops_domain.manifest import Limits, ModelChoice, StrictModel, ToolName
from agentops_domain.tools import JSON


class Final(StrictModel):
    kind: Literal["final"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=16384)]


class ToolCall(StrictModel):
    kind: Literal["tool_call"]
    name: ToolName
    version: int = Field(gt=0, le=2147483647)
    arguments: JSON


Decision = Annotated[Final | ToolCall, Field(discriminator="kind")]
DECISION = TypeAdapter(Decision)


class Context(StrictModel):
    turn_id: UUID = Field(strict=False)
    execution_id: UUID = Field(strict=False)
    turn: int = Field(gt=0, le=12)
    task: Annotated[str, StringConstraints(max_length=16384)]
    limits: Limits
    model: ModelChoice


class Bootstrap(StrictModel):
    origin: str
    turn_id: UUID = Field(strict=False)
    token: str = Field(repr=False)
    nonce: str = Field(repr=False)


def local_gateway_origin(value: str) -> bool:
    url = urlsplit(value)
    return (
        url.scheme in {"http", "https"}
        and url.hostname == "127.0.0.1"
        and not (url.path or url.query or url.fragment or url.username or url.password)
        and url.port is not None
        and 1 <= url.port <= 65535
    )
