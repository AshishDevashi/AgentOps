"""Scoped execution admission, cancellation, and resumable events."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from agentops_domain.execution import TERMINAL, ExecutionState, redact
from agentops_domain.manifest import Limits, Manifest, StrictModel
from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import Connection, RowMapping, text
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from agentops_api.agents import Reason
from agentops_api.auth import (
    Principal,
    PrincipalDep,
    Services,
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
from database.events import append_audit, enqueue, record_execution_event

router = APIRouter(prefix="/api/v1/executions")
READ_ROLES = {"viewer", "operator", "admin"}
COLUMNS = (
    "id,team_id,agent_version_id,requester_id,environment_id,identity_profile_id,"
    "policy_version_id,policy_epoch,created_at,deadline_at,state,revision,limits,"
    "task_redacted,result_redacted,trace_id"
)
MAX_TASK_BYTES = 16384


class LimitsOverride(StrictModel):
    max_tool_calls: int | None = Field(default=None, alias="maxToolCalls", gt=0)
    max_model_turns: int | None = Field(default=None, alias="maxModelTurns", gt=0)
    max_total_tokens: int | None = Field(default=None, alias="maxTotalTokens", gt=0)
    max_active_seconds: int | None = Field(default=None, alias="maxActiveSeconds", gt=0)
    max_elapsed_seconds: int | None = Field(
        default=None, alias="maxElapsedSeconds", gt=0
    )


class Submission(StrictModel):
    team_id: UUID = Field(strict=False)
    agent_version_id: UUID = Field(strict=False)
    environment_id: UUID = Field(strict=False)
    task: Annotated[
        str,
        StringConstraints(
            min_length=1, max_length=MAX_TASK_BYTES, strip_whitespace=True
        ),
    ]
    limits: LimitsOverride | None = None


class Execution(BaseModel):
    id: UUID
    team_id: UUID
    agent_version_id: UUID
    requester_id: UUID
    environment_id: UUID
    identity_profile_id: UUID
    policy_version_id: UUID
    policy_epoch: int
    created_at: datetime
    deadline_at: datetime
    state: ExecutionState
    revision: int
    limits: Limits
    task_redacted: str
    result_redacted: str | None
    trace_id: str


class Page(BaseModel):
    data: list[Execution]
    next_cursor: str | None


def requested_limits(base: Limits, override: LimitsOverride | None) -> Limits:
    top = base.model_dump(by_alias=True)
    updates = override.model_dump(by_alias=True, exclude_none=True) if override else {}
    if any(value > top[key] for key, value in updates.items()):
        raise Problem(
            422, "budget_exceeded", "Requested limits exceed the published ceilings."
        )
    try:
        return Limits.model_validate({**top, **updates})
    except ValidationError:
        raise Problem(
            422, "invalid_budget", "The execution budget is invalid."
        ) from None


def locate(
    conn: Connection, principal: Principal, execution_id: UUID, roles: set[str]
) -> UUID:
    team = conn.execute(
        text("SELECT agentops.locate_execution(:id)"), {"id": execution_id}
    ).scalar_one()
    if not isinstance(team, UUID):
        raise Problem(404, "execution_not_found", "The execution is unavailable.")
    set_scope(conn, team_id=team, actor_id=principal.user_id)
    require_team(conn, principal, team, roles)
    return team


def execution_row(
    conn: Connection, execution_id: UUID, *, lock: bool = False
) -> RowMapping:
    query = f"SELECT {COLUMNS} FROM agentops.executions WHERE id=:id" + (
        " FOR UPDATE" if lock else ""
    )
    row = conn.execute(text(query), {"id": execution_id}).mappings().one_or_none()
    if row is None:
        raise Problem(404, "execution_not_found", "The execution is unavailable.")
    return row


def persist_state_event(conn: Connection, execution: Execution) -> None:
    record_execution_event(
        conn,
        team=execution.team_id,
        execution=execution.id,
        kind="execution.state",
        payload={"state": execution.state, "revision": execution.revision},
    )


@router.post("", status_code=202)
def submit(
    request: Request,
    body: Submission,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
) -> Execution:
    task = redact(body.task)
    if (
        "\0" in task
        or max(len(task.encode()), len(body.task.encode())) > MAX_TASK_BYTES
    ):
        raise Problem(422, "invalid_task", "Task must fit within 16 KiB of valid text.")
    team = body.team_id
    pending = Mutation.for_request(
        team,
        principal.user_id,
        "execution.create",
        key,
        body.model_dump(mode="json", by_alias=True),
    )
    with transaction(svc.engine, team_id=team, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team, {"operator"})
        previous = pending.previous(conn)
        if previous is not None:
            return Execution.model_validate(previous)
        selected = conn.execute(
            text("""
          SELECT av.manifest,av.identity_profile_id,p.active_version_id,p.epoch
          FROM agentops.agent_versions av
          JOIN agentops.agents a ON a.id=av.agent_id AND a.team_id=av.team_id
          JOIN agentops.identity_profiles ip ON ip.id=av.identity_profile_id AND ip.team_id=av.team_id
          JOIN agentops.environments env ON env.id=ip.environment_id
          JOIN agentops.policies p ON p.id=av.policy_id AND p.team_id=av.team_id
          WHERE av.id=:version AND av.team_id=:team AND env.id=:environment
            AND a.enabled AND ip.enabled AND env.enabled AND p.active_version_id IS NOT NULL
        """),
            {
                "version": body.agent_version_id,
                "team": team,
                "environment": body.environment_id,
            },
        ).one_or_none()
        if selected is None:
            raise Problem(
                404,
                "execution_configuration_unavailable",
                "Execution configuration is unavailable.",
            )
        limits = requested_limits(
            Manifest.model_validate(selected.manifest).spec.limits, body.limits
        )
        if (
            conn.execute(
                text("SELECT agentops.execution_capacity(:team)"), {"team": team}
            ).scalar_one()
            is not True
        ):
            raise Problem(
                429, "execution_capacity", "Execution admission limit is reached."
            )
        row = (
            conn.execute(
                text(
                    "INSERT INTO agentops.executions(team_id,agent_version_id,requester_id,environment_id,"
                    "identity_profile_id,policy_version_id,policy_epoch,deadline_at,limits,task_redacted,trace_id,trace_parent) "
                    "VALUES (:team,:version,:actor,:environment,:identity,:policy,:epoch,"
                    "statement_timestamp()+make_interval(secs=>:elapsed),CAST(:limits AS jsonb),:task,:trace,:parent) "
                    f"RETURNING {COLUMNS}"
                ),
                {
                    "team": team,
                    "version": body.agent_version_id,
                    "actor": principal.user_id,
                    "environment": body.environment_id,
                    "identity": selected.identity_profile_id,
                    "policy": selected.active_version_id,
                    "epoch": selected.epoch,
                    "elapsed": limits.max_elapsed_seconds,
                    "limits": limits.model_dump_json(by_alias=True),
                    "task": task,
                    "trace": request.state.trace_id,
                    "parent": request.state.trace_parent,
                },
            )
            .mappings()
            .one()
        )
        result = Execution.model_validate(dict(row))
        persist_state_event(conn, result)
        enqueue(
            conn,
            team=team,
            aggregate=result.id,
            kind="execution.start",
            payload={"execution_id": str(result.id)},
        )
        append_audit(
            conn,
            action="execution.submit",
            resource_type="execution",
            resource_id=result.id,
            execution_id=result.id,
            trace_id=result.trace_id,
            metadata={"new_state": result.state},
        )
        pending.save(conn, result.id, result)
        return result


@router.get("")
def list_executions(
    team_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    state: ExecutionState | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Page:
    scope = f"executions:{team_id}:{state}"
    bound = Cursor.decode(cursor, svc.settings, scope)
    query = f"SELECT {COLUMNS} FROM agentops.executions WHERE team_id=:team"
    params: dict[str, object] = {"team": team_id, "count": limit + 1}
    if state is not None:
        query += " AND state=CAST(:state AS agentops.execution_state)"
        params["state"] = state
    if bound:
        query += " AND (created_at,id)<(:boundary,:id)"
        params.update(boundary=bound.created_at, id=bound.id)
    query += " ORDER BY created_at DESC,id DESC LIMIT :count"
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, READ_ROLES)
        rows = conn.execute(text(query), params).mappings().all()
    data = [Execution.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return Page(data=data, next_cursor=next_cursor)


@router.get("/{execution_id}")
def get_execution(
    execution_id: UUID, principal: PrincipalDep, svc: ServicesDep
) -> Execution:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        locate(conn, principal, execution_id, READ_ROLES)
        return Execution.model_validate(dict(execution_row(conn, execution_id)))


@router.post("/{execution_id}/cancel", status_code=202)
def cancel(
    execution_id: UUID,
    body: Reason,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
    if_match: IfMatch,
) -> Execution:
    expected = revision_header(if_match)
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, execution_id, {"operator", "admin"})
        current = execution_row(conn, execution_id, lock=True)
        if current["requester_id"] != principal.user_id:
            require_team(conn, principal, team, {"admin"}, meter=False)
        pending = Mutation.for_request(
            team,
            principal.user_id,
            "execution.cancel",
            key,
            {
                "id": str(execution_id),
                "reason": body.reason,
                "revision": expected,
            },
        )
        previous = pending.previous(conn)
        if previous is not None:
            return Execution.model_validate(previous)
        if current["revision"] != expected:
            raise Problem(409, "stale_revision", "Execution revision changed.")
        old = current["state"]
        if old not in {"QUEUED", "RUNNING", "WAITING_APPROVAL"}:
            raise Problem(
                409,
                "invalid_transition",
                "Execution cannot be cancelled in its current state.",
            )
        row = (
            conn.execute(
                text(
                    "UPDATE agentops.executions SET state=:state,updated_at=statement_timestamp(),revision=revision+1 "
                    f"WHERE id=:id RETURNING {COLUMNS}"
                ),
                {
                    "state": "CANCELLED" if old == "QUEUED" else "CANCELLING",
                    "id": execution_id,
                },
            )
            .mappings()
            .one()
        )
        result = Execution.model_validate(dict(row))
        persist_state_event(conn, result)
        if old != "QUEUED":
            invalidated = conn.execute(
                text("SELECT agentops.invalidate_cancelled_approvals(:id)"),
                {"id": execution_id},
            ).scalars()
            for approval_id in invalidated:
                approval_event(
                    conn,
                    team=team,
                    execution=execution_id,
                    approval=approval_id,
                    state="INVALIDATED",
                    trace=result.trace_id,
                )
        enqueue(
            conn,
            team=team,
            aggregate=execution_id,
            kind="execution.cancel",
            payload={"execution_id": str(execution_id)},
        )
        append_audit(
            conn,
            action="execution.cancel",
            resource_type="execution",
            resource_id=execution_id,
            execution_id=execution_id,
            trace_id=result.trace_id,
            metadata={"previous_state": old, "new_state": result.state},
        )
        pending.save(conn, execution_id, result)
        return result


class Reconciliation(Reason):
    outcome: Literal["confirmed_succeeded", "confirmed_failed"]


class Resolution(BaseModel):
    id: UUID
    invocation_id: UUID
    execution_id: UUID
    outcome: Literal["confirmed_succeeded", "confirmed_failed"]


@router.post("/{execution_id}/invocations/{invocation_id}/reconcile", status_code=201)
def reconcile(
    execution_id: UUID,
    invocation_id: UUID,
    body: Reconciliation,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
    if_match: IfMatch,
) -> Resolution:
    expected = revision_header(if_match)
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, execution_id, {"admin"})
        mutation = Mutation.for_request(
            team,
            principal.user_id,
            "execution.reconcile",
            key,
            {
                "execution": str(execution_id),
                "invocation": str(invocation_id),
                "revision": expected,
                **body.model_dump(),
            },
        )
        previous = mutation.previous(conn)
        if previous is not None:
            return Resolution.model_validate(previous)
        current = execution_row(conn, execution_id, lock=True)
        if current["revision"] != expected:
            raise Problem(409, "stale_revision", "Execution revision changed.")
        identifier = conn.execute(
            text(
                "SELECT agentops.reconcile_invocation(:id,:invocation,:outcome,:reason)"
            ),
            {
                "id": execution_id,
                "invocation": invocation_id,
                "outcome": body.outcome,
                "reason": redact(body.reason),
            },
        ).scalar_one()
        if not isinstance(identifier, UUID):
            raise Problem(
                409,
                "invocation_not_reconcilable",
                "Invocation has no unresolved outcome.",
            )
        if current["state"] == "NEEDS_RECONCILIATION":
            row = (
                conn.execute(
                    text(
                        """
                  UPDATE agentops.executions SET state='FAILED',revision=revision+1,
                    updated_at=clock_timestamp() WHERE id=:id
                  RETURNING
                """
                        + COLUMNS
                    ),
                    {"id": execution_id},
                )
                .mappings()
                .one()
            )
            persist_state_event(conn, Execution.model_validate(dict(row)))
        record_execution_event(
            conn,
            team=team,
            execution=execution_id,
            kind="tool.reconciled",
            payload={"invocation_id": str(invocation_id), "outcome": body.outcome},
        )
        append_audit(
            conn,
            action="tool.reconcile",
            resource_type="invocation",
            resource_id=invocation_id,
            execution_id=execution_id,
            trace_id=current["trace_id"],
            outcome=body.outcome,
        )
        result = Resolution(
            id=identifier,
            invocation_id=invocation_id,
            execution_id=execution_id,
            outcome=body.outcome,
        )
        mutation.save(conn, invocation_id, result)
        return result


def poll(
    svc: Services, principal: Principal, team: UUID, execution: UUID, after: int
) -> tuple[list[RowMapping], bool]:
    with transaction(svc.engine, team_id=team, actor_id=principal.user_id) as conn:
        active = conn.execute(
            text(
                "SELECT 1 FROM agentops.web_sessions WHERE token_hash=:hash AND user_id=:id "
                "AND expires_at>statement_timestamp()"
            ),
            {"hash": principal.session_hash, "id": principal.user_id},
        ).scalar_one_or_none()
        if not active:
            raise Problem(401, "unauthenticated", "Session is expired.")
        require_team(conn, principal, team, READ_ROLES, meter=False)
        current = execution_row(conn, execution)
        rows = (
            conn.execute(
                text(
                    "SELECT seq,kind,created_at,payload_redacted FROM agentops.execution_events "
                    "WHERE team_id=:team AND execution_id=:execution AND seq>:after ORDER BY seq LIMIT 100"
                ),
                {"team": team, "execution": execution, "after": after},
            )
            .mappings()
            .all()
        )
    return list(rows), current["state"] in TERMINAL


@router.get("/{execution_id}/events")
def stream(
    request: Request,
    execution_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    last: Annotated[str | None, Header(alias="Last-Event-ID", max_length=19)] = None,
) -> StreamingResponse:
    if last is not None and (
        not last.isascii() or not last.isdecimal() or int(last) > 9223372036854775807
    ):
        raise Problem(422, "invalid_event_cursor", "Invalid event cursor.")
    start = int(last) if last else 0
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, execution_id, READ_ROLES)
        if (
            start
            and not conn.execute(
                text(
                    "SELECT 1 FROM agentops.execution_events WHERE team_id=:team AND execution_id=:id AND seq=:seq"
                ),
                {"team": team, "id": execution_id, "seq": start},
            ).scalar_one_or_none()
        ):
            raise Problem(410, "event_cursor_gone", "Reload the execution snapshot.")

    async def events() -> AsyncIterator[str]:
        after, heartbeat = start, monotonic()
        while not await request.is_disconnected():
            try:
                rows, finished = await run_in_threadpool(
                    poll, svc, principal, team, execution_id, after
                )
            except Problem:
                return
            for row in rows:
                after = row["seq"]
                data = json.dumps(
                    {
                        "execution_id": str(execution_id),
                        "seq": after,
                        "timestamp": row["created_at"].isoformat(),
                        "payload": row["payload_redacted"],
                    }
                )
                yield f"id: {after}\nevent: {row['kind']}\ndata: {data}\n\n"
            if finished and len(rows) < 100:
                return
            if monotonic() - heartbeat >= 15:
                yield ": heartbeat\n\n"
                heartbeat = monotonic()
            if len(rows) < 100:
                await asyncio.sleep(1)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
