import json

import pytest
from agentops_domain.tools import CATALOG
from sqlalchemy import text

from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database

pytestmark = pytest.mark.integration


def test_catalog_db_parity_and_scoped_api(database: Database) -> None:
    with sign_in_fixture(database, ("viewer",)) as granted:
        with database.engines["migration"].begin() as conn:
            versions = conn.exec_driver_sql(
                "SELECT t.slug,v.version,v.input_schema,v.output_schema,v.digest "
                "FROM agentops.tool_versions v JOIN agentops.tools t ON t.id=v.tool_id"
            ).all()
            assert {version.slug for version in versions} >= set(CATALOG)
            for row in versions:
                tool = CATALOG[row.slug]
                assert row.version == tool.version and bytes(row.digest) == tool.digest
                assert (
                    row.input_schema == tool.input_schema
                    and row.output_schema == tool.output_schema
                )
            env = conn.exec_driver_sql(
                "INSERT INTO agentops.environments(slug,account_id,region,sandbox) "
                "VALUES ('tool-fixture','000000000000','eu-west-2',true) RETURNING id"
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO agentops.identity_profiles(team_id,environment_id,role_alias,tool_allowlist) "
                    "VALUES (:team,:env,'fixture',CAST(:allowlist AS jsonb))"
                ),
                {
                    "team": granted.team,
                    "env": env,
                    "allowlist": json.dumps(
                        [{"name": "aws.ec2.list_instances", "version": 1}]
                    ),
                },
            )
        url = "/api/v1/tools"
        payload = granted.client.get(url, params={"team_id": str(granted.team)})
        assert payload.status_code == 200, payload.json()
        assert [item["name"] for item in payload.json()["data"]] == [
            "aws.ec2.list_instances"
        ]
        with sign_in_fixture(database, ("viewer",)) as outsider:
            assert (
                outsider.client.get(
                    url, params={"team_id": str(granted.team)}
                ).status_code
                == 403
            )
            assert (
                outsider.client.get(url, params={"team_id": str(outsider.team)}).json()[
                    "data"
                ]
                == []
            )
