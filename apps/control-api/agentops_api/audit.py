"""Scoped audit read surface."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlalchemy import Engine, text

from agentops_api.auth import PrincipalDep, ServicesDep, require_team
from agentops_api.problems import Problem
from agentops_api.records import Cursor
from database.connection import transaction

router = APIRouter(prefix="/api/v1/audit")


class Event(BaseModel):
    id: UUID
    team_id: UUID
    actor_type: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: UUID
    execution_id: UUID | None
    outcome: str
    metadata_redacted: dict[str, Any]
    trace_id: str
    sequence: int
    created_at: datetime
    previous_hash: str
    event_hash: str


class Page(BaseModel):
    data: list[Event]
    next_cursor: str | None


@router.get("/events")
def list_audit(
    request: Request,
    team_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    after: Annotated[datetime | None, Query(alias="from")] = None,
    before: Annotated[datetime | None, Query(alias="to")] = None,
    execution_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Page:
    if any(
        value is not None and value.utcoffset() is None for value in (after, before)
    ) or (after is not None and before is not None and after > before):
        raise Problem(
            422, "invalid_time_range", "Use an ordered timezone-aware audit range."
        )
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, {"auditor", "admin"})
    engine = request.app.state.audit_reader
    if not isinstance(engine, Engine):
        raise Problem(503, "audit_unavailable", "The audit reader is unavailable.")
    scope = f"audit:{team_id}:{after}:{before}:{execution_id}"
    boundary = Cursor.decode(cursor, svc.settings, scope)
    query = """
      SELECT id,team_id,actor_type,actor_id,action,resource_type,resource_id,execution_id,
        outcome,metadata_redacted,trace_id,sequence,created_at,encode(previous_hash,'hex') AS previous_hash,
        encode(event_hash,'hex') AS event_hash FROM agentops.audit_events WHERE team_id=:team
    """
    args: dict[str, object] = {"team": team_id, "count": limit + 1}
    if after is not None:
        query += " AND created_at>=:earliest"
        args["earliest"] = after
    if before is not None:
        query += " AND created_at<=:latest"
        args["latest"] = before
    if execution_id is not None:
        query += " AND execution_id=:execution"
        args["execution"] = execution_id
    if boundary is not None:
        query += " AND (created_at,id)<(:boundary,:id)"
        args.update(boundary=boundary.created_at, id=boundary.id)
    query += " ORDER BY created_at DESC,id DESC LIMIT :count"
    with transaction(engine, team_id=team_id, actor_id=principal.user_id) as conn:
        rows = conn.execute(text(query), args).mappings().all()
    data = [Event.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return Page(data=data, next_cursor=next_cursor)
