import json

import pytest

from scripts.staging_release import SERVICES, Release


def test_release_pins_all_variants_and_refuses_cross_account_tasks() -> None:
    ecs = "arn:aws:ecs:eu-west-2:123456789012"
    env = {
        "AGENTOPS_AWS_ACCOUNT": "123456789012",
        "AWS_REGION": "eu-west-2",
        "AGENTOPS_MIGRATION_TASK": f"{ecs}:task-definition/agentops-staging-migration:1",
        "AGENTOPS_PRIVATE_SUBNETS": "subnet-01234567,subnet-01234568",
        "AGENTOPS_MIGRATION_SECURITY_GROUP": "sg-01234567",
        "AGENTOPS_HEALTH_ORIGIN": "https://agentops.example.invalid",
        "AGENTOPS_SERVICE_REVISIONS": json.dumps(
            {key: f"{ecs}:task-definition/agentops-staging-{key}:2" for key in SERVICES}
        ),
    }
    assert Release.load(env).cluster == f"{ecs}:cluster/agentops-staging"
    for key, replacement in {
        "AGENTOPS_MIGRATION_TASK": f"{ecs}:task-definition/agentops-staging-migration",
        "AGENTOPS_SERVICE_REVISIONS": env["AGENTOPS_SERVICE_REVISIONS"].replace(
            ":123456789012:", ":123456789013:"
        ),
        "AGENTOPS_HEALTH_ORIGIN": "https://untrusted.example.invalid@agentops.example.invalid",
        "AGENTOPS_PRIVATE_SUBNETS": "subnet-01234567,subnet-01234567",
    }.items():
        with pytest.raises(ValueError):
            Release.load({**env, key: replacement})
