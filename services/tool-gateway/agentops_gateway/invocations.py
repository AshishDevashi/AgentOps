"""Authoritative gateway checks and the immutable invocation journal."""

import json
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_bytes
from uuid import UUID, uuid5

import rfc8785
from agentops_domain.execution import redact
from agentops_domain.manifest import Limits, Manifest, ToolRef
from agentops_domain.opa import Evaluator
from agentops_domain.policy import PreviewInput, Resource, Rules, context_for
from agentops_domain.tools import (
    JSON,
    ValidatedCall,
    validate_call,
)
from agentops_domain.wire import strict_json
from agentops_telemetry.runtime import count
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Connection, Engine, RowMapping, text

from database.connection import transaction
from database.events import append_audit, record_execution_event
from tools.aws.fake import DEMO_INSTANCE
from tools.aws.real import AWSAdapter, Scope

INVOCATION_NAMESPACE = UUID("d6e5f97f-2ea9-4ecf-b0ab-194a113b6d07")


@dataclass(frozen=True)
class InvocationSettings:
    worker_key: bytes = field(repr=False)
    argument_key: bytes = field(repr=False)
    evaluator: Evaluator
    approval_ttl: int = 900
    aws: AWSAdapter | None = None

    def __post_init__(self) -> None:
        if (
            len(self.worker_key) != 32
            or len(self.argument_key) != 32
            or self.worker_key == self.argument_key
            or not 1 <= self.approval_ttl <= 900
        ):
            raise ValueError(
                "Invocation authorization requires separate deployment keys."
            )


@dataclass(frozen=True)
class Proposal:
    team: UUID
    execution: UUID
    ordinal: int

    @property
    def id(self) -> UUID:
        return uuid5(INVOCATION_NAMESPACE, f"{self.execution}:{self.ordinal}")

    @property
    def associated_data(self) -> bytes:
        return f"agentops.tool.v1:{self.team}:{self.execution}:{self.ordinal}".encode()

    def encrypt(self, key: bytes, arguments: JSON) -> bytes:
        nonce = token_bytes(12)
        return nonce + AESGCM(key).encrypt(
            nonce, rfc8785.dumps(arguments), self.associated_data
        )

    def decrypt(self, key: bytes, ciphertext: bytes) -> JSON:
        decoded = strict_json(
            AESGCM(key).decrypt(ciphertext[:12], ciphertext[12:], self.associated_data)
        )
        if not isinstance(decoded, dict):
            raise ValueError("Expected canonical invocation arguments.")
        return decoded

    def aws_scope(self, run: RowMapping) -> Scope:
        return Scope(
            self.team,
            self.execution,
            run["environment"],
            run["account_id"],
            run["region"],
            run["role_alias"],
            run["sandbox"],
        )


class Rejected(ValueError):
    """A stable, redacted reason for denying a tool."""


def safe_arguments(arguments: JSON) -> bool:
    return all(
        not isinstance(value, str) or (value == redact(value) and value.isprintable())
        for value in arguments.values()
    )


def invocation_digest(
    proposal: Proposal, run: RowMapping, tool_version: UUID, arguments: JSON
) -> bytes:
    value = {
        "execution_id": str(proposal.execution),
        "invocation_id": str(proposal.id),
        "agent_version_id": str(run["agent_version_id"]),
        "tool_version_id": str(tool_version),
        "arguments": arguments,
        "environment_id": str(run["environment_id"]),
        "identity_profile_id": str(run["identity_profile_id"]),
        "policy_version_id": str(run["policy_version_id"]),
        "policy_epoch": run["policy_epoch"],
    }
    return sha256(rfc8785.dumps(value)).digest()


def lock_run(conn: Connection, proposal: Proposal) -> RowMapping | None:
    values = {"execution": proposal.execution, "team": proposal.team}
    if not conn.execute(
        text("SELECT agentops.lock_gateway_execution(:execution)"), values
    ).scalar_one():
        return None
    return (
        conn.execute(
            text("""
          SELECT e.*,v.manifest,pv.rules,pv.bundle_digest,p.tool_allowlist,p.role_alias,
            env.slug AS environment,env.region,env.account_id,env.sandbox,
            e.deadline_at>clock_timestamp() AND e.started_at IS NOT NULL
              AND e.started_at+make_interval(secs=>(e.limits->>'maxActiveSeconds')::int
                +e.approval_wait_seconds)>coalesce(e.waiting_since,clock_timestamp()) AS within_time,
            a.enabled AND p.enabled AND env.enabled
              AND e.policy_epoch=policy.epoch AND e.policy_version_id=policy.active_version_id
              AND EXISTS (
                SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
                WHERE m.team_id=e.team_id AND m.user_id=e.requester_id
                  AND m.role='operator' AND m.active AND u.active
              ) AS eligible
          FROM agentops.executions e
          JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id
          JOIN agentops.agents a ON a.id=v.agent_id AND a.team_id=e.team_id
          JOIN agentops.identity_profiles p ON p.id=e.identity_profile_id AND p.team_id=e.team_id
            AND p.environment_id=e.environment_id AND p.id=v.identity_profile_id
          JOIN agentops.environments env ON env.id=e.environment_id
          JOIN agentops.policies policy ON policy.id=v.policy_id AND policy.team_id=e.team_id
          JOIN agentops.policy_versions pv ON pv.id=e.policy_version_id AND pv.team_id=e.team_id
            AND pv.policy_id=policy.id
          WHERE e.id=:execution AND e.team_id=:team
        """),
            values,
        )
        .mappings()
        .one_or_none()
    )


def synthetic_resource(run: RowMapping, call: ValidatedCall) -> Resource:
    if not run["sandbox"] or run["account_id"] != "000000000000":
        raise Rejected("environment_not_allowed")
    arguments = call.arguments
    if "region" in arguments and arguments["region"] != run["region"]:
        raise Rejected("resource_out_of_scope")
    if "instance_id" in arguments:
        if arguments["instance_id"] != DEMO_INSTANCE:
            raise Rejected("resource_out_of_scope")
        return Resource(
            known=True, alias="synthetic-instance", tags={"AgentOpsManaged": "true"}
        )
    for field_name, alias in (
        ("log_group_alias", "demo-logs"),
        ("bucket_alias", "demo-bucket"),
        ("role_alias", "demo-role"),
    ):
        if field_name in arguments:
            if arguments[field_name] != alias:
                raise Rejected("resource_out_of_scope")
            return Resource(known=True, alias=alias)
    return Resource(known=True)


def evaluate(
    settings: InvocationSettings,
    proposal: Proposal,
    run: RowMapping,
    call: ValidatedCall,
    installed: RowMapping,
    *,
    budget: int,
) -> tuple[str, list[str]]:
    if run["state"] != "RUNNING" or not run["within_time"] or not run["eligible"]:
        raise Rejected("execution_ineligible")
    if budget <= 0:
        raise Rejected("budget_exhausted")
    tool = ToolRef(name=call.tool.name, version=call.tool.version)
    manifest = Manifest.model_validate(run["manifest"])
    if (
        tool not in manifest.spec.tools
        or tool.model_dump() not in run["tool_allowlist"]
        or not installed["enabled"]
        or installed["digest"] != call.tool.digest
        or installed["risk"] != call.tool.risk
    ):
        raise Rejected("tool_not_allowed")
    if call.tool.risk == "critical":
        raise Rejected("critical_risk")
    if settings.aws is None:
        resource = synthetic_resource(run, call)
    else:
        try:
            resource = settings.aws.resource(proposal.aws_scope(run), call)
        except (ValueError, OSError):
            raise Rejected("resource_verification_denied") from None
    rules = Rules.model_validate(run["rules"])
    if rules.digest() != run["bundle_digest"]:
        raise Rejected("policy_digest_mismatch")
    value = PreviewInput(
        tool=tool,
        environment=run["environment"],
        resource=resource,
        budget_remaining=budget,
    )
    decision = settings.evaluator.fail_closed(
        rules,
        run["policy_version_id"],
        run["policy_epoch"],
        proposal.team,
        context_for(value, team=str(proposal.team), risk=call.tool.risk),
    )
    if decision.decision == "allow" and call.tool.risk == "high":
        return "WAITING_APPROVAL", ["high_risk"]
    return {
        "allow": "AUTHORIZED",
        "require_approval": "WAITING_APPROVAL",
        "deny": "DENIED",
    }[decision.decision], decision.reason_codes


def installed_tool(conn: Connection, name: str, version: int) -> RowMapping | None:
    return (
        conn.execute(
            text("""
          SELECT v.id,v.digest,v.risk,t.enabled
          FROM agentops.tools t JOIN agentops.tool_versions v ON v.tool_id=t.id
          WHERE t.slug=:name AND v.version=:version
        """),
            {"name": name, "version": version},
        )
        .mappings()
        .one_or_none()
    )


def journal(
    engine: Engine, settings: InvocationSettings, proposal: Proposal
) -> str | None:
    from agentops_gateway.approvals import create_approval

    values = {
        "team": proposal.team,
        "execution": proposal.execution,
        "ordinal": proposal.ordinal,
    }
    with transaction(engine, team_id=proposal.team) as conn:
        run = lock_run(conn, proposal)
        if run is None:
            return None
        previous = conn.execute(
            text("""
              SELECT state FROM agentops.execution_steps
              WHERE execution_id=:execution AND ordinal=:ordinal AND kind='tool.decision'
            """),
            values,
        ).scalar_one_or_none()
        if previous is not None:
            return str(previous)
        turn = (
            conn.execute(
                text("""
              SELECT r.safe_result,p.ciphertext FROM agentops.turn_results r
              LEFT JOIN agentops.turn_tool_proposals p
                ON p.execution_id=r.execution_id AND p.team_id=r.team_id AND p.ordinal=r.turn
              WHERE r.team_id=:team AND r.execution_id=:execution AND r.turn=:ordinal
              AND r.safe_result->>'kind'='tool_call'
            """),
                values,
            )
            .mappings()
            .one_or_none()
        )
        if turn is None:
            return None
        state, reasons = "DENIED", ["invalid_proposal"]
        call, installed = None, None
        try:
            result = turn["safe_result"]
            args = proposal.decrypt(settings.argument_key, turn["ciphertext"])
            candidate = validate_call(result["name"], result["version"], args)
            if (
                not safe_arguments(args)
                or candidate.digest.hex() != result["argument_digest"]
            ):
                raise Rejected("invalid_proposal")
            installed = installed_tool(
                conn, candidate.tool.name, candidate.tool.version
            )
            if installed is None:
                raise Rejected("unknown_tool_version")
            call = candidate
            used = conn.execute(
                text("""
                  SELECT count(*) FROM agentops.execution_steps
                  WHERE execution_id=:execution AND kind='tool.decision'
                """),
                values,
            ).scalar_one()
            budget = Limits.model_validate(run["limits"]).max_tool_calls - used
            state, reasons = evaluate(
                settings, proposal, run, call, installed, budget=budget
            )
        except Rejected as error:
            reasons = [str(error)]
        except (TypeError, ValueError, KeyError, InvalidTag):
            reasons = ["invalid_proposal"]

        decision = {
            "DENIED": "deny",
            "AUTHORIZED": "allow",
            "WAITING_APPROVAL": "require_approval",
        }[state]
        payload = {
            "decision": decision,
            "reason_code": reasons[0],
            "turn": proposal.ordinal,
        }
        target, kind = proposal.execution, "execution"
        if installed is not None and call is not None:
            digest = invocation_digest(proposal, run, installed["id"], call.arguments)
            conn.execute(
                text("""
                  INSERT INTO agentops.tool_invocations(
                    id,team_id,execution_id,ordinal,tool_version_id,args_redacted,args_ciphertext,digest,state)
                  VALUES (:id,:team,:execution,:ordinal,:tool,CAST(:args AS jsonb),:ciphertext,
                    :digest,CAST(:state AS agentops.invocation_state))
                """),
                {
                    **values,
                    "id": proposal.id,
                    "tool": installed["id"],
                    "args": json.dumps(call.arguments, allow_nan=False),
                    "ciphertext": turn["ciphertext"],
                    "digest": digest,
                    "state": state,
                },
            )
            if state == "WAITING_APPROVAL":
                create_approval(conn, proposal, run, digest, settings.approval_ttl)
            target, kind = proposal.id, "invocation"
        conn.execute(
            text("""
              INSERT INTO agentops.execution_steps(team_id,execution_id,ordinal,kind,state,redacted_payload)
              VALUES (:team,:execution,:ordinal,'tool.decision',:state,CAST(:payload AS jsonb))
            """),
            {**values, "state": state, "payload": json.dumps(payload)},
        )
        record_execution_event(
            conn,
            team=proposal.team,
            execution=proposal.execution,
            kind="tool.decision",
            payload=payload,
        )
        append_audit(
            conn,
            action="tool.authorize",
            resource_type=kind,
            resource_id=target,
            execution_id=proposal.execution,
            trace_id=run["trace_id"],
            outcome=decision,
            metadata={"reason_codes": reasons, "epoch": run["policy_epoch"]},
        )
        if state == "DENIED" and call is not None:
            count("tool_calls", tool=call.tool.name, outcome="denied")
        if reasons[0] == "budget_exhausted":
            count("budget_exhaustions")
        return state
