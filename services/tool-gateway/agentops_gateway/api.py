"""Private HTTP API for fixed runner capabilities."""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from agentops_domain.ecs_identity import IdentityProof, private_origin
from agentops_domain.execution import redact
from agentops_domain.manifest import Manifest, StrictModel
from agentops_domain.opa import Evaluator
from agentops_domain.runner import Bootstrap, Context, Decision, Final
from agentops_domain.tools import ToolValidationError, validate_call
from agentops_domain.wire import strict_json
from agentops_domain.workload import deployment_key, valid_request
from agentops_telemetry.runtime import configure, event, operation
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from agentops_gateway.approvals import approval_status
from agentops_gateway.auth import Authorization, authorize, capability, denied
from agentops_gateway.dispatch import Adapter, Dispatcher
from agentops_gateway.ecs_bootstrap import Broker
from agentops_gateway.invocations import (
    InvocationSettings,
    Proposal,
    journal,
    safe_arguments,
)
from agentops_gateway.model import (
    Price,
    Registry,
    complete,
    deployed_models,
    local_models,
)
from database.connection import postgres_engine, transaction
from database.runtime import hash_capability
from tools.aws.fake import FakeAdapter
from tools.aws.real import AWSAdapter, ProfileConfig

LOG = logging.getLogger("agentops.gateway")


class Result(StrictModel):
    nonce: str = Field(min_length=32, max_length=128, repr=False)
    decision: Decision


def create_app(
    engine: Engine,
    *,
    local_fake: bool,
    registry: Registry | None = None,
    invocations: InvocationSettings | None = None,
    tool_adapter: Adapter | None = None,
    model_prices: Mapping[str, Price] | None = None,
    broker: Broker | None = None,
) -> FastAPI:
    has_aws = invocations is not None and invocations.aws is not None
    if local_fake == has_aws or engine.url.username != "agentops_gateway":
        raise ValueError(
            "Select an exclusive gateway mode and the dedicated gateway login."
        )
    dispatcher = (
        Dispatcher(engine, invocations, tool_adapter or FakeAdapter())
        if invocations is not None
        else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async def recover() -> None:
            while dispatcher is not None:
                try:
                    await asyncio.to_thread(dispatcher.expire)
                except SQLAlchemyError:
                    LOG.warning("dispatch_expiry_scan_unavailable")
                await asyncio.sleep(2)

        recovery = asyncio.create_task(recover())
        try:
            yield
        finally:
            recovery.cancel()
            await asyncio.gather(recovery, return_exceptions=True)

    app = FastAPI(
        title="AgentOps private gateway",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.exception_handler(SQLAlchemyError)
    async def database_unavailable(
        request: Request, error: SQLAlchemyError
    ) -> JSONResponse:
        LOG.warning("gateway_database_unavailable")
        return JSONResponse(
            {"detail": "Gateway database unavailable."}, status_code=503
        )

    @app.middleware("http")
    async def trace_gateway(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        with operation(
            "gateway.http", remote_parent=request.headers.get("traceparent")
        ) as span:
            result = await call_next(request)
            span.set_attribute("http.response.status_code", result.status_code)
            route = getattr(request.scope.get("route"), "path", None)
            if isinstance(route, str):
                span.set_attribute("http.route", route)
            event("gateway.response")
            return result

    if broker is not None:
        if local_fake:
            raise ValueError("ECS bootstrap is disabled in local mode.")

        @app.post("/internal/bootstrap")
        async def bootstrap_runner(request: Request) -> Bootstrap:
            body = bytearray()
            async for piece in request.stream():
                body.extend(piece)
                if len(body) > 12000:
                    raise HTTPException(413, "Runner identity proof too large.")
            try:
                proof = IdentityProof.model_validate(strict_json(body))
            except ValueError:
                raise HTTPException(403, "Runner identity rejected.") from None
            return await run_in_threadpool(broker.bootstrap, engine, proof)

    @app.get("/livez")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/internal/invocations/{team}/{execution}/{ordinal}")
    def propose(
        team: UUID, execution: UUID, ordinal: int, authorization: Authorization = None
    ) -> dict[str, str]:
        target = f"/internal/invocations/{team}/{execution}/{ordinal}"
        if invocations is None or not valid_request(
            invocations.worker_key, "POST", target, authorization
        ):
            raise HTTPException(401, "Worker capability is unavailable.")
        state = journal(engine, invocations, Proposal(team, execution, ordinal))
        if state is None:
            raise HTTPException(404, "Tool proposal is unavailable.")
        return {"state": state}

    @app.post("/internal/invocations/{team}/{execution}/{ordinal}/approval")
    def check_approval(
        team: UUID, execution: UUID, ordinal: int, authorization: Authorization = None
    ) -> dict[str, str]:
        target = f"/internal/invocations/{team}/{execution}/{ordinal}/approval"
        if invocations is None or not valid_request(
            invocations.worker_key, "POST", target, authorization
        ):
            raise HTTPException(401, "Worker capability is unavailable.")
        result = approval_status(engine, Proposal(team, execution, ordinal))
        if result is None:
            raise HTTPException(404, "Approval is unavailable.")
        return result

    @app.post("/internal/invocations/{team}/{execution}/{ordinal}/dispatch")
    def dispatch(
        team: UUID, execution: UUID, ordinal: int, authorization: Authorization = None
    ) -> dict[str, str]:
        target = f"/internal/invocations/{team}/{execution}/{ordinal}/dispatch"
        if (
            invocations is None
            or dispatcher is None
            or not valid_request(invocations.worker_key, "POST", target, authorization)
        ):
            raise HTTPException(401, "Worker capability is unavailable.")
        state = dispatcher.execute(Proposal(team, execution, ordinal))
        if state is None:
            raise HTTPException(404, "Invocation is unavailable.")
        return {"state": state}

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

    models = (
        registry if registry is not None else (local_models() if local_fake else {})
    )

    class ModelRequest(StrictModel):
        """The proxy derives all input and provider selection from the turn."""

    @app.post("/internal/turns/{turn_id}/model")
    def model(
        turn_id: UUID, body: ModelRequest, authorization: Authorization = None
    ) -> Decision:
        return complete(
            engine, models, turn_id, capability(authorization), model_prices
        )

    @app.post("/internal/turns/{turn_id}/result", status_code=204)
    async def submit_result(
        turn_id: UUID, request: Request, authorization: Authorization = None
    ) -> Response:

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
            arguments = None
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
                if not safe_arguments(call.arguments):
                    raise HTTPException(422, "Tool proposal failed validation.")
                arguments = call.arguments
                safe = {
                    "kind": "tool_call",
                    "name": decision.name,
                    "version": decision.version,
                    "argument_digest": call.digest.hex(),
                }
            with transaction(engine) as conn:
                item = (
                    authorize(conn, turn_id, hashed) if arguments is not None else None
                )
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
                if (
                    arguments is not None
                    and invocations is not None
                    and item is not None
                ):
                    proposal = Proposal(
                        item["team_id"], item["execution_id"], item["turn"]
                    )
                    conn.execute(
                        text("""
                          INSERT INTO agentops.turn_tool_proposals(team_id,execution_id,ordinal,ciphertext)
                          VALUES (:team,:execution,:ordinal,:ciphertext)
                        """),
                        {
                            "team": proposal.team,
                            "execution": proposal.execution,
                            "ordinal": proposal.ordinal,
                            "ciphertext": proposal.encrypt(
                                invocations.argument_key, arguments
                            ),
                        },
                    )

        await run_in_threadpool(persist)
        return Response(status_code=204)

    return app


def from_environment() -> FastAPI:
    configure("agentops-gateway")
    mode = os.environ.get("AGENTOPS_GATEWAY_MODE")
    environment = os.environ.get("AGENTOPS_ENVIRONMENT", "local")
    aws = None
    raw_prices = os.environ.get("AGENTOPS_MODEL_PRICES", "{}")
    if len(raw_prices.encode()) > 8192:
        raise ValueError("Model pricing configuration exceeded its size limit.")
    prices = TypeAdapter(dict[str, Price]).validate_python(strict_json(raw_prices))
    if mode == "sandbox-aws" and environment == "staging":
        injected = os.environ.get("AGENTOPS_AWS_TOOL_PROFILES_JSON")
        if injected is None:
            with Path(os.environ["AGENTOPS_AWS_TOOL_PROFILES"]).open("rb") as source:
                profile_data = source.read(262145)
        else:
            profile_data = injected.encode()
        if len(profile_data) > 262144:
            raise ValueError("AWS profile configuration exceeds its size limit.")
        aws = AWSAdapter(ProfileConfig.model_validate(strict_json(profile_data)))
    broker = None
    if aws is not None and os.environ.get("AGENTOPS_ENABLE_ECS_BOOTSTRAP") == "1":
        origin = os.environ["AGENTOPS_GATEWAY_ORIGIN"]
        if not private_origin(origin):
            raise ValueError("ECS bootstrap requires a private HTTPS origin.")
        broker = Broker(
            origin,
            os.environ["AWS_REGION"],
            os.environ["AGENTOPS_RUNNER_ROLE_ARN"],
            os.environ["AGENTOPS_RUNNER_ROLE_ID"],
        )
    return create_app(
        postgres_engine(os.environ["AGENTOPS_GATEWAY_DSN"]),
        local_fake=mode == "local-fake" and environment == "local",
        model_prices=prices,
        broker=broker,
        registry=deployed_models() if aws is not None else None,
        invocations=InvocationSettings(
            deployment_key(os.environ["AGENTOPS_WORKER_PROOF_KEY"]),
            deployment_key(os.environ["AGENTOPS_TOOL_ARGUMENT_KEY"]),
            Evaluator(os.environ["AGENTOPS_OPA_ORIGIN"]),
            aws=aws,
        ),
    )
