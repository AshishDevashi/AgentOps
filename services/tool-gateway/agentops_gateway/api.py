"""Private HTTP API for fixed runner capabilities."""

import json
import os
from typing import Annotated
from uuid import UUID

from agentops_domain.execution import redact
from agentops_domain.manifest import Manifest, StrictModel
from agentops_domain.runner import Context, Decision, Final
from agentops_domain.tools import ToolValidationError, validate_call
from agentops_domain.wire import strict_json
from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import Field, ValidationError
from sqlalchemy import Connection, Engine, RowMapping, text

from database.connection import postgres_engine, set_scope, transaction
from database.runtime import hash_capability


class Result(StrictModel):
    nonce: str = Field(min_length=32, max_length=128, repr=False)
    decision: Decision


Authorization = Annotated[str | None, Header(max_length=160)]


def denied() -> HTTPException:
    return HTTPException(401, "Runner capability is unavailable.")


def capability(authorization: str | None) -> bytes:
    prefix, _, token = (authorization or "").partition(" ")
    if prefix != "Bearer" or not 32 <= len(token) <= 128 or not token.isascii():
        raise denied()
    return hash_capability(token)


def authorize(conn: Connection, turn_id: UUID, hashed: bytes) -> RowMapping:
    record = (
        conn.execute(
            text(
                "SELECT id,team_id,execution_id,turn,expires_at FROM agentops.runner_session(:id,:hash)"
            ),
            {"id": turn_id, "hash": hashed},
        )
        .mappings()
        .one_or_none()
    )
    if record is None:
        raise denied()
    set_scope(conn, team_id=record["team_id"])
    return record


def create_app(engine: Engine, *, local_fake: bool) -> FastAPI:
    if not local_fake or engine.url.username != "agentops_gateway":
        raise ValueError("Local runner mode requires the dedicated gateway login.")
    app = FastAPI(
        title="AgentOps private gateway",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/livez")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/internal/turns/{turn_id}/context")
    def context(turn_id: UUID, authorization: Authorization = None) -> Context:
        with transaction(engine) as conn:
            item = authorize(conn, turn_id, capability(authorization))
            execution = conn.execute(
                text(
                    "SELECT e.task_redacted,e.limits,v.manifest FROM agentops.executions e "
                    "JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id "
                    "WHERE e.id=:id AND e.team_id=:team"
                ),
                {"id": item["execution_id"], "team": item["team_id"]},
            ).one()
        manifest = Manifest.model_validate(execution.manifest)
        return Context.model_validate(
            {
                "turn_id": turn_id,
                "execution_id": item["execution_id"],
                "turn": item["turn"],
                "task": execution.task_redacted,
                "limits": execution.limits,
                "model": manifest.spec.model,
            }
        )

    @app.post("/internal/turns/{turn_id}/result", status_code=204)
    async def submit_result(
        turn_id: UUID, request: Request, authorization: Authorization = None
    ) -> Response:
        from starlette.concurrency import run_in_threadpool

        hashed = capability(authorization)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > 65536:
                raise HTTPException(413, "Runner result is too large.")
            data.extend(chunk)
        try:
            result = Result.model_validate(strict_json(data))
        except (ValidationError, ValueError, RecursionError):
            raise HTTPException(422, "Runner result failed validation.") from None
        if not result.nonce.isascii():
            raise denied()

        def persist() -> None:
            safe: dict[str, object]
            decision = result.decision
            if isinstance(decision, Final):
                safe = {"kind": "final", "text": redact(decision.text)}
            else:
                try:
                    call = validate_call(
                        decision.name, decision.version, decision.arguments
                    )
                except ToolValidationError:
                    raise HTTPException(
                        422, "Tool proposal failed validation."
                    ) from None
                safe = {
                    "kind": "tool_call",
                    "name": decision.name,
                    "version": decision.version,
                    "argument_digest": call.digest.hex(),
                }
            with transaction(engine) as conn:
                accepted = conn.execute(
                    text(
                        "SELECT agentops.commit_turn(:id,:capability,:nonce,CAST(:result AS jsonb))"
                    ),
                    {
                        "id": turn_id,
                        "capability": hashed,
                        "nonce": hash_capability(result.nonce),
                        "result": json.dumps(safe, allow_nan=False),
                    },
                ).scalar_one()
            if accepted is not True:
                raise denied()

        await run_in_threadpool(persist)
        return Response(status_code=204)

    return app


def from_environment() -> FastAPI:
    return create_app(
        postgres_engine(os.environ["AGENTOPS_GATEWAY_DSN"]),
        local_fake=(
            os.environ.get("AGENTOPS_GATEWAY_MODE") == "local-fake"
            and os.environ.get("AGENTOPS_ENVIRONMENT", "local") == "local"
        ),
    )
