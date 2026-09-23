from collections.abc import Iterator
from contextlib import contextmanager
from socket import AF_INET, SOCK_STREAM, socket
from threading import Thread
from time import monotonic, sleep
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from agentops_gateway.api import create_app
from agentops_worker.launcher import launch_local
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.connection import transaction
from database.runtime import issue, revoke
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database
from tests.integration.test_execution_api import ready_submission

pytestmark = pytest.mark.integration


@contextmanager
def serve_local(app: FastAPI) -> Iterator[str]:
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            until = monotonic() + 10
            while not server.started and monotonic() < until and worker.is_alive():
                sleep(0.02)
            assert server.started
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            worker.join(timeout=10)
            assert not worker.is_alive()


def test_runner_expiry_scope_replay_and_fixed_launcher(database: Database) -> None:
    with sign_in_fixture(database, ("operator", "developer", "viewer")) as browser:
        body = ready_submission(database, browser)
        submitted = browser.client.post(
            "/api/v1/executions", json=body, headers=browser.headers()
        )
        assert submitted.status_code == 202, submitted.json()
        execution = UUID(submitted.json()["id"])
        worker = database.engines["worker"]
        with transaction(worker, team_id=browser.team) as conn:
            conn.execute(
                text("UPDATE agentops.executions SET state='RUNNING' WHERE id=:id"),
                {"id": execution},
            )
        app = create_app(database.engines["gateway"], local_fake=True)
        with TestClient(app) as client:
            expired = issue(worker, browser.team, execution, 1)
            with database.engines["migration"].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE agentops.runtime_sessions SET created_at=statement_timestamp()-interval '1 minute',"
                        "expires_at=statement_timestamp()-interval '1 second' WHERE id=:id"
                    ),
                    {"id": expired.id},
                )
            assert (
                client.get(
                    f"/internal/turns/{expired.id}/context",
                    headers={"Authorization": f"Bearer {expired.token}"},
                ).status_code
                == 401
            )
            active = issue(worker, browser.team, execution, 1)
            with pytest.raises(ValueError, match="already active"):
                issue(worker, browser.team, execution, 1)
            headers = {"Authorization": f"Bearer {active.token}"}
            path = f"/internal/turns/{active.id}"
            assert (
                client.get(
                    f"/internal/turns/{uuid4()}/context", headers=headers
                ).status_code
                == 401
            )
            assert client.get(path + "/context", headers=headers).status_code == 200
            assert (
                client.post(
                    "/internal/invocations", json={}, headers=headers
                ).status_code
                == 404
            )
            assert (
                client.post(
                    path + "/result",
                    headers=headers,
                    json={
                        "nonce": "x" * 43,
                        "decision": {"kind": "final", "text": "synthetic"},
                    },
                ).status_code
                == 401
            )
            with serve_local(app) as origin:
                launch_local(origin, active)
                assert httpx.get(origin + "/livez", timeout=5).status_code == 200
            assert client.get(path + "/context", headers=headers).status_code == 401
            assert (
                client.post(
                    path + "/result",
                    headers=headers,
                    json={
                        "nonce": active.nonce,
                        "decision": {"kind": "final", "text": "synthetic replay"},
                    },
                ).status_code
                == 401
            )
            with pytest.raises(ValueError, match="already active or completed"):
                issue(worker, browser.team, execution, 1)
            second = issue(worker, browser.team, execution, 2)
            revoke(worker, browser.team, second.id)
            assert (
                client.get(
                    f"/internal/turns/{second.id}/context",
                    headers={"Authorization": f"Bearer {second.token}"},
                ).status_code
                == 401
            )
        with transaction(worker, team_id=browser.team) as conn:
            record = conn.execute(
                text(
                    "SELECT safe_result FROM agentops.turn_results WHERE execution_id=:id"
                ),
                {"id": execution},
            ).scalar_one()
        assert record["kind"] == "final" and "Synthetic" in record["text"]
