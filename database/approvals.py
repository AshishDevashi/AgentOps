"""Shared audit and timeline events for the approval state machine."""

from uuid import UUID

from sqlalchemy import Connection

from database.events import append_audit, record_execution_event


def approval_event(
    conn: Connection,
    *,
    team: UUID,
    execution: UUID,
    approval: UUID,
    state: str,
    trace: str,
) -> None:
    record_execution_event(
        conn,
        team=team,
        execution=execution,
        kind="approval.updated",
        payload={"approval_id": str(approval), "state": state},
    )
    append_audit(
        conn,
        action=f"approval.{state.lower()}",
        resource_type="approval",
        resource_id=approval,
        execution_id=execution,
        trace_id=trace,
        metadata={"new_state": state},
    )
