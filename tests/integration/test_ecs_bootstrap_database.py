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
