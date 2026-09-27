from uuid import UUID, uuid4

import pytest
from agentops_domain.policy import Rules
from sqlalchemy import text

from database.connection import transaction
from tests.integration.browser import Browser, sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_registry import install_publication_fixture
from tests.security.test_manifest import EXAMPLE

pytestmark = pytest.mark.integration


def test_request_quota_is_per_actor_and_team(database: Database) -> None:
    with sign_in_fixture(database, ("viewer",)) as first:
        with transaction(
            database.engines["control"], team_id=first.team, actor_id=first.actor
        ) as conn:
            decisions = (
                conn.execute(
                    text(
                        "SELECT agentops.consume_request_quota(:team) FROM generate_series(1,61)"
                    ),
                    {"team": first.team},
                )
                .scalars()
                .all()
            )
        assert decisions == [True] * 60 + [False]
        with sign_in_fixture(database, ("viewer",), team=first.team) as second:
            assert (
                second.client.get(
                    "/api/v1/executions", params={"team_id": str(second.team)}
                ).status_code
                == 200
            )


def ready_submission(
    database: Database, browser: Browser, rules: Rules | None = None
) -> dict[str, str]:
    environment = install_publication_fixture(database, browser)
    route = "/api/v1/agents"
    agent = browser.client.post(
        route,
        headers=browser.headers(),
        json={
            "team_id": str(browser.team),
            "slug": "cloud-investigator",
            "name": "Synthetic investigator",
        },
    )
    assert agent.status_code == 201, agent.json()
    manifest = browser.client.post(
        f"{route}/{agent.json()['id']}/versions",
        headers={**browser.headers(), "Content-Type": "application/yaml"},
        content=EXAMPLE,
    )
    assert manifest.status_code == 201, manifest.json()
    with database.engines["migration"].begin() as conn:
        rules = rules or Rules(rules=[])
        version = conn.execute(
            text(
                "INSERT INTO agentops.policy_versions(team_id,policy_id,version,bundle_digest,rules,publisher_id) "
                "SELECT team_id,id,1,:digest,CAST(:rules AS jsonb),:actor FROM agentops.policies "
                "WHERE team_id=:team RETURNING id"
            ),
            {
                "digest": rules.digest(),
                "rules": rules.model_dump_json(),
                "actor": browser.actor,
                "team": browser.team,
            },
        ).scalar_one()
        conn.execute(
            text(
                "UPDATE agentops.policies SET active_version_id=:id,epoch=1 WHERE team_id=:team"
            ),
            {"id": version, "team": browser.team},
        )
    return {
        "team_id": str(browser.team),
        "agent_version_id": manifest.json()["id"],
        "environment_id": str(environment),
        "task": "Inspect synthetic health",
    }


def test_execution_replay_cancellation_and_sse_scope(database: Database) -> None:
    with sign_in_fixture(database, ("developer", "operator", "viewer")) as owner:
        body = ready_submission(database, owner)
        route = "/api/v1/executions"
        headers = owner.headers()
        assert (
            owner.client.post(
                route, headers=headers, json={**body, "limits": {"maxToolCalls": 21}}
            ).status_code
            == 422
        )
        assert (
            owner.client.post(
                route,
                headers={**headers, "Content-Type": "application/json"},
                content='{"task":"one","task":"two"}',
            ).status_code
            == 422
        )
        body["task"] += " password=synthetic-fixture"
        created = owner.client.post(route, headers=headers, json=body)
        assert created.status_code == 202, created.json()
        execution = created.json()
        assert "synthetic-fixture" not in execution["task_redacted"]
        assert owner.client.post(route, headers=headers, json=body).json() == execution
        assert (
            owner.client.post(
                route, headers=headers, json={**body, "task": "changed"}
            ).status_code
            == 409
        )
        item = f"{route}/{execution['id']}"
        with sign_in_fixture(database, ("operator", "viewer")) as stranger:
            assert stranger.client.get(item).status_code == 404
            assert stranger.client.get(item + "/events").status_code == 404
            assert (
                stranger.client.get(
                    route, params={"team_id": str(owner.team)}
                ).status_code
                == 403
            )
        with sign_in_fixture(database, ("operator", "viewer"), team=owner.team) as peer:
            assert (
                peer.client.post(
                    item + "/cancel",
                    headers={**peer.headers(), "If-Match": "1"},
                    json={"reason": "synthetic cancellation"},
                ).status_code
                == 403
            )
        cancel_headers = {**owner.headers(), "If-Match": "1"}
        cancelled = owner.client.post(
            item + "/cancel", headers=cancel_headers, json={"reason": "Stop test"}
        )
        assert (
            cancelled.status_code == 202 and cancelled.json()["state"] == "CANCELLED"
        ), cancelled.json()
        assert (
            owner.client.post(
                item + "/cancel", headers=cancel_headers, json={"reason": "Stop test"}
            ).json()
            == cancelled.json()
        )
        assert (
            owner.client.get(
                item + "/events", headers={"Last-Event-ID": "4"}
            ).status_code
            == 410
        )
        event = owner.client.get(item + "/events", headers={"Last-Event-ID": "1"})
        assert (
            event.status_code == 200
            and "id: 2" in event.text
            and "id: 1" not in event.text
        )
        assert "CANCELLED" in event.text and "synthetic-fixture" not in event.text
        with database.engines["migration"].begin() as conn:
            queued = conn.execute(
                text(
                    "SELECT kind,payload FROM agentops.outbox_events WHERE aggregate_id=:id"
                ),
                {"id": UUID(execution["id"])},
            ).all()
        assert {x.kind for x in queued} == {"execution.start", "execution.cancel"}
        assert all(x.payload == {"execution_id": execution["id"]} for x in queued)


def test_team_admission_limit_and_pagination(database: Database) -> None:
    with sign_in_fixture(database, ("developer", "operator", "viewer")) as owner:
        body = ready_submission(database, owner)
        route = "/api/v1/executions"
        for i in range(5):
            result = owner.client.post(
                route,
                headers=owner.headers(),
                json={**body, "task": f"Synthetic task {i}"},
            )
            assert result.status_code == 202, result.json()
        assert (
            owner.client.post(
                route, headers=owner.headers(uuid4()), json=body
            ).status_code
            == 429
        )
        page = owner.client.get(
            route, params={"team_id": str(owner.team), "limit": 2}
        ).json()
        assert len(page["data"]) == 2 and page["next_cursor"]
        more = owner.client.get(
            route, params={"team_id": str(owner.team), "cursor": page["next_cursor"]}
        ).json()
        assert len(more["data"]) == 3 and more["next_cursor"] is None
