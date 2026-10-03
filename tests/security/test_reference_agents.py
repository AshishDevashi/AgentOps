from pathlib import Path

import pytest
from agentops_domain.manifest import parse_manifest
from agentops_domain.runner import Final, ToolCall
from agentops_domain.tools import validate_call
from agentops_models.reference import SCENARIOS, reference_decision


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_reference_manifest_and_script_agree(name: str) -> None:
    manifest = parse_manifest((Path("agents") / name / "v1.yaml").read_bytes())
    steps = SCENARIOS[name].steps
    assert manifest.metadata.name == name
    assert manifest.spec.model.provider == "fake"
    assert manifest.spec.identity_profile == manifest.spec.policy == f"demo-{name}"
    assert len(steps) < manifest.spec.limits.max_model_turns
    for ordinal, (tool, args) in enumerate(steps, 1):
        action = reference_decision(name, "synthetic example", ordinal, 0, ())
        assert isinstance(action, ToolCall)
        assert action.name == tool and action.arguments == args
        validate_call(action.name, action.version, action.arguments)
    assert {item.name for item in manifest.spec.tools} == {tool for tool, _ in steps}
    if name != "sandbox-remediator":
        assert all("reboot" not in tool for tool, _ in steps)
    assert isinstance(reference_decision(name, "denial", 2, 1, ()), Final)
