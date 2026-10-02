"""Team-scoped environment settings and model usage summaries."""

import os
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from agentops_domain.wire import is_endpoint
from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from agentops_api.auth import PrincipalDep, ServicesDep, require_team
from agentops_api.problems import Problem
from database.connection import transaction

router = APIRouter(prefix="/api/v1")
ROLES = {"operator", "viewer", "developer", "approver", "auditor", "admin"}


class Profile(BaseModel):
    id: UUID
    alias: str
    environment_id: UUID
    environment: str
    region: str
    sandbox: bool
    enabled: bool


class Workspace(BaseModel):
    profiles: list[Profile]
    grafana_origin: str | None


class UsageRow(BaseModel):
    provider: str
    input_tokens: int
    output_tokens: int
    estimated_cost_microusd: int


class Usage(BaseModel):
    start: datetime
    end: datetime
    data: list[UsageRow]


@router.get("/settings")
def workspace(team_id: UUID, principal: PrincipalDep, svc: ServicesDep) -> Workspace:
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, ROLES)
        profiles = (
            conn.execute(
                text("""
              SELECT p.id,p.role_alias AS alias,e.id AS environment_id,e.slug AS environment,e.region,
                e.sandbox,p.enabled AND e.enabled AS enabled
              FROM agentops.identity_profiles p JOIN agentops.environments e ON e.id=p.environment_id
              WHERE p.team_id=:team ORDER BY e.slug,p.role_alias LIMIT 100
            """),
                {"team": team_id},
            )
            .mappings()
            .all()
        )
    grafana = os.environ.get("AGENTOPS_GRAFANA_ORIGIN")
    if grafana and (not is_endpoint(grafana) or urlsplit(grafana).path):
        grafana = None
    return Workspace(
        profiles=[Profile.model_validate(dict(row)) for row in profiles],
        grafana_origin=grafana,
    )


@router.get("/usage")
def usage(
    team_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    after: Annotated[datetime | None, Query(alias="from")] = None,
    before: Annotated[datetime | None, Query(alias="to")] = None,
) -> Usage:
    end = before or datetime.now(UTC)
    start = after or end - timedelta(days=7)
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or not timedelta(0) < end - start <= timedelta(days=31)
    ):
        raise Problem(
            422,
            "invalid_usage_period",
            "Choose a timezone-aware period of at most 31 days.",
        )
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, {"operator", "admin", "auditor"})
        rows = (
            conn.execute(
                text("""
              SELECT provider,sum(input_tokens)::bigint AS input_tokens,sum(output_tokens)::bigint AS output_tokens,
                sum(estimated_cost_microusd)::bigint AS estimated_cost_microusd
              FROM agentops.model_usage WHERE team_id=:team AND created_at>=:start AND created_at<:end
                AND status<>'reserved' GROUP BY provider ORDER BY provider
            """),
                {"team": team_id, "start": start, "end": end},
            )
            .mappings()
            .all()
        )
    return Usage(
        start=start, end=end, data=[UsageRow.model_validate(dict(row)) for row in rows]
    )
