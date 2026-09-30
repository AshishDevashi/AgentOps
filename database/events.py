"""Transactional audit and outbox operations."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from agentops_telemetry.runtime import count, event
from sqlalchemy import Connection, Engine, text

from database.connection import transaction

JSON = dict[str, Any]


def append_audit(
    conn: Connection,
    *,
    action: str,
    resource_type: str,
    resource_id: UUID,
    trace_id: str,
    outcome: str = "success",
    metadata: JSON | None = None,
    execution_id: UUID | None = None,
) -> UUID:
    result = conn.execute(
        text(
            "SELECT agentops.append_audit(:action,:kind,:resource,:outcome,CAST(:metadata AS jsonb),:trace,:execution)"
        ),
        {
            "action": action,
            "kind": resource_type,
            "resource": resource_id,
            "outcome": outcome,
            "metadata": json.dumps(metadata or {}, allow_nan=False),
            "trace": trace_id,
            "execution": execution_id,
        },
    ).scalar_one()
    if not isinstance(result, UUID):
        raise RuntimeError("Audit append returned an invalid identifier.")
    if action in {"execution.submit", "execution.transition", "execution.cancel"}:
        state = (metadata or {}).get("new_state")
        if isinstance(state, str):
            count("executions", state=state)
            if action == "execution.transition" and state in {"FAILED", "TIMED_OUT"}:
                count("workflow_failures")
    if action == "tool.reconcile":
        count("reconciliations")
    event(action, execution=execution_id)
    return result


def enqueue(
    conn: Connection,
    *,
    team: UUID,
    aggregate: UUID,
    kind: str,
    payload: JSON,
    event_id: UUID | None = None,
) -> UUID:
    identifier = event_id or uuid4()
    data = {
        "id": identifier,
        "team": team,
        "aggregate": aggregate,
        "kind": kind,
        "payload": json.dumps(payload, allow_nan=False),
    }
    created = conn.execute(
        text(
            "INSERT INTO agentops.outbox_events(id,team_id,aggregate_id,kind,payload) "
            "VALUES (:id,:team,:aggregate,:kind,CAST(:payload AS jsonb)) ON CONFLICT (id) DO NOTHING RETURNING id"
        ),
        data,
    ).scalar_one_or_none()
    if created is None:
        matching = conn.execute(
            text(
                "SELECT id FROM agentops.outbox_events WHERE id=:id AND team_id=:team "
                "AND aggregate_id=:aggregate AND kind=:kind AND payload=CAST(:payload AS jsonb)"
            ),
            data,
        ).scalar_one_or_none()
        if matching is None:
            raise ValueError("Outbox event identity is already reserved.")
    return identifier


@dataclass(frozen=True)
class Lease:
    id: UUID
    team_id: UUID
    aggregate_id: UUID
    kind: str
    payload: JSON
    lease_token: UUID
    attempts: int


def claim(engine: Engine, *, limit: int = 10, seconds: int = 30) -> list[Lease]:
    with transaction(engine) as conn:
        rows = conn.execute(
            text(
                "SELECT id,team_id,aggregate_id,kind,payload,lease_token,attempts "
                "FROM agentops.claim_outbox(:count,:seconds,:lease)"
            ),
            {"count": limit, "seconds": seconds, "lease": uuid4()},
        ).mappings()
        return [Lease(**dict(row)) for row in rows]


def finish(conn: Connection, item: Lease, *, success: bool) -> bool:
    return (
        conn.execute(
            text("SELECT agentops.complete_outbox(:id,:lease,:success)"),
            {"id": item.id, "lease": item.lease_token, "success": success},
        ).scalar_one()
        is True
    )


def deliver_transactionally(
    engine: Engine,
    item: Lease,
    consumer: str,
    deliver: Callable[[Connection, Lease], None],
) -> bool:
    """Commit database effects and the receipt under the same lease."""
    with transaction(engine, team_id=item.team_id) as conn:
        active = conn.execute(
            text(
                "SELECT id FROM agentops.outbox_events WHERE id=:id AND lease_token=:lease "
                "AND lease_until>statement_timestamp() AND delivered_at IS NULL FOR UPDATE"
            ),
            {"id": item.id, "lease": item.lease_token},
        ).scalar_one_or_none()
        if active is None:
            return False
        inserted = conn.execute(
            text(
                "INSERT INTO agentops.outbox_receipts(team_id,event_id,consumer) VALUES (:team,:id,:consumer) "
                "ON CONFLICT (event_id,consumer) DO NOTHING RETURNING event_id"
            ),
            {"team": item.team_id, "id": item.id, "consumer": consumer},
        ).scalar_one_or_none()
        if inserted is not None:
            deliver(conn, item)
        if not finish(conn, item, success=True):
            raise RuntimeError("Outbox lease expired during database delivery.")
        return inserted is not None


def record_execution_event(
    conn: Connection,
    *,
    team: UUID,
    execution: UUID,
    kind: str,
    payload: JSON,
) -> None:
    """Append while the caller holds the execution row lock."""
    conn.execute(
        text(
            "INSERT INTO agentops.execution_events(team_id,execution_id,seq,kind,payload_redacted) "
            "SELECT :team,:execution,coalesce(max(seq),0)+1,:kind,CAST(:payload AS jsonb) "
            "FROM agentops.execution_events WHERE execution_id=:execution"
        ),
        {
            "team": team,
            "execution": execution,
            "kind": kind,
            "payload": json.dumps(payload, allow_nan=False),
        },
    )
