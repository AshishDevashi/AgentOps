import os
import subprocess
import sys
from uuid import uuid4

from agentops_telemetry.runtime import accepted, duration

from scripts.local_compose import ROOT


def test_telemetry_dimensions_are_finite_and_bounded() -> None:
    assert accepted(
        ("tool", "outcome"), {"tool": "aws.ec2.list_instances", "outcome": "denied"}
    )
    assert not accepted(("tool", "outcome"), {"tool": "unknown", "outcome": "denied"})
    assert not accepted(("provider",), {"provider": str(uuid4())})
    assert not accepted(
        ("provider",), {"provider": "fake", "execution_id": str(uuid4())}
    )
    duration("execution_duration_seconds", float("nan"))


def test_collector_failure_preserves_default_deny() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from uuid import uuid4
from agentops_domain.opa import Evaluator
from agentops_domain.policy import Rules
from agentops_telemetry.runtime import configure, operation
configure('agentops-collector-outage-test')
with operation('test.authorization'):
    result = Evaluator(None).fail_closed(Rules(rules=[]), uuid4(), 1, uuid4(), {})
    assert result.decision == 'deny' and result.reason_codes == ['policy_unavailable']
print(result.decision)
""",
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "PYTHONPATH": "packages/domain-models:packages/telemetry",
            "AGENTOPS_OTLP_ORIGIN": "http://127.0.0.1:1",
        },
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        timeout=12,
        check=True,
    )
    assert result.stdout.strip() == "deny"
