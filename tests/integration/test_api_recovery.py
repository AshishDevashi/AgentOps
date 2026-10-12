import httpx
import pytest
from agentops_api.auth import SESSION_COOKIE
from agentops_api.main import create_app

from database.connection import postgres_engine
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import database_project
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_runner_identity import serve_local

pytestmark = pytest.mark.integration


def test_control_restart_and_database_loss_fail_closed() -> None:
    with (
        database_project() as database,
        sign_in_fixture(database, ("operator", "developer", "viewer")) as operator,
    ):
        body = ready_submission(database, operator)
        session = operator.client.cookies.get(SESSION_COOKIE)
        assert session

        with (
            serve_local(
                create_app(
                    settings=operator.settings, engine=database.engines["control"]
                )
            ) as origin,
            httpx.Client(
                base_url=origin, cookies={SESSION_COOKIE: session}, trust_env=False
            ) as client,
        ):
            created = client.post(
                "/api/v1/executions", headers=operator.headers(), json=body
            )
            assert created.status_code == 202
            identifier = created.json()["id"]
            database.compose.run("stop", "postgres", timeout=30)
            assert client.get("/readyz").status_code == 503
            denied = client.post(
                "/api/v1/executions", headers=operator.headers(), json=body
            )
            assert denied.status_code == 503
            assert denied.json()["code"] == "database_unavailable"

        database.compose.run("up", "-d", "--wait", "postgres", timeout=60)
        # Docker may assign a different ephemeral host port after a stop.
        address = database.compose.run(
            "port", "postgres", "5432", capture=True
        ).stdout.strip()
        host, _, port = address.partition(":")
        assert host == "127.0.0.1" and port.isdecimal()
        dsn = database.engines["control"].url.set(host=host, port=int(port))
        recovered = postgres_engine(dsn.render_as_string(hide_password=False))
        try:
            with (
                serve_local(
                    create_app(settings=operator.settings, engine=recovered)
                ) as origin,
                httpx.Client(
                    base_url=origin, cookies={SESSION_COOKIE: session}, trust_env=False
                ) as client,
            ):
                assert client.get("/readyz").status_code == 200
                status = client.get(f"/api/v1/executions/{identifier}")
                assert status.status_code == 200 and status.json()["state"] == "QUEUED"
                listed = client.get(
                    "/api/v1/executions", params={"team_id": str(operator.team)}
                )
                assert [(row["id"], row["state"]) for row in listed.json()["data"]] == [
                    (identifier, "QUEUED")
                ]
        finally:
            recovered.dispose()
