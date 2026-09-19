from uuid import uuid4

import pytest
from agentops_domain.tools import (
    CATALOG,
    JSON,
    ToolValidationError,
    validate_call,
    validate_result,
)
from jsonschema import Draft202012Validator

from scripts.generate_tool_catalog import CONTRACT, SNAPSHOT, contract, snapshot
from tools.aws.fake import DEMO_INSTANCE, FakeAdapter

GOOD = {
    "aws.ec2.list_instances": {"region": "eu-west-2"},
    "aws.cloudwatch.get_metrics": {
        "instance_id": DEMO_INSTANCE,
        "metric": "CPUUtilization",
        "window_minutes": 5,
    },
    "aws.cloudwatch.query_demo_logs": {"log_group_alias": "demo", "window_minutes": 5},
    "aws.s3.inspect_bucket": {"bucket_alias": "demo"},
    "aws.iam.inspect_demo_role": {"role_alias": "demo"},
    "aws.cost.get_usage": {"days": 30},
    "aws.ec2.reboot_instance": {
        "instance_id": DEMO_INSTANCE,
        "reason": "Synthetic simulation",
    },
}


@pytest.mark.parametrize(("name", "args"), list(GOOD.items()))
def test_fixed_tool_parity(name: str, args: JSON) -> None:
    tool = CATALOG[name]
    Draft202012Validator.check_schema(tool.input_schema)
    Draft202012Validator.check_schema(tool.output_schema)
    call = validate_call(name, 1, args)
    adapter = FakeAdapter()
    invocation = uuid4()
    result = adapter.execute(invocation, call)
    assert adapter.execute(invocation, call) == result
    assert FakeAdapter().execute(invocation, call) == result
    with pytest.raises(ToolValidationError):
        validate_call(name, 1, {**args, "unknown": "synthetic"})
    with pytest.raises(ToolValidationError):
        validate_result(tool, {**result.data, "extra": True})


def test_rejects_unknown_version_and_changed_call() -> None:
    with pytest.raises(ToolValidationError, match="Unknown"):
        validate_call("aws.unapproved.action", 1, {})
    with pytest.raises(ToolValidationError, match="Unknown"):
        validate_call("aws.cost.get_usage", 2, {"days": 1})
    with pytest.raises(ToolValidationError, match="schema"):
        validate_call("aws.cost.get_usage", 1, {"days": True})
    adapter = FakeAdapter()
    invocation = uuid4()
    call = validate_call("aws.cost.get_usage", 1, {"days": 1})
    adapter.execute(invocation, call)
    with pytest.raises(ToolValidationError, match="reused"):
        adapter.execute(invocation, validate_call("aws.cost.get_usage", 1, {"days": 2}))
    call.arguments["days"] = 2
    with pytest.raises(ToolValidationError, match="changed"):
        adapter.execute(uuid4(), call)


def test_catalog_artifacts_match_code() -> None:
    assert set(GOOD) == set(CATALOG)
    assert CONTRACT.read_text() == contract()
    assert SNAPSHOT.read_text() == snapshot()
