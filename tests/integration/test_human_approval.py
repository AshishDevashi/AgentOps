"""Check independent, immutable decisions against real PostgreSQL and OPA."""

from concurrent.futures import ThreadPoolExecutor
from secrets import token_bytes
from uuid import UUID

import pytest
from agentops_domain.opa import Evaluator
from agentops_domain.policy import Rules
from agentops_domain.workload import authorize_request
from agentops_gateway.api import create_app
from agentops_gateway.approvals import consume_approval
from agentops_gateway.invocations import InvocationSettings, Proposal, lock_run
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.connection import transaction
from database.runtime import issue
from tests.integration.browser import Browser, sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_policy_opa import opa_url as opa_url

pytestmark = pytest.mark.integration


def approval_rules(team: UUID) -> Rules:
    return Rules.model_validate(
        {
            "rules": [
                {
                    "tool": {"name": "aws.ec2.list_instances", "version": 1},
                    "decision": "require_approval",
                    "environments": [f"registry-{team}"],
                }
            ]
        }
    )


def request_approval(
    database: Database,
    owner: Browser,
    gateway: TestClient,
    settings: InvocationSettings,
    body: dict[str, str],
) -> tuple[Proposal, str]:
    response = owner.client.post(
        "/api/v1/executions", headers=owner.headers(), json=body
    )
    assert response.status_code == 202, response.json()
    execution = UUID(response.json()["id"])
    worker = database.engines["worker"]
    with transaction(worker, team_id=owner.team) as conn:
        conn.execute(
            text(
                "UPDATE agentops.executions SET state='RUNNING',started_at=clock_timestamp() WHERE id=:id"
            ),
            {"id": execution},
        )
    token = issue(worker, owner.team, execution, 1)
    submitted = gateway.post(
        f"/internal/turns/{token.id}/result",
        headers={"Authorization": f"Bearer {token.token}"},
        json={
            "nonce": token.nonce,
            "decision": {
                "kind": "tool_call",
                "name": "aws.ec2.list_instances",
                "version": 1,
                "arguments": {"region": "eu-west-2"},
            },
        },
    )
    assert submitted.status_code == 204
    path = f"/internal/invocations/{owner.team}/{execution}/1"
    assert post_gateway(gateway, settings, path) == {"state": "WAITING_APPROVAL"}
    return Proposal(owner.team, execution, 1), path + "/approval"


def post_gateway(
    client: TestClient, settings: InvocationSettings, path: str
) -> dict[str, str]:
    response = client.post(
        path,
        headers={"Authorization": authorize_request(settings.worker_key, "POST", path)},
    )
    assert response.status_code == 200, response.json()
    info: dict[str, str] = response.json()
    return info


def test_approval_decision_replay_races_and_consumption(
    database: Database, opa_url: str
) -> None:
    with sign_in_fixture(
        database, ("operator", "developer", "viewer", "approver")
    ) as owner:
        body = ready_submission(database, owner, approval_rules(owner.team))
        settings = InvocationSettings(
            token_bytes(32), token_bytes(32), Evaluator(opa_url)
        )
        gateway = create_app(
            database.engines["gateway"], local_fake=True, invocations=settings
        )
        with (
            TestClient(gateway) as service,
            sign_in_fixture(database, ("approver",), team=owner.team) as independent,
            sign_in_fixture(database, ("approver",)) as outsider,
        ):
            proposal, status_path = request_approval(
                database, owner, service, settings, body
            )
            approval_id = post_gateway(service, settings, status_path)["id"]
            url = f"/api/v1/approvals/{approval_id}"
            assert outsider.client.get(url).status_code == 404
            detail = independent.client.get(url)
            assert detail.status_code == 200, detail.json()
            info = detail.json()
            assert info["args_redacted"] == {"region": "eu-west-2"}
            assert info["state"] == "PENDING" and info["authority"] == "approver"
            decision = {"digest": info["digest"], "reason": "Synthetic review"}
            assert (
                owner.client.post(
                    url + "/approve",
                    headers={**owner.headers(), "If-Match": "1"},
                    json=decision,
                ).status_code
                == 403
            )
            assert (
                independent.client.post(
                    url + "/approve",
                    headers={**independent.headers(), "If-Match": "1"},
                    json={**decision, "digest": "0" * 64},
                ).status_code
                == 409
            )
            approve_headers = {**independent.headers(), "If-Match": "1"}
            reject_headers = {**independent.headers(), "If-Match": "1"}
            with ThreadPoolExecutor(2) as pool:
                outcomes = [
                    future.result()
                    for future in (
                        pool.submit(
                            independent.client.post,
                            url + "/approve",
                            headers=approve_headers,
                            json=decision,
                        ),
                        pool.submit(
                            independent.client.post,
                            url + "/reject",
                            headers=reject_headers,
                            json=decision,
                        ),
                    )
                ]
            assert sorted(item.status_code for item in outcomes) == [200, 409]
            index = 0 if outcomes[0].status_code == 200 else 1
            action, headers = (
                ("approve", approve_headers),
                ("reject", reject_headers),
            )[index]
            response = independent.client.post(
                url + "/" + action, headers=headers, json=decision
            )
            assert response.json() == outcomes[index].json()
            state = post_gateway(service, settings, status_path)["state"]
            assert state == ("APPROVED" if index == 0 else "REJECTED")
            with transaction(database.engines["gateway"], team_id=owner.team) as conn:
                run = lock_run(conn, proposal)
                assert run is not None and run["state"] == "RUNNING"
                assert not consume_approval(conn, proposal, run, bytes(32))
                assert consume_approval(
                    conn, proposal, run, bytes.fromhex(info["digest"])
                ) is (index == 0)
                assert not consume_approval(
                    conn, proposal, run, bytes.fromhex(info["digest"])
                )


def test_approval_cancel_and_expiry_invalidate_authority(
    database: Database, opa_url: str
) -> None:
    with sign_in_fixture(
        database, ("operator", "developer", "viewer", "approver")
    ) as owner:
        body = ready_submission(database, owner, approval_rules(owner.team))
        settings = InvocationSettings(
            token_bytes(32), token_bytes(32), Evaluator(opa_url), approval_ttl=3
        )
        app = create_app(
            database.engines["gateway"], local_fake=True, invocations=settings
        )
        with (
            TestClient(app) as service,
            sign_in_fixture(database, ("approver",), team=owner.team) as approver,
        ):
            expired, path = request_approval(database, owner, service, settings, body)
            approval = post_gateway(service, settings, path)["id"]
            with database.engines["migration"].begin() as conn:
                conn.execute(text("SELECT pg_sleep(3.1)"))
            assert post_gateway(service, settings, path)["state"] == "EXPIRED"
            assert (
                owner.client.get(f"/api/v1/executions/{expired.execution}").json()[
                    "state"
                ]
                == "RUNNING"
            )
            cancelled, path = request_approval(database, owner, service, settings, body)
            identifier = post_gateway(service, settings, path)["id"]
            route = f"/api/v1/executions/{cancelled.execution}"
            run = owner.client.get(route).json()
            assert run["state"] == "WAITING_APPROVAL"
            decision_url = f"/api/v1/approvals/{identifier}"
            detail = approver.client.get(decision_url).json()
            cancelled_response = owner.client.post(
                route + "/cancel",
                headers={**owner.headers(), "If-Match": str(run["revision"])},
                json={"reason": "Synthetic cancellation"},
            )
            assert cancelled_response.status_code == 202, cancelled_response.json()
            assert (
                approver.client.post(
                    decision_url + "/approve",
                    headers={**approver.headers(), "If-Match": "1"},
                    json={
                        "digest": detail["digest"],
                        "reason": "Late synthetic decision",
                    },
                ).status_code
                == 409
            )
            assert post_gateway(service, settings, path)["state"] == "INVALIDATED"
            assert (
                approver.client.get(f"/api/v1/approvals/{approval}").json()["state"]
                == "EXPIRED"
            )
