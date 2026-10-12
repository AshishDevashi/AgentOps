from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import text

from database.connection import transaction
from database.runtime import hash_capability, issue
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission

pytestmark = pytest.mark.integration


def test_task_binding_is_scoped_and_consumed_once(database: Database) -> None:
    with sign_in_fixture(database, ("operator", "developer", "admin")) as owner:
        fields = ready_submission(database, owner)
        submitted = owner.client.post(
            "/api/v1/executions", headers=owner.headers(), json=fields
        )
        assert submitted.status_code == 202
        from uuid import UUID

        execution = UUID(submitted.json()["id"])
        worker = database.engines["worker"]
        gateway = database.engines["gateway"]
        with transaction(worker, team_id=owner.team) as conn:
            conn.execute(
                text("UPDATE agentops.executions SET state='RUNNING' WHERE id=:id"),
                {"id": execution},
            )
        turn = issue(worker, owner.team, execution, 1)
        challenge = uuid4()
        task = "arn:aws:ecs:eu-west-2:123456789012:task/agentops-staging/" + "a" * 32
        with transaction(worker, team_id=owner.team) as conn:
            conn.execute(
                text(
                    "UPDATE agentops.runtime_sessions SET bootstrap_task=:task,bootstrap_challenge=:challenge WHERE id=:id"
                ),
                {"task": task, "challenge": challenge, "id": turn.id},
            )
        arguments = {
            "id": turn.id,
            "challenge": challenge,
            "task": task,
            "token": hash_capability("synthetic-issued-token"),
            "nonce": hash_capability("synthetic-issued-nonce"),
        }

        def claim() -> bool:
            with transaction(gateway) as conn:
                return bool(
                    conn.execute(
                        text(
                            "SELECT agentops.claim_runner_task(:id,:challenge,:task,:token,:nonce)"
                        ),
                        arguments,
                    ).scalar_one()
                )

        with transaction(gateway) as conn:
            assert (
                conn.execute(
                    text("SELECT agentops.expected_runner_task(:id,:challenge)"),
                    {"id": turn.id, "challenge": uuid4()},
                ).scalar_one()
                is None
            )
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.submit(claim), pool.submit(claim)
            assert sorted([first.result(), second.result()]) == [False, True]
        with transaction(gateway) as conn:
            assert (
                conn.execute(
                    text("SELECT id FROM agentops.runner_session(:id,:token)"),
                    arguments,
                ).scalar_one()
                == turn.id
            )
            assert (
                conn.execute(
                    text("SELECT id FROM agentops.runner_session(:id,:token)"),
                    {"id": turn.id, "token": hash_capability(turn.token)},
                ).first()
                is None
            )


def test_ecs_launch_pins_private_task_and_only_passes_challenge(
    database: Database,
) -> None:
    from uuid import UUID

    from agentops_worker.ecs_launcher import EcsLauncher, Placement

    ecs = "arn:aws:ecs:eu-west-2:123456789012"
    placement = Placement(
        "eu-west-2",
        f"{ecs}:cluster/agentops-staging",
        f"{ecs}:task-definition/agentops-staging-runner:9",
        ("subnet-01234567", "subnet-01234568"),
        "sg-01234567",
    )
    task = f"{ecs}:task/agentops-staging/" + "a" * 32

    with sign_in_fixture(database, ("operator", "developer", "admin")) as owner:
        response = owner.client.post(
            "/api/v1/executions",
            headers=owner.headers(),
            json=ready_submission(database, owner),
        )
        assert response.status_code == 202
        worker = database.engines["worker"]
        execution = UUID(response.json()["id"])
        with transaction(worker, team_id=owner.team) as connection:
            connection.execute(
                text("UPDATE agentops.executions SET state='RUNNING' WHERE id=:id"),
                {"id": execution},
            )
        turn = issue(worker, owner.team, execution, 1)

        class ECS:
            def run_task(self, **fields: object) -> dict[str, object]:
                rendered = str(fields)
                assert turn.token not in rendered and turn.nonce not in rendered
                assert fields["cluster"] == placement.cluster
                assert fields["taskDefinition"] == placement.task
                assert fields["clientToken"] == str(turn.id)
                assert fields["count"] == 1 and fields["enableExecuteCommand"] is False
                assert fields["networkConfiguration"] == {
                    "awsvpcConfiguration": {
                        "subnets": list(placement.subnets),
                        "securityGroups": [placement.group],
                        "assignPublicIp": "DISABLED",
                    }
                }
                return {"tasks": [{"taskArn": task}]}

            def describe_tasks(
                self, *, cluster: str, tasks: list[str]
            ) -> dict[str, object]:
                assert cluster == placement.cluster and tasks == [task]
                return {
                    "tasks": [
                        {"lastStatus": "STOPPED", "containers": [{"exitCode": 0}]}
                    ]
                }

        EcsLauncher(worker, placement).launch(ECS(), turn, 10)
        with transaction(worker, team_id=owner.team) as connection:
            row = connection.execute(
                text(
                    "SELECT bootstrap_task,bootstrap_challenge FROM agentops.runtime_sessions WHERE id=:id"
                ),
                {"id": turn.id},
            ).one()
            assert row.bootstrap_task == task and isinstance(
                row.bootstrap_challenge, UUID
            )
