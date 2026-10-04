"""Maintain the gateway side of the approval state machine."""

from datetime import UTC, datetime
from uuid import UUID

from agentops_telemetry.runtime import duration, operation
from sqlalchemy import Connection, Engine, RowMapping, text

from agentops_gateway.invocations import Proposal, lock_run
from database.approvals import approval_event
from database.connection import transaction
from database.events import record_execution_event


def transition_wait(conn: Connection, proposal: Proposal, state: str) -> None:
    waiting = state == "WAITING_APPROVAL"
    row = conn.execute(
        text("""
          UPDATE agentops.executions SET
            state=CAST(:state AS agentops.execution_state),revision=revision+1,
            updated_at=clock_timestamp(),
            waiting_since=CASE WHEN :waiting THEN clock_timestamp() ELSE NULL END,
            approval_wait_seconds=approval_wait_seconds+CASE
              WHEN NOT :waiting AND waiting_since IS NOT NULL
                THEN extract(epoch FROM clock_timestamp()-waiting_since) ELSE 0 END
          WHERE id=:execution AND team_id=:team RETURNING revision
        """),
        {
            "state": state,
            "waiting": waiting,
            "execution": proposal.execution,
            "team": proposal.team,
        },
    ).scalar_one()
    record_execution_event(
        conn,
        team=proposal.team,
        execution=proposal.execution,
        kind="execution.state",
        payload={"state": state, "revision": row},
    )


def create_approval(
    conn: Connection, proposal: Proposal, run: RowMapping, digest: bytes, ttl: int
) -> None:
    approval = conn.execute(
        text("""
          INSERT INTO agentops.approval_requests(team_id,invocation_id,digest,expires_at)
          VALUES (:team,:invocation,:digest,least(:deadline,statement_timestamp()+make_interval(secs=>:ttl)))
          RETURNING id
        """),
        {
            "team": proposal.team,
            "invocation": proposal.id,
            "digest": digest,
            "deadline": run["deadline_at"],
            "ttl": ttl,
        },
    ).scalar_one()
    transition_wait(conn, proposal, "WAITING_APPROVAL")
    approval_event(
        conn,
        team=proposal.team,
        execution=proposal.execution,
        approval=approval,
        state="PENDING",
        trace=run["trace_id"],
    )


def bound_approval(conn: Connection, proposal: Proposal) -> RowMapping | None:
    conn.execute(
        text("SELECT id FROM agentops.tool_invocations WHERE id=:id FOR UPDATE"),
        {"id": proposal.id},
    ).scalar_one_or_none()
    return (
        conn.execute(
            text("""
          SELECT a.id,a.state,a.digest,a.expires_at,
            a.expires_at>clock_timestamp() AS current,
            coalesce(d.decision='approve' AND d.approver_id<>e.requester_id AND EXISTS (
              SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
              WHERE m.team_id=a.team_id AND m.user_id=d.approver_id AND m.role='approver'
                AND m.active AND u.active
            ),false) AS independent
          FROM agentops.approval_requests a
          JOIN agentops.tool_invocations i ON i.id=a.invocation_id AND i.team_id=a.team_id
          JOIN agentops.executions e ON e.id=i.execution_id AND e.team_id=i.team_id
          LEFT JOIN agentops.approval_decisions d ON d.approval_id=a.id AND d.team_id=a.team_id
          WHERE a.team_id=:team AND i.id=:id
          FOR UPDATE OF a
        """),
            {"team": proposal.team, "id": proposal.id},
        )
        .mappings()
        .one_or_none()
    )


def set_approval_state(
    conn: Connection, proposal: Proposal, run: RowMapping, approval: UUID, state: str
) -> None:
    conn.execute(
        text("""
          UPDATE agentops.approval_requests SET state=CAST(:state AS agentops.approval_state),
            revision=revision+1,updated_at=clock_timestamp()
          WHERE id=:approval
        """),
        {"approval": approval, "state": state},
    )
    approval_event(
        conn,
        team=proposal.team,
        execution=proposal.execution,
        approval=approval,
        state=state,
        trace=run["trace_id"],
    )


def consume_approval(
    conn: Connection, proposal: Proposal, run: RowMapping, digest: bytes
) -> bool:
    row = bound_approval(conn, proposal)
    if (
        row is None
        or row["state"] != "APPROVED"
        or not row["current"]
        or not row["independent"]
        or row["digest"] != digest
        or run["state"] != "RUNNING"
        or not run["eligible"]
        or not run["within_time"]
    ):
        return False
    if not conn.execute(
        text("SELECT agentops.lock_dispatch_approver(:id)"), {"id": row["id"]}
    ).scalar_one():
        return False
    set_approval_state(conn, proposal, run, row["id"], "CONSUMED")
    return True


def approval_status(engine: Engine, proposal: Proposal) -> dict[str, str] | None:
    with (
        operation("gateway.approval", execution=proposal.execution),
        transaction(engine, team_id=proposal.team) as conn,
    ):
        run = lock_run(conn, proposal)
        if run is None:
            return None
        approval = bound_approval(conn, proposal)
        if approval is None:
            return None
        state = str(approval["state"])
        updated = state
        if state in {"PENDING", "APPROVED"}:
            if (
                run["state"] not in {"RUNNING", "WAITING_APPROVAL"}
                or not run["eligible"]
                or (state == "APPROVED" and not approval["independent"])
            ):
                updated = "INVALIDATED"
            elif not approval["current"]:
                updated = "EXPIRED" if state == "PENDING" else "INVALIDATED"
        if updated != state:
            set_approval_state(conn, proposal, run, approval["id"], updated)
        if updated in {"REJECTED", "EXPIRED", "INVALIDATED"}:
            conn.execute(
                text("""
                  UPDATE agentops.tool_invocations SET state='DENIED',
                    revision=revision+1,updated_at=clock_timestamp()
                  WHERE id=:id AND state='WAITING_APPROVAL'
                """),
                {"id": proposal.id},
            )
        if run["state"] == "WAITING_APPROVAL" and updated != "PENDING":
            if isinstance(waiting := run["waiting_since"], datetime):
                duration(
                    "approval_wait_seconds",
                    (datetime.now(UTC) - waiting).total_seconds(),
                )
            transition_wait(conn, proposal, "RUNNING")
        return {
            "id": str(approval["id"]),
            "state": updated,
            "expires_at": approval["expires_at"].isoformat(),
        }
