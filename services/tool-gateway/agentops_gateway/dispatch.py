"""Claim once, execute one fixed adapter, and keep uncertain outcomes durable."""

import json
import re
from dataclasses import dataclass
from time import monotonic
from typing import Protocol
from uuid import UUID

from agentops_domain.execution import redact
from agentops_domain.manifest import Limits
from agentops_domain.tools import JSON, ValidatedCall, validate_call, validate_result
from agentops_telemetry.runtime import count, duration, operation
from cryptography.exceptions import InvalidTag
from sqlalchemy import Connection, Engine, RowMapping, text

from agentops_gateway.approvals import (
    bound_approval,
    consume_approval,
    set_approval_state,
)
from agentops_gateway.invocations import (
    InvocationSettings,
    Proposal,
    Rejected,
    evaluate,
    installed_tool,
    invocation_digest,
    lock_run,
    safe_arguments,
)
from database.connection import transaction
from database.events import append_audit, record_execution_event
from tools.aws.real import Scope


class Result(Protocol):
    @property
    def data(self) -> JSON: ...

    @property
    def provider_request_id(self) -> str: ...


class Adapter(Protocol):
    def execute(self, invocation: UUID, call: ValidatedCall) -> Result: ...


@dataclass(frozen=True)
class Claim:
    call: ValidatedCall
    scope: Scope


def sanitized(value: object) -> object:
    if isinstance(value, str):
        return redact("".join(ch for ch in value if ch.isprintable()))
    if isinstance(value, dict):
        return {k: sanitized(item) for k, item in value.items()}
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    return value


def invocation(
    conn: Connection, proposal: Proposal, *, lock: bool
) -> RowMapping | None:
    stmt = """
      SELECT i.*,t.slug,tv.version,i.lease_until>clock_timestamp() AS leased
      FROM agentops.tool_invocations i JOIN agentops.tool_versions tv ON tv.id=i.tool_version_id
      JOIN agentops.tools t ON t.id=tv.tool_id
      WHERE i.id=:id AND i.execution_id=:execution AND i.team_id=:team
    """
    return (
        conn.execute(
            text(stmt + (" FOR UPDATE OF i" if lock else "")),
            {"id": proposal.id, "execution": proposal.execution, "team": proposal.team},
        )
        .mappings()
        .one_or_none()
    )


def persist(
    conn: Connection,
    proposal: Proposal,
    run: RowMapping,
    state: str,
    reason: str,
    *,
    data: JSON | None = None,
    lease_seconds: int = 0,
) -> str:
    conn.execute(
        text("""
          UPDATE agentops.tool_invocations SET state=CAST(:state AS agentops.invocation_state),
            revision=revision+1,updated_at=clock_timestamp(),
            dispatch_started_at=CASE WHEN :state='DISPATCHING' THEN clock_timestamp() ELSE dispatch_started_at END,
            lease_until=CASE WHEN :state='DISPATCHING' THEN clock_timestamp()+make_interval(secs=>:seconds) END,
            outcome_redacted=CAST(:outcome AS jsonb)
          WHERE id=:id
        """),
        {
            "state": state,
            "id": proposal.id,
            "seconds": lease_seconds,
            "outcome": json.dumps(data, allow_nan=False) if data is not None else None,
        },
    )
    record_execution_event(
        conn,
        team=proposal.team,
        execution=proposal.execution,
        kind="tool.dispatch",
        payload={
            "invocation_id": str(proposal.id),
            "state": state,
            "reason_code": reason,
        },
    )
    append_audit(
        conn,
        action="tool.dispatch",
        resource_type="invocation",
        resource_id=proposal.id,
        execution_id=proposal.execution,
        trace_id=run["trace_id"],
        outcome=state.lower(),
        metadata={"reason_codes": [reason]},
    )
    if state == "UNKNOWN" and run["state"] == "RUNNING":
        revision = conn.execute(
            text("""
              UPDATE agentops.executions SET state='NEEDS_RECONCILIATION',revision=revision+1,
                updated_at=clock_timestamp() WHERE id=:id RETURNING revision
            """),
            {"id": proposal.execution},
        ).scalar_one()
        record_execution_event(
            conn,
            team=proposal.team,
            execution=proposal.execution,
            kind="execution.state",
            payload={"state": "NEEDS_RECONCILIATION", "revision": revision},
        )
    return state


class Dispatcher:
    def __init__(
        self,
        engine: Engine,
        settings: InvocationSettings,
        adapter: Adapter,
        *,
        lease_seconds: int = 30,
    ) -> None:
        if not 1 <= lease_seconds <= 60:
            raise ValueError("Dispatch lease is out of bounds.")
        self.engine, self.settings, self.adapter = engine, settings, adapter
        self.lease_seconds = lease_seconds

    def _claim(self, proposal: Proposal) -> Claim | str | None:
        with transaction(self.engine, team_id=proposal.team) as conn:
            run = lock_run(conn, proposal)
            row = invocation(conn, proposal, lock=False)
            if run is None or row is None:
                return None
            state = str(row["state"])
            if state == "DISPATCHING":
                if not row["leased"]:
                    return persist(
                        conn, proposal, run, "UNKNOWN", "dispatch_lease_expired"
                    )
                return state
            if state not in {"AUTHORIZED", "WAITING_APPROVAL"}:
                return state
            if state == "WAITING_APPROVAL" and run["state"] == "WAITING_APPROVAL":
                return state

            reason = "invalid_invocation"
            try:
                locked = conn.execute(
                    text(
                        "SELECT agentops.lock_dispatch_configuration(:execution,:tool)"
                    ),
                    {"execution": proposal.execution, "tool": row["tool_version_id"]},
                ).scalar_one()
                current = lock_run(conn, proposal)
                row = invocation(conn, proposal, lock=True)
                if not locked or row is None or current is None:
                    raise Rejected("execution_ineligible")
                run = current
                args = proposal.decrypt(
                    self.settings.argument_key, row["args_ciphertext"]
                )
                call = validate_call(row["slug"], row["version"], args)
                installed = installed_tool(conn, call.tool.name, call.tool.version)
                digest = invocation_digest(proposal, run, row["tool_version_id"], args)
                if (
                    installed is None
                    or installed["id"] != row["tool_version_id"]
                    or not safe_arguments(args)
                    or digest != row["digest"]
                ):
                    raise Rejected("invocation_binding_invalid")
                used = conn.execute(
                    text("""
                      SELECT count(*) FROM agentops.execution_steps WHERE execution_id=:id
                        AND ordinal<=:ordinal AND kind='tool.decision'
                    """),
                    {"id": proposal.execution, "ordinal": proposal.ordinal},
                ).scalar_one()
                budget = Limits.model_validate(run["limits"]).max_tool_calls - used + 1
                decision, reasons = evaluate(
                    self.settings, proposal, run, call, installed, budget=budget
                )
                if decision == "DENIED":
                    raise Rejected(reasons[0])
                # Recheck the clock after the policy round trip while holding the revocation locks.
                current = lock_run(conn, proposal)
                if (
                    current is None
                    or not current["within_time"]
                    or not current["eligible"]
                ):
                    raise Rejected("execution_ineligible")
                if (
                    decision == "WAITING_APPROVAL" or state == "WAITING_APPROVAL"
                ) and not consume_approval(conn, proposal, current, digest):
                    raise Rejected("approval_unavailable")
                persist(
                    conn,
                    proposal,
                    current,
                    "DISPATCHING",
                    "claimed",
                    lease_seconds=self.lease_seconds,
                )
                return Claim(call, proposal.aws_scope(current))
            except Rejected as error:
                reason = str(error)
            except (ValueError, TypeError, InvalidTag, KeyError):
                reason = "invalid_invocation"
            approval = bound_approval(conn, proposal)
            if approval is not None and approval["state"] in {"PENDING", "APPROVED"}:
                set_approval_state(conn, proposal, run, approval["id"], "INVALIDATED")
            return persist(conn, proposal, run, "DENIED", reason)

    def _finish(self, proposal: Proposal, state: str, outcome: JSON | None) -> str:
        with transaction(self.engine, team_id=proposal.team) as conn:
            run = lock_run(conn, proposal)
            row = invocation(conn, proposal, lock=True)
            if run is None or row is None:
                raise RuntimeError("Dispatch record disappeared.")
            if row["state"] != "DISPATCHING":
                return str(row["state"])
            if not row["leased"] or state == "UNKNOWN":
                return persist(
                    conn, proposal, run, "UNKNOWN", "provider_outcome_unknown"
                )
            return persist(
                conn, proposal, run, state, "provider_completed", data=outcome
            )

    def execute(self, proposal: Proposal) -> str | None:
        claim = self._claim(proposal)
        if not isinstance(claim, Claim):
            return claim
        started = monotonic()
        tool = claim.call.tool.name
        try:
            with operation("gateway.tool", execution=proposal.execution) as span:
                span.set_attribute("agentops.tool", tool)
                result: Result = (
                    self.adapter.execute(proposal.id, claim.call)
                    if self.settings.aws is None
                    else self.settings.aws.execute(claim.scope, claim.call)
                )
            validate_result(claim.call.tool, result.data)
            cleaned = sanitized(result.data)
            if not isinstance(cleaned, dict) or not re.fullmatch(
                r"[a-zA-Z0-9/_+=-]{8,128}", result.provider_request_id
            ):
                raise ValueError("Adapter response is unavailable.")
            validate_result(claim.call.tool, cleaned)
        except (RuntimeError, OSError, ValueError, TypeError):
            state = self._finish(proposal, "UNKNOWN", None)
            count("tool_calls", tool=tool, outcome=state.lower())
            return state
        finally:
            duration("tool_call_duration_seconds", monotonic() - started, tool=tool)
        state = self._finish(
            proposal,
            "SUCCEEDED",
            {"data": cleaned, "request_id": result.provider_request_id},
        )
        count("tool_calls", tool=tool, outcome=state.lower())
        return state

    def expire(self) -> None:
        with transaction(self.engine) as conn:
            expired = conn.execute(
                text(
                    "SELECT team_id,execution_id,ordinal FROM agentops.expired_dispatches()"
                )
            ).all()
        for team, execution, ordinal in expired:
            self._finish(Proposal(team, execution, ordinal), "UNKNOWN", None)
