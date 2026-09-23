from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from agentops_gateway.bootstrap_binding import ExpectedTask, VerifiedIdentity, matches
from agentops_worker.launcher import runner_environment


@pytest.mark.parametrize(
    "defect", ["task", "role", "nonce", "turn", "expired", "audience"]
)
def test_bootstrap_binding_denies_mismatched_identity(defect: str) -> None:
    task_id, account = "1" * 32, "000000000000"
    expected = ExpectedTask(
        f"arn:aws:ecs:eu-west-2:{account}:task/test/{task_id}",
        f"arn:aws:iam::{account}:role/runners/FakeRunner",
        "synthetic-role-id",
        uuid4(),
        uuid4(),
    )
    now = datetime.now(UTC)
    verified = VerifiedIdentity(
        f"arn:aws:sts::{account}:assumed-role/FakeRunner/{task_id}",
        f"synthetic-role-id:{task_id}",
        expected.turn_id,
        expected.challenge,
        "agentops.runner.bootstrap.v1",
        now,
    )
    assert matches(expected, verified, now)
    different = {
        "task": replace(verified, arn=verified.arn.replace(task_id, "2" * 32)),
        "role": replace(verified, principal_id="different-role:" + task_id),
        "nonce": replace(verified, signed_challenge=uuid4()),
        "turn": replace(verified, signed_turn=uuid4()),
        "expired": replace(verified, signed_at=now - timedelta(seconds=31)),
        "audience": replace(verified, audience="other"),
    }
    assert not matches(expected, different[defect], now)


def test_runner_bootstrap_environment_has_no_inherited_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ("DOCKER_HOST", "AGENTOPS_CONTROL_DSN", "AWS_PROFILE", "OPENAI_API_KEY"):
        monkeypatch.setenv(key, "synthetic-forbidden")
    environment = runner_environment()
    assert set(environment) == {
        "PATH",
        "PYTHONPATH",
        "PYTHONDONTWRITEBYTECODE",
        "AWS_EC2_METADATA_DISABLED",
    }
    assert "synthetic-forbidden" not in environment.values()
