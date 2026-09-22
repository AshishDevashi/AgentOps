import json
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.browser import Browser, sign_in_fixture
from tests.integration.conftest import Database
from tests.security.test_manifest import EXAMPLE

pytestmark = pytest.mark.integration


def install_publication_fixture(database: Database, browser: Browser) -> UUID:
    with database.engines["migration"].begin() as conn:
        env = conn.execute(
            text(
                "INSERT INTO agentops.environments(slug,account_id,region,sandbox) "
                "VALUES (:slug,'000000000000','eu-west-2',true) RETURNING id"
            ),
            {"slug": f"registry-{browser.team}"},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO agentops.identity_profiles(team_id,environment_id,role_alias,tool_allowlist) "
                "VALUES (:team,:env,'sandbox-readonly',CAST(:tools AS jsonb))"
            ),
            {
                "team": browser.team,
                "env": env,
                "tools": json.dumps(
                    [
                        {"name": name, "version": 1}
                        for name in (
                            "aws.ec2.list_instances",
                            "aws.cloudwatch.get_metrics",
                        )
                    ]
                ),
            },
        )
        conn.execute(
            text(
                "INSERT INTO agentops.policies(team_id,slug) VALUES (:team,'infrastructure-readonly')"
            ),
            {"team": browser.team},
        )
        for slug in ("aws.ec2.list_instances", "aws.cloudwatch.get_metrics"):
            tool = conn.execute(
                text(
                    "INSERT INTO agentops.tools(slug) VALUES (:slug) ON CONFLICT(slug) "
                    "DO UPDATE SET enabled=true RETURNING id"
                ),
                {"slug": slug},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO agentops.tool_versions"
                    "(tool_id,version,input_schema,output_schema,adapter_key,risk,digest) "
                    "VALUES (:tool,1,'{}','{}','fixture','low',:digest) ON CONFLICT (tool_id,version) DO NOTHING"
                ),
                {"tool": tool, "digest": bytes(32)},
            )

    assert isinstance(env, UUID)
    return env


def test_agent_publication_is_scoped_and_immutable(database: Database) -> None:
    with sign_in_fixture(database, ("developer", "viewer", "admin")) as owner:
        install_publication_fixture(database, owner)
        route = "/api/v1/agents"
        body = {
            "team_id": str(owner.team),
            "slug": "cloud-investigator",
            "name": "Investigator",
        }
        create_headers = owner.headers()
        created = owner.client.post(route, json=body, headers=create_headers)
        assert created.status_code == 201, created.json()
        agent_id = created.json()["id"]
        assert (
            owner.client.post(route, json=body, headers=create_headers).json()
            == created.json()
        )
        assert (
            owner.client.post(
                route, json={**body, "name": "Changed"}, headers=create_headers
            ).status_code
            == 409
        )

        version_route = f"{route}/{agent_id}/versions"
        headers = {**owner.headers(), "Content-Type": "application/yaml"}
        rejected = owner.client.post(
            version_route,
            content=EXAMPLE.replace("sandbox-readonly", "unapproved"),
            headers=headers,
        )
        assert rejected.status_code == 422
        version_response = owner.client.post(
            version_route, content=EXAMPLE, headers=headers
        )
        assert version_response.status_code == 201, version_response.json()
        version = version_response.json()
        assert version["version"] == 1
        assert (
            owner.client.post(version_route, content=EXAMPLE, headers=headers).json()
            == version
        )
        assert (
            owner.client.get(f"{route}/{agent_id}").json()["current_version"] == version
        )

        with sign_in_fixture(database, ("developer", "viewer")) as outsider:
            assert outsider.client.get(f"{route}/{agent_id}").status_code == 404
            assert (
                outsider.client.get(
                    route, params={"team_id": str(owner.team)}
                ).status_code
                == 403
            )
            assert (
                outsider.client.post(
                    version_route,
                    content=EXAMPLE,
                    headers={**outsider.headers(), "Content-Type": "application/yaml"},
                ).status_code
                == 404
            )

        with pytest.raises(DBAPIError, match="immutable"):
            with database.engines["migration"].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE agentops.agent_versions SET manifest='{}' WHERE id=:id"
                    ),
                    {"id": UUID(version["id"])},
                )

        assert (
            owner.client.post(
                f"{route}/{agent_id}/disable",
                json={"reason": "Stop local reuse"},
                headers={**owner.headers(), "If-Match": "1"},
            ).status_code
            == 409
        )
        disabled = owner.client.post(
            f"{route}/{agent_id}/disable",
            json={"reason": "Stop local reuse"},
            headers={**owner.headers(), "If-Match": "2"},
        )
        assert disabled.status_code == 200 and not disabled.json()["enabled"]
