from uuid import uuid4

import httpx
import pytest
from agentops_domain.opa import Evaluator
from agentops_domain.policy import Rules


@pytest.mark.parametrize(
    "defect", ["epoch", "policy_version", "engine", "undefined", "invalid"]
)
def test_policy_client_denies_stale_and_malformed_decisions(defect: str) -> None:
    version, team = uuid4(), uuid4()
    result = {
        "engine": "agentops-policy-v1",
        "epoch": 10,
        "policy_version": str(version),
        "decision": "allow",
        "reason_codes": ["allowed_rule"],
    }
    replacements: dict[str, object] = {
        "epoch": 1,
        "policy_version": str(uuid4()),
        "engine": "stale",
        "invalid": 42,
    }
    envelope = (
        {}
        if defect == "undefined"
        else {
            "result": replacements[defect]
            if defect == "invalid"
            else {**result, defect: replacements[defect]}
        }
    )
    evaluator = Evaluator(
        "http://127.0.0.1:8181",
        httpx.MockTransport(lambda request: httpx.Response(200, json=envelope)),
    )
    verdict = evaluator.fail_closed(Rules(rules=[]), version, 10, team, {})
    assert verdict.decision == "deny" and verdict.reason_codes == ["policy_unavailable"]
