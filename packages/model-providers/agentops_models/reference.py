"""Deterministic fake model scenarios for the five published reference manifests."""

import json
from dataclasses import dataclass

from agentops_domain.runner import Final, ToolCall
from agentops_domain.tools import JSON

INSTANCE = "i-00000000000000001"
OUT_OF_SCOPE = "i-00000000000000002"


@dataclass(frozen=True)
class Scenario:
    steps: tuple[tuple[str, JSON], ...]
    report: str


LIST: tuple[str, JSON] = ("aws.ec2.list_instances", {"region": "eu-west-2"})
CPU: tuple[str, JSON] = (
    "aws.cloudwatch.get_metrics",
    {"instance_id": INSTANCE, "metric": "CPUUtilization", "window_minutes": 10},
)
STATUS: tuple[str, JSON] = (
    "aws.cloudwatch.get_metrics",
    {"instance_id": INSTANCE, "metric": "StatusCheckFailed", "window_minutes": 10},
)
SCENARIOS = {
    "aws-infrastructure-investigator": Scenario(
        (LIST, CPU),
        "Synthetic inventory found one running instance and a 12.5% CPU sample. The sample alone cannot establish overall health.",
    ),
    "cloud-security-auditor": Scenario(
        (
            ("aws.s3.inspect_bucket", {"bucket_alias": "demo-bucket"}),
            ("aws.iam.inspect_demo_role", {"role_alias": "demo-role"}),
        ),
        "Synthetic review found four bucket public-access blocks and a role permissions boundary. Review the role's approved policies separately.",
    ),
    "aws-cost-optimizer": Scenario(
        (("aws.cost.get_usage", {"days": 7}), LIST),
        "Synthetic compute cost was USD 1.84. Compare sustained usage and cost before estimating idle capacity or savings.",
    ),
    "incident-investigator": Scenario(
        (
            (
                "aws.cloudwatch.query_demo_logs",
                {"log_group_alias": "demo-logs", "window_minutes": 10},
            ),
            STATUS,
        ),
        "Synthetic logs and a failed instance status check provide evidence of an incident. The available data does not establish a root cause.",
    ),
    "sandbox-remediator": Scenario(
        (
            STATUS,
            (
                "aws.ec2.reboot_instance",
                {
                    "instance_id": INSTANCE,
                    "reason": "Synthetic failed instance status check",
                },
            ),
        ),
        "Synthetic reboot receipt:",
    ),
}


def reference_decision(
    name: str, task: str, turn: int, denials: int, feedback: tuple[str, ...]
) -> Final | ToolCall | None:
    scenario = SCENARIOS.get(name)
    if scenario is None:
        return None
    if denials:
        return Final(
            kind="final",
            text="Synthetic request was denied. No blocked operation was dispatched.",
        )
    if turn > len(scenario.steps):
        if len(feedback) < len(scenario.steps):
            return Final(
                kind="final",
                text="Synthetic report unavailable because validated tool evidence is missing.",
            )
        message = scenario.report
        if name == "sandbox-remediator":
            reply = json.loads(feedback[-1]) if feedback else {}
            receipt = reply.get("request_id") if isinstance(reply, dict) else None
            message = (
                f"{message} {receipt}. A reboot does not establish recovery."
                if isinstance(receipt, str)
                else "Synthetic reboot receipt unavailable."
            )
        return Final(kind="final", text=message)
    tool, arguments = scenario.steps[turn - 1]
    if task == "synthetic:forbidden resource" and tool == "aws.cloudwatch.get_metrics":
        arguments = {**arguments, "instance_id": OUT_OF_SCOPE}
    elif task == "synthetic:malformed arguments":
        arguments = {**arguments, "unexpected_field": "invalid"}
    return ToolCall(kind="tool_call", name=tool, version=1, arguments=arguments)
