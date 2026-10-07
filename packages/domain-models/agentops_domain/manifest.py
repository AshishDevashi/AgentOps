"""Strict agent manifest, independent of storage and HTTP."""

import re
from collections.abc import Collection, Hashable
from hashlib import sha256
from typing import Annotated, Any, Literal

import rfc8785
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)
from typing_extensions import Self
from yaml.events import (
    AliasEvent,
    MappingEndEvent,
    MappingStartEvent,
    SequenceEndEvent,
    SequenceStartEvent,
)
from yaml.nodes import MappingNode, Node

Provider = Literal["fake", "openai_compatible", "bedrock"]
Slug = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=63, pattern=r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$"
    ),
]
ToolName = Annotated[
    str,
    StringConstraints(
        min_length=3, max_length=128, pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)+$"
    ),
]
MAX_MANIFEST_BYTES = 65536
LOCAL_MODELS = frozenset({("fake", "demo-v1")})
FORBIDDEN_TEXT = re.compile(
    r"(?i)(?:\b[a-z][a-z0-9+.-]*://|\barn:|\b(?:private[_ -]?key|api[_ -]?key|password|secret|token)\s*[:=]|-----BEGIN [A-Z ]+PRIVATE KEY-----)"
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Metadata(StrictModel):
    name: Slug


class ModelChoice(StrictModel):
    provider: Provider
    model: Annotated[
        str,
        StringConstraints(
            min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]*$"
        ),
    ]


def configured_model_catalog(raw: str) -> frozenset[tuple[str, str]]:
    if len(raw.encode()) > 8192:
        raise ValueError("The deployment model catalog was too large.")
    models = TypeAdapter(list[ModelChoice]).validate_json(raw)
    if len(models) > 32 or any(item.provider == "fake" for item in models):
        raise ValueError(
            "The deployment catalog accepts only configured external models."
        )
    return frozenset((item.provider, item.model) for item in models)


class ToolRef(StrictModel):
    name: ToolName
    version: int = Field(gt=0, le=2147483647)


class Limits(StrictModel):
    max_tool_calls: int = Field(alias="maxToolCalls", gt=0, le=20)
    max_model_turns: int = Field(alias="maxModelTurns", gt=0, le=12)
    max_total_tokens: int = Field(alias="maxTotalTokens", gt=0, le=16000)
    max_active_seconds: int = Field(alias="maxActiveSeconds", gt=0, le=300)
    max_elapsed_seconds: int = Field(alias="maxElapsedSeconds", gt=0, le=86400)

    @model_validator(mode="after")
    def active_within_elapsed(self) -> Self:
        if self.max_active_seconds > self.max_elapsed_seconds:
            raise ValueError("Active time exceeds the elapsed limit.")
        return self


class AgentSpec(StrictModel):
    description: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=8192)]
    model: ModelChoice
    identity_profile: Slug = Field(alias="identityProfile")
    policy: Slug
    tools: list[ToolRef] = Field(max_length=20)
    limits: Limits

    @field_validator("description", "instructions")
    @classmethod
    def permitted_text(cls, value: str) -> str:
        if "\0" in value or not value.strip() or FORBIDDEN_TEXT.search(value):
            raise ValueError("Unsupported text in manifest.")
        return value

    @field_validator("tools")
    @classmethod
    def unique_tools(cls, tools: list[ToolRef]) -> list[ToolRef]:
        if len({(tool.name, tool.version) for tool in tools}) != len(tools):
            raise ValueError("Duplicate tool reference.")
        return tools


class Manifest(StrictModel):
    api_version: Literal["agentops.io/v1"] = Field(alias="apiVersion")
    kind: Literal["Agent"]
    metadata: Metadata
    spec: AgentSpec

    def canonical(self) -> bytes:
        return rfc8785.dumps(self.model_dump(mode="json", by_alias=True))

    def digest(self) -> bytes:
        return sha256(self.canonical()).digest()


class ManifestLoader(yaml.SafeLoader):
    def construct_mapping(self, node: Node, deep: bool = False) -> dict[Hashable, Any]:
        if not isinstance(node, MappingNode):
            raise ValueError("Expected a mapping.")
        result: dict[Hashable, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValueError("Duplicate or non-string mapping key.")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def parse_manifest(
    data: bytes, catalog: Collection[tuple[str, str]] = LOCAL_MODELS
) -> Manifest:
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("Manifest is too large.")
    try:
        source = data.decode("utf-8")
        depth = 0
        for index, event in enumerate(yaml.parse(source, Loader=ManifestLoader)):
            if (
                index > 4096
                or isinstance(event, AliasEvent)
                or getattr(event, "tag", None)
            ):
                raise ValueError("Unsupported YAML construct.")
            if isinstance(event, (MappingStartEvent, SequenceStartEvent)):
                depth += 1
                if depth > 24:
                    raise ValueError("Manifest nesting is too deep.")
            elif isinstance(event, (MappingEndEvent, SequenceEndEvent)):
                depth -= 1
        manifest = Manifest.model_validate(yaml.load(source, Loader=ManifestLoader))
    except (ValueError, yaml.YAMLError):
        raise ValueError("Invalid agent manifest.") from None
    choice = manifest.spec.model
    if (choice.provider, choice.model) not in catalog:
        raise ValueError("Model is outside the approved catalog.")
    return manifest
