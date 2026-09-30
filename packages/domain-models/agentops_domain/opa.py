"""Bounded client for the reviewed OPA evaluation entry point."""

import json
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from agentops_telemetry.runtime import count, operation, trace_headers
from pydantic import ValidationError

from agentops_domain.policy import ENGINE, Decision, PolicyVerdict, Rules
from agentops_domain.tools import JSON
from agentops_domain.wire import is_endpoint


class PolicyUnavailable(RuntimeError):
    """The configured policy service cannot supply a current decision."""


class Evaluator:
    def __init__(
        self, endpoint: str | None, transport: httpx.BaseTransport | None = None
    ) -> None:
        if endpoint is not None and (
            not is_endpoint(endpoint) or urlsplit(endpoint).path
        ):
            raise ValueError("OPA requires a configured origin.")
        self.endpoint = endpoint
        self.transport = transport

    def decision(
        self, rules: Rules, version: UUID, epoch: int, team: UUID, context: JSON
    ) -> Decision:
        if not self.endpoint:
            raise PolicyUnavailable("OPA is unavailable.")
        payload = {
            **rules.compile(),
            "policy_version": str(version),
            "epoch": epoch,
            "team_id": str(team),
            "context": context,
        }
        try:
            with (
                operation("policy.evaluate"),
                httpx.Client(
                    timeout=2, trust_env=False, transport=self.transport
                ) as client,
            ):
                with client.stream(
                    "POST",
                    self.endpoint + "/v1/data/agentops/policy_v1/evaluation",
                    json={"input": payload},
                    headers=trace_headers(),
                ) as response:
                    response.raise_for_status()
                    content = bytearray()
                    for chunk in response.iter_bytes():
                        content.extend(chunk)
                        if len(content) > 16384:
                            raise ValueError("Policy response was too large.")
            envelope = json.loads(content)
            verdict = PolicyVerdict.model_validate(envelope["result"])
            if (
                verdict.engine != ENGINE
                or verdict.policy_version != str(version)
                or verdict.epoch != epoch
            ):
                raise ValueError("Policy decision is stale.")
            return Decision(
                decision=verdict.decision,
                reason_codes=verdict.reason_codes,
                policy_version=verdict.policy_version,
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError, ValidationError):
            raise PolicyUnavailable("OPA returned no current decision.") from None

    def fail_closed(
        self, rules: Rules, version: UUID, epoch: int, team: UUID, context: JSON
    ) -> Decision:
        try:
            decision = self.decision(rules, version, epoch, team, context)
        except PolicyUnavailable:
            count("policy_unavailable")
            decision = Decision(
                decision="deny",
                reason_codes=["policy_unavailable"],
                policy_version=str(version),
            )
        count("policy_decisions", decision=decision.decision)
        return decision
