"""Read the team's actual execution and registry counts."""

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from agentops_api.auth import PrincipalDep, ServicesDep, require_team
from database.connection import transaction

router = APIRouter(prefix="/api/v1")


class Overview(BaseModel):
    agents: int
    pending_approvals: int
    executions: dict[str, int]


@router.get("/overview")
def overview(team_id: UUID, principal: PrincipalDep, svc: ServicesDep) -> Overview:
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, {"viewer", "operator", "admin"})
        row = (
            conn.execute(
                text("""
              SELECT
                (SELECT count(*) FROM agentops.agents WHERE team_id=:team) AS agents,
                (SELECT count(*) FROM agentops.approval_requests
                  WHERE team_id=:team AND state='PENDING' AND expires_at>statement_timestamp()) AS pending_approvals,
                coalesce((
                  SELECT jsonb_object_agg(state,total) FROM (
                    SELECT state,count(*) AS total FROM agentops.executions
                    WHERE team_id=:team GROUP BY state
                  ) counts
                ),'{}'::jsonb) AS executions
            """),
                {"team": team_id},
            )
            .mappings()
            .one()
        )
    return Overview.model_validate(dict(row))
