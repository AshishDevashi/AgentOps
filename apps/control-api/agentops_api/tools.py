"""Read-only team tool catalog."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from agentops_domain.tools import JSON, Risk
from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from agentops_api.auth import PrincipalDep, ServicesDep, require_team
from agentops_api.records import Cursor
from database.connection import transaction

router = APIRouter(prefix="/api/v1/tools")


class ToolView(BaseModel):
    id: UUID
    name: str
    version: int
    risk: Risk
    input_schema: JSON
    output_schema: JSON
    digest: str
    created_at: datetime


class ToolPage(BaseModel):
    data: list[ToolView]
    next_cursor: str | None


@router.get("")
def list_tools(
    team_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> ToolPage:
    scope = f"tools:{team_id}"
    page = Cursor.decode(cursor, svc.settings, scope)
    params: dict[str, object] = {"team": team_id, "count": limit + 1}
    query = """
      SELECT v.id,t.slug AS name,v.version,v.risk,v.input_schema,v.output_schema,
        encode(v.digest,'hex') AS digest,v.created_at
      FROM agentops.tool_versions v JOIN agentops.tools t ON t.id=v.tool_id
      WHERE t.enabled AND v.risk<>'critical' AND EXISTS (
        SELECT 1 FROM agentops.identity_profiles p
        JOIN agentops.environments e ON e.id=p.environment_id,
        LATERAL jsonb_array_elements(p.tool_allowlist) AS grant_item
        WHERE p.team_id=:team AND p.enabled AND e.enabled
          AND grant_item->>'name'=t.slug AND grant_item->'version'=to_jsonb(v.version)
      )
    """
    if page is not None:
        query += " AND (v.created_at,v.id)<(:created,:id)"
        params.update(created=page.created_at, id=page.id)
    query += " ORDER BY v.created_at DESC,v.id DESC LIMIT :count"
    with transaction(svc.engine, actor_id=principal.user_id, team_id=team_id) as conn:
        require_team(conn, principal, team_id, {"viewer", "admin"})
        entries = conn.execute(text(query), params).mappings().all()
    data = [ToolView.model_validate(dict(entry)) for entry in entries[:limit]]
    boundary = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(entries) > limit
        else None
    )
    return ToolPage(data=data, next_cursor=boundary)
