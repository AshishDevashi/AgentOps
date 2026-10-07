"""Database-backed activities with idempotent runner result recovery."""

import asyncio
import json
import ssl
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import httpx
from agentops_domain.ecs_identity import private_origin
from agentops_domain.execution import TERMINAL, redact
from agentops_domain.manifest import Limits
from agentops_domain.runner import local_gateway_origin
from agentops_domain.workload import authorize_request
from agentops_telemetry.runtime import duration, operation, trace_headers
from sqlalchemy import Connection, Engine, RowMapping, text
from temporalio import activity
from temporalio.exceptions import ApplicationError

from agentops_worker.launcher import launch_local
from agentops_worker.workflow import ApprovalWait, Bounds, ExecutionRef, Finish, Turn
from database.connection import transaction
from database.events import append_audit, record_execution_event
from database.runtime import Capability, issue, revoke

Launcher = Callable[[str, Capability, float], None]


def default_launcher(origin: str, capability: Capability, seconds: float) -> None:
    launch_local(origin, capability, timeout=seconds)


def ids(ref: ExecutionRef) -> tuple[UUID, UUID]:
    return UUID(ref.team_id), UUID(ref.execution_id)


def read_run(conn: Connection, team: UUID, execution: UUID) -> RowMapping:
    return (
        conn.execute(
            text("""
      SELECT e.id,e.team_id,e.state,e.limits,e.trace_id,e.trace_parent,e.deadline_at,e.started_at,
        e.waiting_since,e.approval_wait_seconds,
        a.enabled AND p.enabled AND env.enabled AND e.policy_epoch=policy.epoch
        AND e.policy_version_id=policy.active_version_id AND EXISTS (
          SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
          WHERE m.team_id=e.team_id AND m.user_id=e.requester_id
            AND m.role='operator' AND m.active AND u.active
        ) AS eligible
      FROM agentops.executions e
      JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id
      JOIN agentops.agents a ON a.id=v.agent_id AND a.team_id=e.team_id
      JOIN agentops.identity_profiles p ON p.id=e.identity_profile_id AND p.team_id=e.team_id
      JOIN agentops.environments env ON env.id=e.environment_id
      JOIN agentops.policies policy ON policy.id=v.policy_id AND policy.team_id=e.team_id
      WHERE e.id=:execution AND e.team_id=:team FOR UPDATE OF e
    """),
            {"execution": execution, "team": team},
        )
        .mappings()
        .one()
    )


def transition(
    conn: Connection,
    run: RowMapping,
    state: str,
    reason: str,
    result: str | None = None,
) -> str:
    if run["state"] in TERMINAL:
        current: str = run["state"]
        return current
    if run["state"] == "CANCELLING":
        state, result = "CANCELLED", None
    revision = conn.execute(
        text("""
      UPDATE agentops.executions SET state=CAST(:state AS agentops.execution_state),
        revision=revision+1,updated_at=statement_timestamp(),
        started_at=CASE WHEN :state='RUNNING' THEN coalesce(started_at,statement_timestamp()) ELSE started_at END,
        result_redacted=:result WHERE id=:id AND team_id=:team RETURNING revision
    """),
        {"id": run["id"], "team": run["team_id"], "state": state, "result": result},
    ).scalar_one()
    if state in TERMINAL:
        if isinstance(started := run["started_at"], datetime):
            duration(
                "execution_duration_seconds",
                (datetime.now(UTC) - started).total_seconds(),
            )
        conn.execute(
            text(
                "UPDATE agentops.runtime_sessions SET revoked_at=statement_timestamp() "
                "WHERE execution_id=:id AND revoked_at IS NULL"
            ),
            {"id": run["id"]},
        )
    record_execution_event(
        conn,
        team=run["team_id"],
        execution=run["id"],
        kind="execution.state",
        payload={"state": state, "revision": revision, "reason_code": reason},
    )
    append_audit(
        conn,
        action="execution.transition",
        resource_type="execution",
        resource_id=run["id"],
        execution_id=run["id"],
        trace_id=run["trace_id"],
        metadata={
            "previous_state": str(run["state"]),
            "new_state": state,
            "reason_codes": [reason],
        },
    )
    return state


def remaining(run: RowMapping, budget: Limits) -> float:
    now = datetime.now(UTC)
    deadline: datetime = run["deadline_at"]
    started: datetime | None = run["started_at"]
    elapsed = (deadline - now).total_seconds()
    waiting: datetime | None = run["waiting_since"]
    active = (
        ((waiting or now) - started).total_seconds() - run["approval_wait_seconds"]
        if started
        else 0
    )
    return min(elapsed, budget.max_active_seconds - active)


def result_kind(conn: Connection, execution: UUID, ordinal: int) -> str | None:
    value = conn.execute(
        text(
            "SELECT safe_result->>'kind' FROM agentops.turn_results WHERE execution_id=:id AND turn=:turn"
        ),
        {"id": execution, "turn": ordinal},
    ).scalar_one_or_none()
    return value if isinstance(value, str) else None


class Activities:
    def __init__(
        self,
        engine: Engine,
        origin: str,
        launch: Launcher = default_launcher,
        *,
        worker_key: bytes | None = None,
        workload_ca: ssl.SSLContext | None = None,
    ) -> None:
        valid_origin = (
            local_gateway_origin(origin)
            if workload_ca is None
            else private_origin(origin)
        )
        if engine.url.username != "agentops_worker" or not valid_origin:
            raise ValueError("Temporal activities require the worker login.")
        self.engine, self.origin, self.launch = engine, origin, launch
        self.worker_key = worker_key
        self.workload_ca = workload_ca

    @activity.defn(name="prepare_execution")
    def prepare(self, ref: ExecutionRef) -> Bounds:
        team, execution = ids(ref)
        with transaction(self.engine, team_id=team) as conn:
            run = read_run(conn, team, execution)
            budget = Limits.model_validate(run["limits"])
            state: str = run["state"]
            if state in TERMINAL:
                return Bounds(state, 0, 0, 0)
            if state == "CANCELLING":
                return Bounds(
                    transition(conn, run, "CANCELLED", "cancel_signal"), 0, 0, 0
                )
            window = remaining(run, budget)
            if window <= 0:
                return Bounds(
                    transition(conn, run, "TIMED_OUT", "execution_deadline"), 0, 0, 0
                )
            if not run["eligible"] or state not in {"QUEUED", "RUNNING"}:
                return Bounds(
                    transition(conn, run, "FAILED", "execution_configuration_stale"),
                    0,
                    0,
                    0,
                )
            if state == "QUEUED":
                transition(conn, run, "RUNNING", "worker_started")
            return Bounds(
                "RUNNING",
                budget.max_model_turns,
                budget.max_tool_calls,
                window,
                115 if self.workload_ca else 25,
            )

    def _run_turn(self, turn: Turn) -> str:
        team, execution = ids(turn.ref)
        with transaction(self.engine, team_id=team) as conn:
            run = read_run(conn, team, execution)
            if run["state"] != "RUNNING" or not run["eligible"]:
                return "unavailable"
            prior = result_kind(conn, execution, turn.ordinal)
            if prior:
                return prior
            limit = Limits.model_validate(run["limits"])
            seconds = min(remaining(run, limit), turn.seconds)
            if seconds <= 0 or turn.ordinal > limit.max_model_turns:
                return "unavailable"
            conn.execute(
                text(
                    "UPDATE agentops.runtime_sessions SET revoked_at=statement_timestamp() "
                    "WHERE execution_id=:id AND revoked_at IS NULL"
                ),
                {"id": execution},
            )
        token = issue(
            self.engine,
            team,
            execution,
            turn.ordinal,
            lifetime=min(120 if self.workload_ca else 30, int(seconds) + 2),
        )
        try:
            with operation(
                "worker.agent_turn", execution=execution, link_to=run["trace_parent"]
            ):
                self.launch(self.origin, token, seconds)
        except (ValueError, TimeoutError, RuntimeError):
            revoke(self.engine, team, token.id)
            raise ApplicationError("runner_failed", type="runner_failed") from None
        with transaction(self.engine, team_id=team) as conn:
            outcome = result_kind(conn, execution, turn.ordinal)
        if not outcome:
            raise ApplicationError(
                "runner_result_missing", type="runner_result_missing"
            )
        return outcome

    @activity.defn(name="execute_turn")
    async def run_turn(self, turn: Turn) -> str:
        task = asyncio.create_task(asyncio.to_thread(self._run_turn, turn))
        while not task.done():
            await asyncio.wait({task}, timeout=1)
            if not task.done():
                activity.heartbeat("turn")
        return await task

    @activity.defn(name="deny_tool_proposal")
    def deny(self, turn: Turn) -> None:
        team, execution = ids(turn.ref)
        with transaction(self.engine, team_id=team) as conn:
            run = read_run(conn, team, execution)
            if run["state"] != "RUNNING":
                return
            payload = {
                "decision": "deny",
                "reason_code": "dispatch_unavailable",
                "turn": turn.ordinal,
            }
            marked = conn.execute(
                text(
                    "INSERT INTO agentops.execution_steps(team_id,execution_id,ordinal,kind,state,redacted_payload) "
                    "VALUES (:team,:id,:turn,'tool.decision','DENIED',CAST(:payload AS jsonb)) "
                    "ON CONFLICT (execution_id,ordinal) DO NOTHING RETURNING id"
                ),
                {
                    "team": team,
                    "id": execution,
                    "turn": turn.ordinal,
                    "payload": json.dumps(payload),
                },
            ).scalar_one_or_none()
            if marked:
                record_execution_event(
                    conn,
                    team=team,
                    execution=execution,
                    kind="tool.decision",
                    payload=payload,
                )
                append_audit(
                    conn,
                    action="tool.deny",
                    resource_type="execution",
                    resource_id=execution,
                    execution_id=execution,
                    trace_id=run["trace_id"],
                    outcome="denied",
                    metadata={"reason_codes": ["dispatch_unavailable"]},
                )

    @activity.defn(name="authorize_tool_proposal")
    def authorize_tool(self, turn: Turn) -> str:
        if self.worker_key is None:
            self.deny(turn)
            return "DENIED"
        state = self.gateway_request(turn)["state"]
        if state in ("DENIED", "AUTHORIZED", "WAITING_APPROVAL"):
            return state
        raise ApplicationError(
            "gateway_authorization_unavailable", type="gateway_unavailable"
        )

    def gateway_request(self, turn: Turn, path: str = "") -> dict[str, str]:
        if self.worker_key is None:
            raise ApplicationError(
                "gateway_worker_proof_unavailable", non_retryable=True
            )
        team, execution = ids(turn.ref)
        target = f"/internal/invocations/{team}/{execution}/{turn.ordinal}{path}"
        with transaction(self.engine, team_id=team) as conn:
            linked = conn.execute(
                text("SELECT trace_parent FROM agentops.executions WHERE id=:id"),
                {"id": execution},
            ).scalar_one_or_none()
        try:
            with (
                operation("worker.gateway", execution=execution, link_to=linked),
                httpx.Client(
                    timeout=6, trust_env=False, verify=self.workload_ca or True
                ) as client,
            ):
                response = client.post(
                    self.origin + target,
                    headers={
                        **trace_headers(),
                        "Authorization": authorize_request(
                            self.worker_key, "POST", target
                        ),
                    },
                )
                response.raise_for_status()
                fields = response.json()
            if (
                isinstance(fields, dict)
                and all(
                    isinstance(key, str) and isinstance(value, str)
                    for key, value in fields.items()
                )
                and isinstance(fields.get("state"), str)
            ):
                return fields
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            pass
        raise ApplicationError(
            "gateway_authorization_unavailable", type="gateway_unavailable"
        )

    @activity.defn(name="poll_tool_approval")
    def poll_approval(self, turn: Turn) -> ApprovalWait:
        result = self.gateway_request(turn, "/approval")
        team, execution = ids(turn.ref)
        with transaction(self.engine, team_id=team) as conn:
            run = read_run(conn, team, execution)
            seconds = max(0, remaining(run, Limits.model_validate(run["limits"])))
        return ApprovalWait(
            result["state"], result["id"], result["expires_at"], seconds
        )

    @activity.defn(name="dispatch_tool")
    def dispatch_tool(self, turn: Turn) -> str:
        return self.gateway_request(turn, "/dispatch")["state"]

    @activity.defn(name="finish_execution")
    def finish(self, outcome: Finish) -> str:
        if outcome.state not in TERMINAL:
            raise ApplicationError("invalid_terminal_state", non_retryable=True)
        team, execution = ids(outcome.ref)
        with transaction(self.engine, team_id=team) as conn:
            run = read_run(conn, team, execution)
            if run["state"] in TERMINAL:
                current: str = run["state"]
                return current
            if run["state"] == "NEEDS_RECONCILIATION":
                return "NEEDS_RECONCILIATION"
            state, reason, result = outcome.state, outcome.reason, None
            if (
                reason in {"dispatch_unavailable", "dispatch_outcome_unknown"}
                and conn.execute(
                    text("""
                  SELECT EXISTS (SELECT FROM agentops.tool_invocations
                    WHERE execution_id=:id AND state IN ('UNKNOWN','DISPATCHING'))
                """),
                    {"id": execution},
                ).scalar_one()
            ):
                return transition(conn, run, "NEEDS_RECONCILIATION", reason)
            if state == "SUCCEEDED":
                if remaining(run, Limits.model_validate(run["limits"])) <= 0:
                    state, reason = "TIMED_OUT", "execution_deadline"
                elif not run["eligible"]:
                    state, reason = "FAILED", "execution_configuration_stale"
                else:
                    final = conn.execute(
                        text(
                            "SELECT safe_result->>'text' FROM agentops.turn_results "
                            "WHERE execution_id=:id AND safe_result->>'kind'='final' ORDER BY turn DESC LIMIT 1"
                        ),
                        {"id": execution},
                    ).scalar_one_or_none()
                    if not isinstance(final, str):
                        state, reason = "FAILED", "result_missing"
                    else:
                        result = redact(final)
            if run["state"] != "CANCELLING" and state == "CANCELLED":
                state, reason = "FAILED", "cancel_signal_without_state"
            return transition(conn, run, state, reason, result)
