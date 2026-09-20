"""Validated policy inputs and immutable normalized rule documents."""

from hashlib import sha256
from typing import Annotated, Literal

import rfc8785
from pydantic import Field, StringConstraints, field_validator

from agentops_domain.manifest import Slug, StrictModel, ToolRef
from agentops_domain.tools import CATALOG, JSON, Risk

ENGINE = "agentops-policy-v1"
DecisionName = Literal["allow", "deny", "require_approval"]
Tag = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.: /@+=-]+$"),
]
Reason = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class Rule(StrictModel):
    tool: ToolRef
    decision: DecisionName
    environments: list[Slug] = Field(min_length=1, max_length=20)
    resource_aliases: list[Slug] = Field(default_factory=list, max_length=20)
    tags: dict[Tag, Tag] = Field(default_factory=dict, max_length=10)


class Rules(StrictModel):
    rules: list[Rule] = Field(max_length=100)

    @field_validator("rules")
    @classmethod
    def known_tools(cls, value: list[Rule]) -> list[Rule]:
        for rule in value:
            tool = CATALOG.get(rule.tool.name)
            if tool is None or tool.version != rule.tool.version:
                raise ValueError("Unknown tool version in policy.")
        return value

    def compile(self) -> JSON:
        compiled = []
        for rule in self.rules:
            row = rule.model_dump(mode="json")
            row["environments"] = sorted(set(rule.environments))
            row["resource_aliases"] = sorted(set(rule.resource_aliases))
            compiled.append(row)
        return {"engine": ENGINE, "rules": compiled}

    def digest(self) -> bytes:
        return sha256(rfc8785.dumps(self.compile())).digest()


class Resource(StrictModel):
    known: bool
    alias: Slug | None = None
    tags: dict[Tag, Tag] = Field(default_factory=dict, max_length=10)


class PreviewInput(StrictModel):
    tool: ToolRef
    environment: Slug
    resource: Resource
    budget_remaining: int = Field(ge=0, le=20)


class Decision(StrictModel):
    decision: DecisionName
    reason_codes: list[Reason] = Field(min_length=1, max_length=10)
    policy_version: str


class PolicyVerdict(Decision):
    engine: Literal["agentops-policy-v1"]
    epoch: int


def context_for(value: PreviewInput, *, team: str, risk: Risk) -> JSON:
    return {**value.model_dump(mode="json"), "team_id": team, "risk": risk}
