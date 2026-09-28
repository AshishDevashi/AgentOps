"""Team-scoped approval reads and independent decisions."""

from datetime import datetime
from hmac import compare_digest
from typing import Annotated, Literal
from uuid import UUID

from agentops_domain.execution import redact
from fastapi import APIRouter, Query
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Connection, RowMapping, text

from agentops_api.agents import Reason
from agentops_api.auth import (
    Principal,
    PrincipalDep,
    ServicesDep,
    WriteDep,
    require_team,
)
from agentops_api.problems import Problem
from agentops_api.records import (
    Cursor,
    IdempotencyKey,
    IfMatch,
    Mutation,
    revision_header,
)
from database.approvals import approval_event
from database.connection import set_scope, transaction
from database.events import enqueue

router = APIRouter(prefix="/api/v1/approvals")
READ_ROLES = {"approver", "auditor"}
State = Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED", "INVALIDATED", "CONSUMED"]
Decision = Literal["approve", "reject"]
APPROVAL_INFO = """
  SELECT a.id,a.team_id,tm.organization_id,a.invocation_id,a.created_at,a.expires_at,
    a.revision,a.state,encode(a.digest,'hex') AS digest,i.args_redacted,t.slug AS tool,
    tv.version AS tool_version,tv.risk,i.tool_version_id,i.execution_id,e.agent_version_id,v.version AS agent_version,
    e.requester_id,e.environment_id,env.slug AS environment,e.policy_version_id,
    e.policy_epoch,e.trace_id,i.state AS invocation_state,e.state AS execution_state,
    d.decision,d.reason AS decision_reason,d.approver_id,
    a.expires_at>clock_timestamp() AND e.deadline_at>clock_timestamp() AS current,
    ag.enabled AND p.enabled AND t.enabled AND env.enabled AND policy.epoch=e.policy_epoch
      AND policy.active_version_id=e.policy_version_id
      AND p.tool_allowlist @> jsonb_build_array(jsonb_build_object('name',t.slug,'version',tv.version))
      AND agentops.is_live_operator(a.team_id,e.requester_id) AS eligible
  FROM agentops.approval_requests a
  JOIN agentops.teams tm ON tm.id=a.team_id
  JOIN agentops.tool_invocations i ON i.id=a.invocation_id AND i.team_id=a.team_id
  JOIN agentops.executions e ON e.id=i.execution_id AND e.team_id=i.team_id
  JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id
  JOIN agentops.agents ag ON ag.id=v.agent_id AND ag.team_id=v.team_id
  JOIN agentops.identity_profiles p ON p.id=e.identity_profile_id AND p.team_id=e.team_id
  JOIN agentops.environments env ON env.id=e.environment_id
  JOIN agentops.policies policy ON policy.id=v.policy_id AND policy.team_id=v.team_id
  JOIN agentops.tool_versions tv ON tv.id=i.tool_version_id
  JOIN agentops.tools t ON t.id=tv.tool_id
  LEFT JOIN agentops.approval_decisions d ON d.approval_id=a.id AND d.team_id=a.team_id
"""


class Approval(BaseModel):
    id: UUID
    team_id: UUID
    organization_id: UUID
    execution_id: UUID
    invocation_id: UUID
    agent_version_id: UUID
    agent_version: int
    tool_version_id: UUID
    tool_version: int
    tool: str
    risk: str
    args_redacted: dict[str, object]
    requester_id: UUID
    environment_id: UUID
    environment: str
    policy_version_id: UUID
    policy_epoch: int
    revision: int
    state: State
    digest: str
    created_at: datetime
    expires_at: datetime
    approver_id: UUID | None
    decision: Decision | None
    decision_reason: str | None
    authority: Literal["approver"] = "approver"


class ApprovalPage(BaseModel):
    data: list[Approval]
    next_cursor: str | None


class ApprovalDecision(Reason):
    digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def load(conn: Connection, approval: UUID) -> RowMapping:
    row = (
        conn.execute(text(APPROVAL_INFO + " WHERE a.id=:id"), {"id": approval})
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Problem(
            404, "approval_not_found", "The requested approval is unavailable."
        )
    return row


def locate(
    conn: Connection, principal: Principal, approval: UUID, roles: set[str]
) -> UUID:
    team = conn.execute(
        text("SELECT agentops.locate_approval(:id)"), {"id": approval}
    ).scalar_one()
    if not isinstance(team, UUID):
        raise Problem(
            404, "approval_not_found", "The requested approval is unavailable."
        )
    set_scope(conn, team_id=team, actor_id=principal.user_id)
    require_team(conn, principal, team, roles)
    return team


@router.get("")
def list_approvals(
    principal: PrincipalDep,
    svc: ServicesDep,
    team_id: UUID,
    state: State | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> ApprovalPage:
    scope = f"approvals:{team_id}:{state}"
    page = Cursor.decode(cursor, svc.settings, scope)
    params: dict[str, object] = {"team": team_id, "count": limit + 1}
    statement = APPROVAL_INFO + " WHERE a.team_id=:team"
    if state is not None:
        params["state"] = state
        statement += " AND a.state=:state"
    if page:
        params.update(boundary=page.created_at, id=page.id)
        statement += " AND (a.created_at,a.id)<(:boundary,:id)"
    statement += " ORDER BY a.created_at DESC,a.id DESC LIMIT :count"
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, READ_ROLES)
        rows = conn.execute(text(statement), params).mappings().all()
    data = [Approval.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return ApprovalPage(data=data, next_cursor=next_cursor)


@router.get("/{approval_id}")
def get_approval(
    approval_id: UUID, principal: PrincipalDep, svc: ServicesDep
) -> Approval:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        locate(conn, principal, approval_id, READ_ROLES)
        return Approval.model_validate(dict(load(conn, approval_id)))


@router.post("/{approval_id}/{decision}")
def decide(
    approval_id: UUID,
    decision: Decision,
    body: ApprovalDecision,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
    if_match: IfMatch,
) -> Approval:
    expected = revision_header(if_match)
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, approval_id, {"approver"})
        mutation = Mutation.for_request(
            team,
            principal.user_id,
            "approval.decide",
            key,
            {
                "id": str(approval_id),
                "decision": decision,
                "digest": body.digest,
                "reason": body.reason,
                "revision": expected,
            },
        )
        previous = mutation.previous(conn)
        if previous is not None:
            return Approval.model_validate(previous)
        initial = load(conn, approval_id)
        conn.execute(
            text("SELECT id FROM agentops.executions WHERE id=:id FOR UPDATE"),
            {"id": initial["execution_id"]},
        ).scalar_one()
        if not conn.execute(
            text("SELECT agentops.lock_approval_invocation(:id)"),
            {"id": initial["invocation_id"]},
        ).scalar_one():
            raise Problem(409, "approval_invalidated", "The approval binding changed.")
        conn.execute(
            text("SELECT id FROM agentops.approval_requests WHERE id=:id FOR UPDATE"),
            {"id": approval_id},
        ).scalar_one()
        require_team(conn, principal, team, {"approver"}, meter=False)
        approval = load(conn, approval_id)
        if approval["requester_id"] == principal.user_id:
            raise Problem(403, "self_approval", "An independent approver must decide.")
        if (
            approval["revision"] != expected
            or approval["state"] != "PENDING"
            or not approval["current"]
            or not approval["eligible"]
            or approval["execution_state"] != "WAITING_APPROVAL"
            or approval["invocation_state"] != "WAITING_APPROVAL"
            or not compare_digest(approval["digest"], body.digest)
        ):
            raise Problem(
                409,
                "approval_stale",
                "The approval is unavailable at this revision and digest.",
            )
        state = "APPROVED" if decision == "approve" else "REJECTED"
        conn.execute(
            text("""
              INSERT INTO agentops.approval_decisions(team_id,approval_id,approver_id,decision,reason)
              VALUES (:team,:id,:actor,:decision,:reason)
            """),
            {
                "team": team,
                "id": approval_id,
                "actor": principal.user_id,
                "decision": decision,
                "reason": redact(body.reason),
            },
        )
        conn.execute(
            text("""
              UPDATE agentops.approval_requests SET state=CAST(:state AS agentops.approval_state),
                revision=revision+1,updated_at=clock_timestamp()
              WHERE id=:id
            """),
            {"id": approval_id, "state": state},
        )
        execution = approval["execution_id"]
        approval_event(
            conn,
            team=team,
            execution=execution,
            approval=approval_id,
            state=state,
            trace=approval["trace_id"],
        )
        enqueue(
            conn,
            team=team,
            aggregate=execution,
            kind="approval.updated",
            payload={"approval_id": str(approval_id)},
        )
        response = Approval.model_validate(dict(load(conn, approval_id)))
        mutation.save(conn, approval_id, response)
        return response
