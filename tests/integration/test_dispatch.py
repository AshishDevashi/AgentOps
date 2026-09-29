"""Exercise crash boundaries and rejection at the gateway dispatch claim."""

from concurrent.futures import ThreadPoolExecutor
from secrets import token_bytes
from unittest.mock import patch
from uuid import UUID

import pytest
from agentops_domain.opa import Evaluator
from agentops_domain.tools import ValidatedCall
from agentops_gateway.api import create_app
from agentops_gateway.dispatch import Claim, Dispatcher
from agentops_gateway.invocations import InvocationSettings
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.integration.browser import Browser, sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_human_approval import (
    approval_rules,
    post_gateway,
    request_approval,
)
from tests.integration.test_policy_opa import opa_url as opa_url
from tools.aws.fake import FakeAdapter, FakeResult

pytestmark = pytest.mark.integration


class CountingAdapter(FakeAdapter):
    def __init__(self, timeout: bool = False) -> None:
        super().__init__()
        self.calls = 0
        self.timeout = timeout

    def execute(self, invocation: UUID, call: ValidatedCall) -> FakeResult:
        self.calls += 1
        if self.timeout:
            raise TimeoutError("Synthetic uncertain request.")
        return super().execute(invocation, call)


def approve(approver: Browser, approval_id: str, decision: str = "approve") -> None:
    item = f"/api/v1/approvals/{approval_id}"
    response = approver.client.get(item)
    assert response.status_code == 200
    receipt = approver.client.post(
        f"{item}/{decision}",
        headers={**approver.headers(), "If-Match": str(response.json()["revision"])},
        json={
            "digest": response.json()["digest"],
            "reason": "Synthetic dispatch review",
        },
    )
    assert receipt.status_code == 200, receipt.json()


def test_dispatch_duplicate_and_revocation(database: Database, opa_url: str) -> None:
    gateway_engine = database.engines["gateway"]
    settings = InvocationSettings(token_bytes(32), token_bytes(32), Evaluator(opa_url))
    adapter = CountingAdapter()
    dispatcher = Dispatcher(gateway_engine, settings, adapter)
    app = create_app(gateway_engine, local_fake=True, invocations=settings)
    with (
        TestClient(app) as client,
        sign_in_fixture(database, ("operator", "developer", "viewer")) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as reviewer,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))
        proposal, path = request_approval(database, owner, client, settings, body)
        assert dispatcher.execute(proposal) == "WAITING_APPROVAL"
        approve(reviewer, post_gateway(client, settings, path)["id"])
        assert post_gateway(client, settings, path)["state"] == "APPROVED"
        with ThreadPoolExecutor(2) as pool:
            observed = list(pool.map(dispatcher.execute, [proposal, proposal]))
        assert "SUCCEEDED" in observed and set(observed) <= {"SUCCEEDED", "DISPATCHING"}
        assert dispatcher.execute(proposal) == "SUCCEEDED"
        assert post_gateway(client, settings, path)["state"] == "CONSUMED"
        assert adapter.calls == 1

        rejected, failed_path = request_approval(
            database, owner, client, settings, body
        )
        approve(reviewer, post_gateway(client, settings, failed_path)["id"], "reject")
        assert post_gateway(client, settings, failed_path)["state"] == "REJECTED"
        assert dispatcher.execute(rejected) == "DENIED"

        revoked, revoked_path = request_approval(
            database, owner, client, settings, body
        )
        approve(reviewer, post_gateway(client, settings, revoked_path)["id"])
        assert post_gateway(client, settings, revoked_path)["state"] == "APPROVED"
        with database.engines["migration"].begin() as conn:
            conn.execute(
                text("UPDATE agentops.memberships SET active=false WHERE user_id=:id"),
                {"id": reviewer.actor},
            )
        assert dispatcher.execute(revoked) == "DENIED"
        assert adapter.calls == 1


def test_dispatch_claim_survives_crashes_without_repeating(
    database: Database, opa_url: str
) -> None:
    gateway_engine = database.engines["gateway"]
    settings = InvocationSettings(token_bytes(32), token_bytes(32), Evaluator(opa_url))
    adapter = CountingAdapter()
    dispatcher = Dispatcher(gateway_engine, settings, adapter)
    app = create_app(gateway_engine, local_fake=True, invocations=settings)
    with (
        TestClient(app) as client,
        sign_in_fixture(
            database, ("operator", "developer", "viewer", "admin")
        ) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as reviewer,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))

        for fault in ("before_call", "after_call", "during_call"):
            proposal, path = request_approval(database, owner, client, settings, body)
            approve(reviewer, post_gateway(client, settings, path)["id"])
            post_gateway(client, settings, path)
            if fault == "before_call":
                assert isinstance(dispatcher._claim(proposal), Claim)
            elif fault == "after_call":
                with patch.object(dispatcher, "_finish", side_effect=SystemExit):
                    with pytest.raises(SystemExit):
                        dispatcher.execute(proposal)
            else:
                failure = CountingAdapter(timeout=True)
                failed_dispatcher = Dispatcher(gateway_engine, settings, failure)
                assert failed_dispatcher.execute(proposal) == "UNKNOWN"
                assert failed_dispatcher.execute(proposal) == "UNKNOWN"
                assert failure.calls == 1
            if fault != "during_call":
                replacement = Dispatcher(gateway_engine, settings, adapter)
                assert replacement.execute(proposal) == "DISPATCHING"
                with database.engines["migration"].begin() as conn:
                    conn.execute(
                        text(
                            "UPDATE agentops.tool_invocations SET lease_until=clock_timestamp() WHERE id=:id"
                        ),
                        {"id": proposal.id},
                    )
                replacement.expire()
                assert replacement.execute(proposal) == "UNKNOWN"
            assert dispatcher.execute(proposal) == "UNKNOWN"

            run_path = f"/api/v1/executions/{proposal.execution}"
            run = owner.client.get(run_path).json()
            assert run["state"] == "NEEDS_RECONCILIATION"
            reconcile = run_path + f"/invocations/{proposal.id}/reconcile"
            evidence = {
                "outcome": "confirmed_failed"
                if fault != "after_call"
                else "confirmed_succeeded",
                "reason": "Confirmed against synthetic provider evidence",
            }
            revision = str(run["revision"])
            assert (
                reviewer.client.post(
                    reconcile,
                    headers={**reviewer.headers(), "If-Match": revision},
                    json=evidence,
                ).status_code
                == 403
            )
            headers = {**owner.headers(), "If-Match": revision}
            result = owner.client.post(reconcile, headers=headers, json=evidence)
            assert result.status_code == 201, result.json()
            assert (
                owner.client.post(reconcile, headers=headers, json=evidence).json()
                == result.json()
            )
            assert owner.client.get(run_path).json()["state"] == "FAILED"
            assert dispatcher.execute(proposal) == "UNKNOWN"
        assert adapter.calls == 1
