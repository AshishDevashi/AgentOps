"""Control API composition root."""

import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4

from agentops_domain.manifest import LOCAL_MODELS, configured_model_catalog
from agentops_domain.opa import Evaluator
from agentops_telemetry.runtime import configure, count, event, operation, trace_headers
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from agentops_api import (
    agents,
    approvals,
    audit,
    auth,
    executions,
    overview,
    policies,
    tools,
    workspace,
)
from agentops_api.ingress import BoundedRequests
from agentops_api.oidc import OIDC, Settings
from agentops_api.portal import mount_portal
from agentops_api.problems import Problem, problem_response
from database.connection import postgres_engine
from database.telemetry import register_gauges

LOG = logging.getLogger("agentops.control")


def create_app(
    *,
    settings: Settings,
    engine: Engine,
    opa_endpoint: str | None = None,
    audit_reader: Engine | None = None,
    portal_dir: Path | None = None,
    model_catalog: frozenset[tuple[str, str]] = LOCAL_MODELS,
) -> FastAPI:
    if engine.url.username != "agentops_control":
        raise ValueError("The Control API requires the dedicated runtime login.")
    if (
        audit_reader is not None
        and audit_reader.url.username != "agentops_audit_reader"
    ):
        raise ValueError("The audit reader requires its dedicated login.")
    app = FastAPI(title="AgentOps Control API", version="1.0.0")
    app.state.services = auth.Services(engine, settings, OIDC(settings))
    app.include_router(auth.router)
    app.include_router(agents.router)
    app.include_router(approvals.router)
    app.include_router(audit.router)
    app.include_router(executions.router)
    app.include_router(overview.router)
    app.state.audit_reader = audit_reader
    app.state.model_catalog = model_catalog
    app.include_router(tools.router)
    app.include_router(policies.router)
    app.include_router(workspace.router)
    app.state.policy_evaluator = Evaluator(opa_endpoint)
    app.add_middleware(BoundedRequests)

    @app.middleware("http")
    async def correlate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = (
            getattr(request.state, "request_id", None) or uuid4().hex
        )
        with operation("control.http", request_id=request.state.request_id) as span:
            context = span.get_span_context()
            request.state.trace_id = (
                f"{context.trace_id:032x}"
                if context.is_valid
                else request.state.request_id
            )
            request.state.trace_parent = trace_headers().get("traceparent")
            result = await call_next(request)
            span.set_attribute("http.response.status_code", result.status_code)
            route = getattr(request.scope.get("route"), "path", None)
            if isinstance(route, str):
                span.set_attribute("http.route", route)
            count("http_requests", status=f"{result.status_code // 100}xx")
            event("http.response", request_id=request.state.request_id)
        result.headers["X-Request-ID"] = request.state.request_id
        result.headers["Cache-Control"] = "no-store"
        return result

    @app.exception_handler(Problem)
    async def handle_problem(request: Request, exc: Problem) -> Response:
        return problem_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(
        request: Request, exc: RequestValidationError
    ) -> Response:
        return problem_response(
            request, Problem(422, "validation_failed", "Request validation failed.")
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_database(request: Request, exc: SQLAlchemyError) -> Response:
        LOG.error("database_error request_id=%s", request.state.request_id)
        return problem_response(
            request, Problem(503, "database_unavailable", "Database operation failed.")
        )

    @app.get("/livez")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready() -> dict[str, str]:
        with engine.begin() as conn:
            if (
                conn.exec_driver_sql("SELECT current_user").scalar_one()
                != "agentops_control"
            ):
                raise Problem(
                    503, "database_unavailable", "Database runtime role is invalid."
                )
            conn.exec_driver_sql("SELECT 1 FROM agentops.web_sessions LIMIT 0")
        return {"status": "ready"}

    if portal_dir is not None:
        mount_portal(app, portal_dir)
    return app


def from_environment() -> FastAPI:
    audit_dsn = os.environ.get("AGENTOPS_AUDIT_READER_DSN")
    portal_dir = Path(__file__).resolve().parents[2] / "web-portal" / "dist"
    engine = postgres_engine(os.environ["AGENTOPS_CONTROL_DSN"])
    if configure("agentops-control"):
        register_gauges(engine)
    return create_app(
        settings=Settings(
            issuer=os.environ["AGENTOPS_OIDC_ISSUER"],
            client_id=os.environ["AGENTOPS_OIDC_CLIENT_ID"],
            origin=os.environ["AGENTOPS_WEB_ORIGIN"],
            signing_key=bytes.fromhex(os.environ["AGENTOPS_BFF_SIGNING_KEY"]),
            client_secret=os.environ.get("AGENTOPS_OIDC_CLIENT_SECRET"),
            proxy=os.environ.get("AGENTOPS_EGRESS_PROXY"),
        ),
        engine=engine,
        opa_endpoint=os.environ.get("AGENTOPS_OPA_ORIGIN"),
        audit_reader=postgres_engine(audit_dsn) if audit_dsn else None,
        model_catalog=(
            LOCAL_MODELS
            if os.environ.get("AGENTOPS_ENVIRONMENT", "local") == "local"
            else configured_model_catalog(
                os.environ.get("AGENTOPS_ALLOWED_MODELS", "[]")
            )
        ),
        portal_dir=portal_dir if portal_dir.is_dir() else None,
    )
