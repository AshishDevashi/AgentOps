from uuid import UUID, uuid4

import pytest
from agentops_domain.manifest import ToolRef
from agentops_domain.opa import Evaluator
from agentops_domain.policy import PreviewInput, Resource, Rule, Rules, context_for

from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def opa_url(database: Database) -> str:
    database.compose.run("up", "-d", "--wait", "--wait-timeout", "90", "opa")
    port = database.compose.run("port", "opa", "8181", capture=True).stdout.strip()
    assert port.startswith("127.0.0.1:")
    return f"http://{port}"


def test_real_opa_policy_precedence(opa_url: str) -> None:
    tool = ToolRef(name="aws.ec2.reboot_instance", version=1)
    value = PreviewInput(
        tool=tool,
        environment="sandbox",
        resource=Resource(known=True),
        budget_remaining=1,
    )
    rules = Rules(rules=[Rule(tool=tool, environments=["sandbox"], decision="allow")])
    version, team = uuid4(), uuid4()
    evaluator = Evaluator(opa_url)
    context = context_for(value, team=str(team), risk="high")
    assert evaluator.decision(rules, version, 4, team, context).reason_codes == [
        "high_risk"
    ]
    assert (
        evaluator.decision(
            rules, version, 4, team, {**context, "risk": "critical"}
        ).decision
        == "deny"
    )
    assert evaluator.decision(
        rules, version, 4, team, {**context, "team_id": str(uuid4())}
    ).reason_codes == ["cross_team"]
    assert evaluator.decision(
        rules, version, 4, team, {**context, "budget_remaining": 0}
    ).reason_codes == ["budget_exhausted"]
    assert evaluator.decision(
        rules,
        version,
        4,
        team,
        {**context, "resource": {"known": False, "alias": None, "tags": {}}},
    ).reason_codes == ["unknown_resource"]
    assert evaluator.decision(
        Rules(rules=[]), version, 4, team, context
    ).reason_codes == ["no_approved_rule"]
    both = Rules(
        rules=[*rules.rules, Rule(tool=tool, environments=["sandbox"], decision="deny")]
    )
    assert evaluator.decision(both, version, 4, team, context).reason_codes == [
        "explicit_deny"
    ]


def test_activation_and_outage_fail_closed(database: Database, opa_url: str) -> None:
    with sign_in_fixture(database, ("admin", "auditor"), opa_endpoint=opa_url) as owner:
        tool = {"name": "aws.cost.get_usage", "version": 1}
        url = "/api/v1/policies"
        body = {
            "team_id": str(owner.team),
            "slug": "local-policy",
            "rules": [{"tool": tool, "decision": "allow", "environments": ["sandbox"]}],
        }
        assert (
            owner.client.post(
                url, json={**body, "rego": "allow := true"}, headers=owner.headers()
            ).status_code
            == 422
        )
        response = owner.client.post(url, json=body, headers=owner.headers())
        assert response.status_code == 201, response.json()
        version = response.json()
        activate = f"{url}/{version['policy_id']}/activate"
        active = owner.client.post(
            activate,
            json={"version_id": version["id"]},
            headers={**owner.headers(), "If-Match": "1"},
        )
        assert active.status_code == 200, active.json()
        assert active.json()["epoch"] == 1
        preview = {
            "team_id": str(owner.team),
            "policy_version_id": version["id"],
            "input": {
                "tool": tool,
                "environment": "sandbox",
                "resource": {"known": True},
                "budget_remaining": 1,
            },
        }
        assert (
            owner.client.post(url + "/evaluate", json=preview).json()["decision"]
            == "allow"
        )
        with sign_in_fixture(database, ("admin",)) as outsider:
            assert (
                outsider.client.post(url + "/evaluate", json=preview).status_code == 403
            )
        database.compose.run("stop", "opa")
        try:
            denied = owner.client.post(url + "/evaluate", json=preview)
            assert denied.json()["reason_codes"] == ["policy_unavailable"]
            assert (
                owner.client.post(
                    activate,
                    json={"version_id": version["id"]},
                    headers={**owner.headers(), "If-Match": "2"},
                ).status_code
                == 503
            )
            page = owner.client.get(url, params={"team_id": str(owner.team)}).json()
            assert page["data"][0]["id"] == str(UUID(version["policy_id"]))
            assert page["data"][0]["epoch"] == 1
        finally:
            database.compose.run("up", "-d", "--wait", "--wait-timeout", "90", "opa")
