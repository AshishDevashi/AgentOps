"""Scoped immutable policy drafts, readiness-checked activation, and preview."""

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from agentops_domain.manifest import Slug, StrictModel, ToolRef
from agentops_domain.opa import Evaluator, PolicyUnavailable
from agentops_domain.policy import (
    Decision,
    PreviewInput,
    Resource,
    Rule,
    Rules,
    context_for,
)
from agentops_domain.tools import CATALOG
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Connection, RowMapping, text

from agentops_api.auth import PrincipalDep, ServicesDep, WriteDep, require_team
from agentops_api.problems import Problem
from agentops_api.records import (
    Cursor,
    IdempotencyKey,
    IfMatch,
    Mutation,
    revision_header,
)
from database.connection import set_scope, transaction
from database.events import append_audit, enqueue

router = APIRouter(prefix="/api/v1/policies")
READ_ROLES = {"admin", "auditor"}
POLICY_COLUMNS = "id,team_id,slug,active_version_id,epoch,revision,created_at"


class Draft(StrictModel):
    team_id: UUID = Field(strict=False)
    slug: Slug
    rules: list[Rule] = Field(max_length=100)


class Activation(StrictModel):
    version_id: UUID = Field(strict=False)


class Preview(StrictModel):
    team_id: UUID = Field(strict=False)
    policy_version_id: UUID = Field(strict=False)
    input: PreviewInput


class PolicyView(BaseModel):
    id: UUID
    team_id: UUID
    slug: str
    active_version_id: UUID | None
    epoch: int
    revision: int
    created_at: datetime


class PolicyPage(BaseModel):
    data: list[PolicyView]
    next_cursor: str | None


class PolicyVersion(BaseModel):
    id: UUID
    team_id: UUID
    policy_id: UUID
    version: int
    bundle_digest: str


class PolicyVersionDetail(PolicyVersion):
    created_at: datetime
    rules: Rules


class PolicyVersionPage(BaseModel):
    data: list[PolicyVersionDetail]
    next_cursor: str | None


def get_evaluator(request: Request) -> Evaluator:
    return cast(Evaluator, request.app.state.policy_evaluator)


EvaluatorDep = Annotated[Evaluator, Depends(get_evaluator)]


def version_row(conn: Connection, team: UUID, version: UUID) -> RowMapping:
    row = (
        conn.execute(
            text(
                "SELECT id,policy_id,bundle_digest,rules FROM agentops.policy_versions WHERE id=:id AND team_id=:team"
            ),
            {"id": version, "team": team},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Problem(404, "policy_version_not_found", "Policy version is unavailable.")
    return row


def verified_rules(row: RowMapping) -> Rules:
    try:
        rules = Rules.model_validate(row["rules"])
        if rules.digest() != bytes(row["bundle_digest"]):
            raise ValueError("Bundle digest mismatch.")
        return rules
    except (ValueError, TypeError, ValidationError):
        raise PolicyUnavailable("Policy bundle could not be verified.") from None


@router.get("")
def list_policies(
    team_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> PolicyPage:
    scope = f"policies:{team_id}"
    bound = Cursor.decode(cursor, svc.settings, scope)
    args: dict[str, object] = {"team": team_id, "count": limit + 1}
    query = f"SELECT {POLICY_COLUMNS} FROM agentops.policies WHERE team_id=:team"
    if bound is not None:
        query += " AND (created_at,id)<(:boundary,:id)"
        args.update(boundary=bound.created_at, id=bound.id)
    query += " ORDER BY created_at DESC,id DESC LIMIT :count"
    with transaction(svc.engine, actor_id=principal.user_id, team_id=team_id) as conn:
        require_team(conn, principal, team_id, READ_ROLES)
        rows = conn.execute(text(query), args).mappings().all()
    data = [PolicyView.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return PolicyPage(data=data, next_cursor=next_cursor)


@router.get("/{policy_id}/versions")
def versions(
    policy_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> PolicyVersionPage:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = conn.execute(
            text("SELECT agentops.locate_policy(:id)"), {"id": policy_id}
        ).scalar_one()
        if not isinstance(team, UUID):
            raise Problem(404, "policy_not_found", "Policy is unavailable.")
        set_scope(conn, actor_id=principal.user_id, team_id=team)
        require_team(conn, principal, team, READ_ROLES)
        scope = f"policy-versions:{team}:{policy_id}"
        page = Cursor.decode(cursor, svc.settings, scope)
        query = """
          SELECT id,team_id,policy_id,version,rules,created_at,encode(bundle_digest,'hex') AS bundle_digest
          FROM agentops.policy_versions WHERE policy_id=:policy
        """
        params: dict[str, object] = {"policy": policy_id, "count": limit + 1}
        if page is not None:
            params.update(boundary=page.created_at, id=page.id)
            query += " AND (created_at,id)<(:boundary,:id)"
        query += " ORDER BY created_at DESC,id DESC LIMIT :count"
        rows = conn.execute(text(query), params).mappings().all()
    data = [PolicyVersionDetail.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return PolicyVersionPage(data=data, next_cursor=next_cursor)


@router.post("", status_code=201)
def draft(
    request: Request,
    body: Draft,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
) -> PolicyVersion:
    try:
        rules = Rules(rules=body.rules)
    except ValidationError:
        raise Problem(
            422, "invalid_policy", "Policy contains an unknown tool version."
        ) from None
    pending = Mutation.for_request(
        body.team_id,
        principal.user_id,
        "policy.draft",
        key,
        body.model_dump(mode="json"),
    )
    with transaction(
        svc.engine, actor_id=principal.user_id, team_id=body.team_id
    ) as conn:
        require_team(conn, principal, body.team_id, {"admin"})
        previous = pending.previous(conn)
        if previous is not None:
            return PolicyVersion.model_validate(previous)
        conn.execute(
            text(
                "INSERT INTO agentops.policies(team_id,slug) VALUES (:team,:slug) ON CONFLICT (team_id,slug) DO NOTHING"
            ),
            {"team": body.team_id, "slug": body.slug},
        )
        policy_id = conn.execute(
            text(
                "SELECT id FROM agentops.policies WHERE team_id=:team AND slug=:slug FOR UPDATE"
            ),
            {"team": body.team_id, "slug": body.slug},
        ).scalar_one()
        record = (
            conn.execute(
                text(
                    "INSERT INTO agentops.policy_versions(team_id,policy_id,version,bundle_digest,rules,publisher_id) "
                    "SELECT :team,:policy,coalesce(max(version),0)+1,:digest,CAST(:rules AS jsonb),:actor "
                    "FROM agentops.policy_versions WHERE policy_id=:policy "
                    "RETURNING id,team_id,policy_id,version,encode(bundle_digest,'hex') AS bundle_digest"
                ),
                {
                    "team": body.team_id,
                    "policy": policy_id,
                    "digest": rules.digest(),
                    "rules": rules.model_dump_json(),
                    "actor": principal.user_id,
                },
            )
            .mappings()
            .one()
        )
        result = PolicyVersion.model_validate(dict(record))
        append_audit(
            conn,
            action="policy.draft",
            resource_type="policy_version",
            resource_id=result.id,
            trace_id=request.state.request_id,
            metadata={"version": result.version},
        )
        pending.save(conn, result.id, result)
        return result


@router.post("/{policy_id}/activate")
def activate(
    request: Request,
    policy_id: UUID,
    body: Activation,
    principal: WriteDep,
    svc: ServicesDep,
    evaluator: EvaluatorDep,
    key: IdempotencyKey,
    if_match: IfMatch,
) -> PolicyView:
    expected = revision_header(if_match)
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = conn.execute(
            text("SELECT agentops.locate_policy(:id)"), {"id": policy_id}
        ).scalar_one()
        if not isinstance(team, UUID):
            raise Problem(404, "policy_not_found", "Policy is unavailable.")
        set_scope(conn, actor_id=principal.user_id, team_id=team)
        require_team(conn, principal, team, {"admin"})
        pending = Mutation.for_request(
            team,
            principal.user_id,
            "policy.activate",
            key,
            {
                "policy": str(policy_id),
                "version": str(body.version_id),
                "revision": expected,
            },
        )
        previous = pending.previous(conn)
        if previous is not None:
            return PolicyView.model_validate(previous)
        record = conn.execute(
            text(
                "SELECT epoch,revision FROM agentops.policies WHERE id=:id FOR UPDATE"
            ),
            {"id": policy_id},
        ).one()
        if record.revision != expected:
            raise Problem(409, "stale_revision", "Policy revision has changed.")
        version = version_row(conn, team, body.version_id)
        if version["policy_id"] != policy_id:
            raise Problem(
                404, "policy_version_not_found", "Policy version is unavailable."
            )
        epoch = record.epoch + 1
        probe = PreviewInput(
            tool=ToolRef(name="aws.cost.get_usage", version=1),
            environment="readiness",
            resource=Resource(known=False),
            budget_remaining=1,
        )
        try:
            evaluator.decision(
                verified_rules(version),
                body.version_id,
                epoch,
                team,
                context_for(probe, team=str(team), risk="low"),
            )
        except PolicyUnavailable:
            raise Problem(
                503, "policy_unavailable", "OPA could not verify the proposed policy."
            ) from None
        updated = (
            conn.execute(
                text(
                    "UPDATE agentops.policies SET active_version_id=:version,epoch=:epoch,revision=revision+1,"
                    f"updated_at=statement_timestamp() WHERE id=:id RETURNING {POLICY_COLUMNS}"
                ),
                {"id": policy_id, "epoch": epoch, "version": body.version_id},
            )
            .mappings()
            .one()
        )
        invalidated = conn.execute(
            text("SELECT * FROM agentops.invalidate_policy_approvals(:team,:id)"),
            {"team": team, "id": policy_id},
        ).all()
        for approval, execution, trace_id in invalidated:
            append_audit(
                conn,
                action="approval.invalidated",
                resource_type="approval",
                resource_id=approval,
                execution_id=execution,
                trace_id=trace_id,
                metadata={"epoch": epoch, "reason_codes": ["policy_epoch_changed"]},
            )
            enqueue(
                conn,
                team=team,
                aggregate=execution,
                kind="approval.updated",
                payload={"approval_id": str(approval)},
            )
        result = PolicyView.model_validate(dict(updated))
        append_audit(
            conn,
            action="policy.activate",
            resource_type="policy",
            resource_id=policy_id,
            trace_id=request.state.request_id,
            metadata={"epoch": result.epoch},
        )
        pending.save(conn, policy_id, result)
        return result


@router.post("/evaluate")
def preview(
    body: Preview, principal: PrincipalDep, svc: ServicesDep, evaluator: EvaluatorDep
) -> Decision:
    with transaction(
        svc.engine, actor_id=principal.user_id, team_id=body.team_id
    ) as conn:
        require_team(conn, principal, body.team_id, READ_ROLES)
        version = version_row(conn, body.team_id, body.policy_version_id)
        epoch = conn.execute(
            text("SELECT epoch FROM agentops.policies WHERE id=:id"),
            {"id": version["policy_id"]},
        ).scalar_one()
    tool = CATALOG.get(body.input.tool.name)
    if tool is None or tool.version != body.input.tool.version:
        return Decision(
            decision="deny",
            reason_codes=["unknown_tool"],
            policy_version=str(body.policy_version_id),
        )
    try:
        rules = verified_rules(version)
    except PolicyUnavailable:
        return Decision(
            decision="deny",
            reason_codes=["policy_unavailable"],
            policy_version=str(body.policy_version_id),
        )
    return evaluator.fail_closed(
        rules,
        body.policy_version_id,
        epoch,
        body.team_id,
        context_for(body.input, team=str(body.team_id), risk=tool.risk),
    )
