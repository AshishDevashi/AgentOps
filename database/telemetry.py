"""Trace database operation types without collecting SQL or parameters."""

from typing import Any

from agentops_telemetry.runtime import operation, snapshot
from opentelemetry.trace import StatusCode
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import SQLAlchemyError


def attach(engine: Engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def begin(
        conn: Any, cursor: Any, statement: str, params: Any, context: Any, many: bool
    ) -> None:
        if context is not None:
            action = (
                statement.lstrip().split(None, 1)[0].upper()
                if statement.strip()
                else "OTHER"
            )
            scope = operation(
                "db."
                + (
                    action
                    if action in {"SELECT", "INSERT", "UPDATE", "DELETE"}
                    else "OTHER"
                )
            )
            span = scope.__enter__()
            span.set_attribute("db.system.name", "postgresql")
            context.agentops_span = scope, span

    def finish(context: Any, success: bool) -> None:
        if context is not None and (entry := getattr(context, "agentops_span", None)):
            scope, span = entry
            if not success:
                span.set_status(StatusCode.ERROR)
            scope.__exit__(None, None, None)
            del context.agentops_span

    @event.listens_for(engine, "after_cursor_execute")
    def complete(
        conn: Any, cursor: Any, stmt: str, parameters: Any, context: Any, many: bool
    ) -> None:
        finish(context, True)

    @event.listens_for(engine, "handle_error")
    def handle_error(context: Any) -> None:
        finish(context.execution_context, False)


def register_gauges(engine: Engine) -> None:
    def query() -> dict[str, float]:
        try:
            with engine.connect() as conn:
                row = (
                    conn.execute(text("SELECT * FROM agentops.telemetry_snapshot()"))
                    .mappings()
                    .one()
                )
                return {key: float(value) for key, value in row.items()}
        except SQLAlchemyError:
            return {}

    snapshot(query)
