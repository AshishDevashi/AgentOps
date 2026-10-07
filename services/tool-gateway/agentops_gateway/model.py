"""Private model proxy with transactional token reservation."""

import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

from agentops_domain.manifest import (
    Limits,
    Manifest,
    StrictModel,
    configured_model_catalog,
)
from agentops_domain.runner import Final, ToolCall
from agentops_domain.tools import CATALOG, ToolValidationError, validate_call
from agentops_domain.wire import is_endpoint
from agentops_models.adapters import (
    Bedrock,
    Fake,
    InvalidOutput,
    OpenAICompatible,
    Prompt,
    Provider,
    ProviderUnavailable,
    Usage,
)
from agentops_telemetry.runtime import count, duration, operation
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import Engine, text

from agentops_gateway.auth import authorize
from database.connection import transaction
from database.events import append_audit

Registry = Mapping[tuple[str, str], Provider]


class Price(StrictModel):
    input_microusd_per_million: int = Field(ge=0, le=1_000_000_000)
    output_microusd_per_million: int = Field(ge=0, le=1_000_000_000)

    def estimate(self, charge: Usage) -> int:
        numerator = (
            charge.input_tokens * self.input_microusd_per_million
            + charge.output_tokens * self.output_microusd_per_million
        )
        return (numerator + 999_999) // 1_000_000


def local_models() -> Registry:
    return {("fake", "demo-v1"): Fake()}


def deployed_models() -> Registry:
    adapters: dict[tuple[str, str], Provider] = {}
    for provider, model in configured_model_catalog(
        os.environ.get("AGENTOPS_ALLOWED_MODELS", "[]")
    ):
        if provider == "bedrock":
            region = os.environ["AWS_REGION"]
            adapters[(provider, model)] = Bedrock.regional(
                region, frozenset({region}), 30
            )
        elif provider == "openai_compatible":
            proxy = os.environ["AGENTOPS_EGRESS_PROXY"]
            if (
                not proxy.startswith("https://")
                or not is_endpoint(proxy)
                or urlsplit(proxy).path
            ):
                raise ValueError(
                    "Use a fixed HTTPS egress proxy for the external model."
                )
            origin = os.environ["AGENTOPS_OPENAI_ORIGIN"]
            adapters[(provider, model)] = OpenAICompatible(
                origin + "/v1",
                origin,
                os.environ["AGENTOPS_OPENAI_API_KEY"],
                proxy=proxy,
            )
    return adapters


def complete(
    engine: Engine,
    registry: Registry,
    turn: UUID,
    hashed: bytes,
    prices: Mapping[str, Price] | None = None,
) -> Final | ToolCall:
    with transaction(engine) as conn:
        session = authorize(conn, turn, hashed)
        run = conn.execute(
            text("""
          SELECT e.task_redacted,e.limits,e.trace_id,v.manifest
          FROM agentops.executions e JOIN agentops.agent_versions v
           ON v.id=e.agent_version_id AND v.team_id=e.team_id
          WHERE e.id=:id AND e.team_id=:team
        """),
            {"id": session["execution_id"], "team": session["team_id"]},
        ).one()
        manifest = Manifest.model_validate(run.manifest)
        choose = manifest.spec.model
        selected = registry.get((choose.provider, choose.model))
        if selected is None:
            raise HTTPException(503, "Published model is unavailable.")
        tools = tuple(
            CATALOG[tool.name]
            for tool in manifest.spec.tools
            if tool.name in CATALOG and CATALOG[tool.name].version == tool.version
        )
        if len(tools) != len(manifest.spec.tools):
            raise HTTPException(503, "Published tool schema is unavailable.")
        denials = conn.execute(
            text(
                "SELECT count(*) FROM agentops.turn_results r "
                "LEFT JOIN agentops.tool_invocations i ON i.execution_id=r.execution_id "
                "AND i.team_id=r.team_id AND i.ordinal=r.turn "
                "WHERE r.execution_id=:id AND r.turn<:turn "
                "AND r.safe_result->>'kind'='tool_call' AND coalesce(i.state,'DENIED')='DENIED'"
            ),
            {"id": session["execution_id"], "turn": session["turn"]},
        ).scalar_one()
        outcome = conn.execute(
            text("""
              SELECT outcome_redacted->'data' AS data FROM agentops.tool_invocations
              WHERE execution_id=:id AND ordinal<:turn AND state='SUCCEEDED'
              ORDER BY ordinal DESC LIMIT 2
            """),
            {"id": session["execution_id"], "turn": session["turn"]},
        ).scalars()
        context_items = tuple(
            json.dumps(item, ensure_ascii=True, allow_nan=False) for item in outcome
        )
        feedback = tuple(item for item in reversed(context_items) if len(item) <= 4096)
        prompt = Prompt(
            manifest.spec.instructions,
            run.task_redacted,
            tools,
            denials,
            feedback,
            scenario=manifest.metadata.name,
            turn=session["turn"],
        )
        body_size = (
            len(
                json.dumps(
                    {
                        "messages": prompt.messages(),
                        "tools": [tool.definition() for tool in tools],
                    },
                    ensure_ascii=False,
                ).encode()
            )
            + 256
        )
        elapsed = (session["expires_at"] - datetime.now(UTC)).total_seconds()
        budget = Limits.model_validate(run.limits)
        seconds = min(30.0, elapsed, float(budget.max_active_seconds))
        if seconds <= 0:
            raise HTTPException(409, "Turn deadline expired.")
        reservation = conn.execute(
            text(
                "SELECT reservation,maximum_output FROM agentops.reserve_model_usage(:id,:hash,:input,1024)"
            ),
            {"id": turn, "hash": hashed, "input": body_size},
        ).one_or_none()
        if reservation is None:
            count("budget_exhaustions")
            raise HTTPException(429, "Model attempt or token budget exhausted.")
        append_audit(
            conn,
            action="model.reserve",
            resource_type="execution",
            resource_id=session["execution_id"],
            execution_id=session["execution_id"],
            trace_id=run.trace_id,
        )

    status, usage, decision = "unknown", None, None
    started = monotonic()
    try:
        remaining = min(
            seconds, (session["expires_at"] - datetime.now(UTC)).total_seconds()
        )
        if remaining <= 0:
            raise ProviderUnavailable("Turn deadline expired before request.")
        with operation("model.request", execution=session["execution_id"]) as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute(
                "gen_ai.provider.name",
                {
                    "fake": "agentops.fake",
                    "openai_compatible": "openai",
                    "bedrock": "aws.bedrock",
                }[choose.provider],
            )
            output = selected.complete(
                choose.model, prompt, reservation.maximum_output, remaining
            )
        usage = output.usage
        if isinstance(output.decision, ToolCall):
            if (output.decision.name, output.decision.version) not in {
                (tool.name, tool.version) for tool in prompt.tools
            }:
                raise InvalidOutput(usage)
            try:
                validate_call(
                    output.decision.name,
                    output.decision.version,
                    output.decision.arguments,
                )
            except ToolValidationError:
                raise InvalidOutput(usage) from None
        decision = output.decision
        status = "succeeded"
    except InvalidOutput as error:
        status, usage = "failed", error.usage
    except ProviderUnavailable:
        status = "unknown"
    finally:
        duration(
            "model_request_duration_seconds",
            monotonic() - started,
            provider=choose.provider,
        )
    if usage is not None and (
        not 0 <= usage.input_tokens <= body_size
        or not 0 <= usage.output_tokens <= reservation.maximum_output
    ):
        status, usage = "unknown", None

    charge: Usage = usage or Usage(body_size, reservation.maximum_output)
    price = (
        prices.get(f"{choose.provider}:{choose.model}")
        if prices and choose.provider != "fake"
        else None
    )
    estimate = price.estimate(charge) if price is not None else 0
    with transaction(engine, team_id=session["team_id"]) as conn:
        updated = conn.execute(
            text(
                "UPDATE agentops.model_usage SET input_tokens=:input,output_tokens=:output,status=:status,"
                "estimated_cost_microusd=:cost,revision=revision+1,updated_at=statement_timestamp() "
                "WHERE id=:id AND status='reserved' RETURNING id"
            ),
            {
                "input": charge.input_tokens,
                "output": charge.output_tokens,
                "status": status,
                "cost": estimate,
                "id": reservation.reservation,
            },
        ).scalar_one_or_none()
        if updated is None:
            raise HTTPException(503, "Model usage reconciliation failed.")
    count(
        "model_tokens", charge.input_tokens, provider=choose.provider, direction="input"
    )
    count(
        "model_tokens",
        charge.output_tokens,
        provider=choose.provider,
        direction="output",
    )
    if choose.provider == "fake" or price is not None:
        count("model_cost_usd", estimate / 1_000_000, provider=choose.provider)
    if status == "failed":
        raise HTTPException(422, "Model response failed validation.")
    if status != "succeeded" or decision is None:
        raise HTTPException(503, "Model outcome is unavailable.")
    return decision
