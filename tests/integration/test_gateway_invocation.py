"""Exercise gateway authorization against real PostgreSQL and OPA."""

from secrets import token_bytes
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from agentops_domain.opa import Evaluator
from agentops_domain.policy import Rule, Rules
from agentops_domain.workload import authorize_request
from agentops_gateway.api import create_app
from agentops_gateway.invocations import InvocationSettings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from database.connection import transaction
from database.runtime import issue
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_policy_opa import opa_url as opa_url

pytestmark = pytest.mark.integration


def test_gateway_authorizes_only_scoped_proposals(
    database: Database, opa_url: str
) -> None:
    with sign_in_fixture(database, ("operator", "developer", "viewer")) as browser:
        tool = "aws.ec2.list_instances"
        rules = Rules(
            rules=[
                Rule.model_validate(
                    {
                        "tool": {"name": tool, "version": 1},
                        "decision": "allow",
                        "environments": [f"registry-{browser.team}"],
                    }
                )
            ]
        )
        body = ready_submission(database, browser, rules)
        response = browser.client.post(
            "/api/v1/executions", headers=browser.headers(), json=body
        )
        assert response.status_code == 202, response.json()
        execution = UUID(response.json()["id"])
        worker = database.engines["worker"]
        with transaction(worker, team_id=browser.team) as conn:
            conn.execute(
                text("""
                  UPDATE agentops.executions SET state='RUNNING',started_at=clock_timestamp()
                  WHERE id=:id
                """),
                {"id": execution},
            )
        settings = InvocationSettings(
            token_bytes(32), token_bytes(32), Evaluator(opa_url)
        )
        app = create_app(
            database.engines["gateway"], local_fake=True, invocations=settings
        )

        with (
            TestClient(app) as client,
            patch("tools.aws.fake.FakeAdapter.execute") as adapter,
        ):
            for ordinal, name, args, expected in (
                (1, tool, {"region": "us-east-1"}, "DENIED"),
                (2, tool, {"region": "eu-west-2"}, "AUTHORIZED"),
                (3, "aws.cost.get_usage", {"days": 10}, "DENIED"),
            ):
                capability = issue(worker, browser.team, execution, ordinal)
                runner_headers = {"Authorization": f"Bearer {capability.token}"}
                runner_path = f"/internal/turns/{capability.id}/result"
                decision = {
                    "kind": "tool_call",
                    "name": name,
                    "version": 1,
                    "arguments": args,
                }
                proposal = {"nonce": capability.nonce, "decision": decision}
                if ordinal == 1:
                    invalid = {
                        **decision,
                        "arguments": {"region": "eu-west-2", "command": "fake"},
                    }
                    assert (
                        client.post(
                            runner_path,
                            headers=runner_headers,
                            json={**proposal, "decision": invalid},
                        ).status_code
                        == 422
                    )
                assert (
                    client.post(
                        runner_path, headers=runner_headers, json=proposal
                    ).status_code
                    == 204
                )
                target = f"/internal/invocations/{browser.team}/{execution}/{ordinal}"
                proof = authorize_request(settings.worker_key, "POST", target)
                wrong = target.replace(str(browser.team), str(uuid4()))
                assert client.post(target, headers=runner_headers).status_code == 401
                assert (
                    client.post(wrong, headers={"Authorization": proof}).status_code
                    == 401
                )
                assert (
                    client.post(
                        wrong,
                        headers={
                            "Authorization": authorize_request(
                                settings.worker_key, "POST", wrong
                            )
                        },
                    ).status_code
                    == 404
                )
                assert client.post(target, headers={"Authorization": proof}).json() == {
                    "state": expected
                }
                assert client.post(target, headers={"Authorization": proof}).json() == {
                    "state": expected
                }
            adapter.assert_not_called()

        with database.engines["migration"].begin() as conn:
            invocations = conn.execute(
                text("""
                  SELECT id,state,args_ciphertext FROM agentops.tool_invocations
                  WHERE execution_id=:id ORDER BY ordinal
                """),
                {"id": execution},
            ).all()
            assert [row.state for row in invocations] == [
                "DENIED",
                "AUTHORIZED",
                "DENIED",
            ]
            assert b"eu-west-2" not in invocations[1].args_ciphertext
            assert (
                conn.execute(
                    text(
                        "SELECT count(*) FROM agentops.audit_events WHERE execution_id=:id AND action='tool.authorize'"
                    ),
                    {"id": execution},
                ).scalar_one()
                == 3
            )
            with pytest.raises(DBAPIError) as rejected:
                conn.execute(
                    text(
                        "UPDATE agentops.tool_invocations SET ordinal=12 WHERE id=:id"
                    ),
                    {"id": invocations[0].id},
                )
            assert getattr(rejected.value.orig, "sqlstate", None) == "55000"
