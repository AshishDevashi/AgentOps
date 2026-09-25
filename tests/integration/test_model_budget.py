from uuid import UUID

import pytest
from agentops_gateway.api import create_app
from agentops_models.adapters import Completion, Prompt, ProviderUnavailable
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.connection import transaction
from database.runtime import issue
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission

pytestmark = pytest.mark.integration


class UnknownOutcome:
    def complete(
        self, model: str, prompt: Prompt, maximum: int, seconds: float
    ) -> Completion:
        raise ProviderUnavailable("Synthetic uncertain billing outcome.")


def test_budget_reservation_and_uncertain_charging(database: Database) -> None:
    with sign_in_fixture(database, ("operator", "developer", "viewer")) as browser:
        body = ready_submission(database, browser)
        gateway = database.engines["gateway"]
        worker = database.engines["worker"]
        normal = create_app(gateway, local_fake=True)
        unknown = create_app(
            gateway, local_fake=True, registry={("fake", "demo-v1"): UnknownOutcome()}
        )
        for maximum, expected, app in (
            (50, 429, normal),
            (16000, 200, normal),
            (16000, 503, unknown),
        ):
            created = browser.client.post(
                "/api/v1/executions",
                headers=browser.headers(),
                json={**body, "limits": {"maxTotalTokens": maximum}},
            )
            assert created.status_code == 202, created.json()
            execution = UUID(created.json()["id"])
            with transaction(worker, team_id=browser.team) as conn:
                conn.execute(
                    text("UPDATE agentops.executions SET state='RUNNING' WHERE id=:id"),
                    {"id": execution},
                )
            lease = issue(worker, browser.team, execution, 1)
            with TestClient(app) as runner:
                route = f"/internal/turns/{lease.id}/model"
                authorization = {"Authorization": f"Bearer {lease.token}"}
                assert (
                    runner.post(
                        route,
                        json={"endpoint": "https://unexpected.invalid"},
                        headers=authorization,
                    ).status_code
                    == 422
                )
                generated = runner.post(route, json={}, headers=authorization)
                assert generated.status_code == expected, generated.json()
                assert (
                    runner.post(route, json={}, headers=authorization).status_code
                    == 429
                )
            with transaction(worker, team_id=browser.team) as conn:
                usage = conn.execute(
                    text(
                        "SELECT status,input_tokens,output_tokens FROM agentops.model_usage WHERE execution_id=:id"
                    ),
                    {"id": execution},
                ).one_or_none()
            if expected == 429:
                assert usage is None
            else:
                assert usage is not None and usage.status == (
                    "succeeded" if expected == 200 else "unknown"
                )
                assert 0 < usage.input_tokens + usage.output_tokens <= maximum
                if expected == 503:
                    assert usage.output_tokens == 1024
