"""Cross-boundary regressions for gateway authorization and audit."""

from concurrent.futures import ThreadPoolExecutor
from secrets import token_bytes
from unittest.mock import patch
from uuid import UUID

import pytest
from agentops_domain.opa import Evaluator
from agentops_domain.tools import ValidatedCall
from agentops_gateway.api import create_app
from agentops_gateway.dispatch import Dispatcher
from agentops_gateway.invocations import InvocationSettings
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.connection import transaction
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_dispatch import CountingAdapter, approve
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_human_approval import (
    approval_rules,
    post_gateway,
    request_approval,
)
from tests.integration.test_policy_opa import opa_url as opa_url
from tools.aws.fake import DEMO_INSTANCE, FakeResult

pytestmark = pytest.mark.integration
OWNER = ("operator", "developer", "viewer", "admin", "auditor")


def test_stale_policy_and_disabled_agent_cannot_dispatch(
    database: Database,
    opa_url: str,
) -> None:
    gateway = database.engines["gateway"]
    settings = InvocationSettings(token_bytes(32), token_bytes(32), Evaluator(opa_url))
    adapter = CountingAdapter()
    dispatch = Dispatcher(gateway, settings, adapter)
    app = create_app(gateway, local_fake=True, invocations=settings)
    with (
        TestClient(app) as service,
        sign_in_fixture(database, OWNER, opa_endpoint=opa_url) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as reviewer,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))
        stale, stale_path = request_approval(database, owner, service, settings, body)
        identifier = post_gateway(service, settings, stale_path)["id"]
        approve(reviewer, identifier)
        assert post_gateway(service, settings, stale_path)["state"] == "APPROVED"
        drafted = owner.client.post(
            "/api/v1/policies",
            headers=owner.headers(),
            json={
                "team_id": str(owner.team),
                "slug": "infrastructure-readonly",
                "rules": approval_rules(owner.team).model_dump(mode="json")["rules"],
            },
        )
        assert drafted.status_code == 201, drafted.json()
        item = drafted.json()
        activated = owner.client.post(
            f"/api/v1/policies/{item['policy_id']}/activate",
            headers={**owner.headers(), "If-Match": "1"},
            json={"version_id": item["id"]},
        )
        assert activated.status_code == 200, activated.json()
        assert dispatch.execute(stale) == "DENIED"
        assert (
            reviewer.client.get(f"/api/v1/approvals/{identifier}").json()["state"]
            == "INVALIDATED"
        )
        audit = owner.client.get(
            "/api/v1/audit/events",
            params={
                "team_id": str(owner.team),
                "execution_id": str(stale.execution),
            },
        ).json()
        assert [item["action"] for item in audit["data"]].count(
            "approval.invalidated"
        ) == 1

        disabled, disabled_path = request_approval(
            database, owner, service, settings, body
        )
        approve(reviewer, post_gateway(service, settings, disabled_path)["id"])
        assert post_gateway(service, settings, disabled_path)["state"] == "APPROVED"
        listed = owner.client.get(
            "/api/v1/agents", params={"team_id": str(owner.team)}
        ).json()["data"][0]
        changed = owner.client.post(
            f"/api/v1/agents/{listed['id']}/disable",
            headers={**owner.headers(), "If-Match": str(listed["revision"])},
            json={"reason": "Synthetic disable review"},
        )
        assert changed.status_code == 200, changed.json()
        assert dispatch.execute(disabled) == "DENIED"
        assert adapter.calls == 0


def test_cancellation_racing_a_decision_prevents_provider_call(
    database: Database,
    opa_url: str,
) -> None:
    gateway = database.engines["gateway"]
    settings = InvocationSettings(token_bytes(32), token_bytes(32), Evaluator(opa_url))
    adapter = CountingAdapter()
    app = create_app(gateway, local_fake=True, invocations=settings)
    with (
        TestClient(app) as service,
        sign_in_fixture(database, OWNER) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as reviewer,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))
        proposal, path = request_approval(database, owner, service, settings, body)
        item = post_gateway(service, settings, path)["id"]
        public = f"/api/v1/approvals/{item}"
        review = reviewer.client.get(public).json()
        run_path = f"/api/v1/executions/{proposal.execution}"
        execution = owner.client.get(run_path).json()
        with ThreadPoolExecutor(2) as pool:
            decision = pool.submit(
                reviewer.client.post,
                public + "/approve",
                headers={**reviewer.headers(), "If-Match": str(review["revision"])},
                json={
                    "digest": review["digest"],
                    "reason": "Racing synthetic decision",
                },
            )
            cancellation = pool.submit(
                owner.client.post,
                run_path + "/cancel",
                headers={**owner.headers(), "If-Match": str(execution["revision"])},
                json={"reason": "Racing synthetic cancellation"},
            )
            assert cancellation.result().status_code == 202
            assert decision.result().status_code in {200, 409}
        assert post_gateway(service, settings, path)["state"] == "INVALIDATED"
        assert Dispatcher(gateway, settings, adapter).execute(proposal) == "DENIED"
        assert adapter.calls == 0


class UntrustedOutput(CountingAdapter):
    def execute(self, invocation: UUID, call: ValidatedCall) -> FakeResult:
        result = super().execute(invocation, call)
        return FakeResult(
            {
                "instances": [
                    {
                        "id": DEMO_INSTANCE,
                        "state": "running",
                        "tags": {
                            "Name": "password=synthetic-marker",
                            "AgentOpsManaged": "true",
                        },
                    }
                ]
            },
            result.provider_request_id,
        )


def test_audit_failure_rolls_back_claim_and_provider_content_is_redacted(
    database: Database,
    opa_url: str,
) -> None:
    gateway = database.engines["gateway"]
    settings = InvocationSettings(token_bytes(32), token_bytes(32), Evaluator(opa_url))
    adapter = UntrustedOutput()
    dispatch = Dispatcher(gateway, settings, adapter)
    app = create_app(gateway, local_fake=True, invocations=settings)
    with (
        TestClient(app) as service,
        sign_in_fixture(database, OWNER) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as reviewer,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))
        proposal, path = request_approval(database, owner, service, settings, body)
        approve(reviewer, post_gateway(service, settings, path)["id"])
        assert post_gateway(service, settings, path)["state"] == "APPROVED"
        with patch(
            "agentops_gateway.dispatch.append_audit",
            side_effect=RuntimeError("Synthetic audit outage"),
        ):
            with pytest.raises(RuntimeError, match="Synthetic audit outage"):
                dispatch.execute(proposal)
        assert adapter.calls == 0
        assert post_gateway(service, settings, path)["state"] == "APPROVED"
        assert dispatch.execute(proposal) == "SUCCEEDED"
        assert adapter.calls == 1
        with transaction(gateway, team_id=owner.team) as conn:
            data = conn.execute(
                text(
                    "SELECT outcome_redacted FROM agentops.tool_invocations WHERE id=:id"
                ),
                {"id": proposal.id},
            ).scalar_one()
            assert data["data"]["instances"][0]["tags"]["Name"] == "[REDACTED]"
        audit = owner.client.get(
            "/api/v1/audit/events",
            params={
                "team_id": str(owner.team),
                "execution_id": str(proposal.execution),
            },
        ).text
        assert "synthetic-marker" not in audit
        malformed, malformed_path = request_approval(
            database, owner, service, settings, body
        )
        approve(reviewer, post_gateway(service, settings, malformed_path)["id"])
        post_gateway(service, settings, malformed_path)
        with patch.object(
            adapter,
            "execute",
            return_value=FakeResult(
                {"unexpected": "untrusted response"},
                "f" * 32,
            ),
        ) as invalid_response:
            assert dispatch.execute(malformed) == "UNKNOWN"
            assert dispatch.execute(malformed) == "UNKNOWN"
            invalid_response.assert_called_once()
        with transaction(gateway, team_id=owner.team) as conn:
            stored = conn.execute(
                text(
                    "SELECT outcome_redacted FROM agentops.tool_invocations WHERE id=:id"
                ),
                {"id": malformed.id},
            ).scalar_one()
            assert stored is None


def test_team_boundaries_on_workspace_and_version_surfaces(database: Database) -> None:
    with (
        sign_in_fixture(database, OWNER) as owner,
        sign_in_fixture(database, OWNER) as stranger,
    ):
        body = ready_submission(database, owner)
        agent = owner.client.get(
            "/api/v1/agents", params={"team_id": str(owner.team)}
        ).json()["data"][0]
        for path in (
            "/api/v1/settings",
            "/api/v1/usage",
            "/api/v1/overview",
            "/api/v1/approvals",
            "/api/v1/audit/events",
        ):
            assert (
                stranger.client.get(
                    path, params={"team_id": str(owner.team)}
                ).status_code
                == 403
            )
        assert (
            stranger.client.get(f"/api/v1/agents/{agent['id']}/versions").status_code
            == 404
        )
        assert (
            stranger.client.post(
                "/api/v1/executions", headers=stranger.headers(), json=body
            ).status_code
            == 403
        )
