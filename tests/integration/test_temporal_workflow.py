"""Actual Temporal replay across an OS worker process kill."""

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from multiprocessing import get_context
from multiprocessing.synchronize import Event
from secrets import token_bytes
from uuid import UUID, uuid4

import pytest
from agentops_domain.opa import Evaluator
from agentops_gateway.api import create_app
from agentops_gateway.invocations import InvocationSettings
from agentops_telemetry import runtime
from agentops_worker.activities import Activities, default_launcher
from agentops_worker.service import Dispatch, build_worker, connect_local
from agentops_worker.workflow import workflow_id
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import text
from temporalio.client import Client

from database.connection import postgres_engine, transaction
from database.runtime import Capability
from scripts.local_compose import ROOT
from tests.integration.browser import Browser, sign_in_fixture
from tests.integration.conftest import Database, database_project
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_human_approval import approval_rules
from tests.integration.test_runner_identity import serve_local

pytestmark = pytest.mark.integration


def test_temporal_approval_wait_survives_worker_restart(
    workflow_database: tuple[Database, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trace_exporter = InMemorySpanExporter()
    trace_provider = TracerProvider(shutdown_on_exit=False)
    trace_provider.add_span_processor(SimpleSpanProcessor(trace_exporter))
    monkeypatch.setattr(runtime, "TRACER", trace_provider.get_tracer("workflow-test"))
    database, address, namespace = workflow_database
    database.compose.run("up", "-d", "--wait", "--wait-timeout", "90", "opa")
    opa = database.compose.run("port", "opa", "8181", capture=True).stdout.strip()
    settings = InvocationSettings(
        token_bytes(32), token_bytes(32), Evaluator(f"http://{opa}")
    )
    app = create_app(database.engines["gateway"], local_fake=True, invocations=settings)
    with (
        serve_local(app) as origin,
        sign_in_fixture(database, ("developer", "operator", "viewer")) as owner,
        sign_in_fixture(database, ("approver",), team=owner.team) as approver,
    ):
        body = ready_submission(database, owner, approval_rules(owner.team))

        async def scenario() -> None:
            client = await connect_local(address, namespace)
            dispatcher = Dispatch(
                database.engines["worker"], client, f"approval-{uuid4().hex}"
            )
            activities = Activities(
                database.engines["worker"], origin, worker_key=settings.worker_key
            )
            with ThreadPoolExecutor(5) as executor:
                async with build_worker(
                    client, dispatcher.task_queue, activities, executor
                ):
                    execution = submit(
                        owner, {**body, "task": "synthetic:propose approval"}
                    )
                    await dispatcher.tick()
                    async with asyncio.timeout(20):
                        while (
                            owner.client.get(f"/api/v1/executions/{execution}").json()[
                                "state"
                            ]
                            != "WAITING_APPROVAL"
                        ):
                            await asyncio.sleep(0.1)
                page = approver.client.get(
                    "/api/v1/approvals", params={"team_id": str(owner.team)}
                )
                assert page.status_code == 200, page.json()
                approval = page.json()["data"][0]
                decision = approver.client.post(
                    f"/api/v1/approvals/{approval['id']}/approve",
                    headers={**approver.headers(), "If-Match": "1"},
                    json={
                        "reason": "Synthetic independent review",
                        "digest": approval["digest"],
                    },
                )
                assert decision.status_code == 200, decision.json()
                async with build_worker(
                    client, dispatcher.task_queue, activities, executor
                ):
                    await dispatcher.tick()
                    assert await result(client, execution) == "SUCCEEDED"
                    view = owner.client.get(
                        f"/api/v1/executions/{execution}/events"
                    ).text
                    assert "event: tool.dispatch" in view
                    assert "APPROVED" in view
                    assert "CONSUMED" in view
                history = await client.get_workflow_handle(
                    workflow_id(execution)
                ).fetch_history()
                assert "Synthetic independent review" not in history.to_json()
                record = owner.client.get(f"/api/v1/executions/{execution}").json()
                expected = int(record["trace_id"], 16)
                spans = trace_exporter.get_finished_spans()
                assert any(
                    span.context and span.context.trace_id == expected
                    for span in spans
                    if span.name == "control.http"
                )
                for name in (
                    "temporal.outbox_delivery",
                    "worker.agent_turn",
                    "worker.gateway",
                ):
                    assert any(
                        any(link.context.trace_id == expected for link in span.links)
                        for span in spans
                        if span.name == name
                    ), name
                assert any(span.name == "gateway.tool" for span in spans)
                assert any(span.name == "model.request" for span in spans)
                assert all(
                    "Synthetic independent review" not in str(span.attributes)
                    for span in spans
                )
                assert all("SELECT " not in str(span.attributes) for span in spans)

        asyncio.run(scenario())
    trace_provider.shutdown()


@pytest.fixture(scope="module")
def workflow_database() -> Iterator[tuple[Database, str, str]]:
    with database_project() as database:
        database.compose.argv.extend(
            ["--file", str(ROOT / "infrastructure/local/temporal-access.yaml")]
        )
        database.compose.env["AGENTOPS_TEMPORAL_PORT"] = "0"
        database.compose.run(
            "up", "-d", "--wait", "--wait-timeout", "120", "temporal", timeout=180
        )
        address = database.compose.run(
            "port", "temporal", "7233", capture=True
        ).stdout.strip()
        assert address.startswith("127.0.0.1:")
        namespace = f"batch-{uuid4().hex[:12]}"
        database.compose.temporal(
            "operator", "namespace", "create", "--namespace", namespace
        )
        yield database, address, namespace


def worker_process(
    dsn: str,
    origin: str,
    address: str,
    namespace: str,
    queue: str,
    reached: Event | None,
    release: Event | None,
) -> None:
    async def run() -> None:
        engine = postgres_engine(dsn)
        client = await connect_local(address, namespace)

        def pause_after_commit(
            endpoint: str, token: Capability, seconds: float
        ) -> None:
            default_launcher(endpoint, token, seconds)
            if reached is not None:
                reached.set()
                if release is not None:
                    release.wait(35)
                else:
                    from threading import Event as ThreadEvent

                    ThreadEvent().wait(35)

        try:
            with ThreadPoolExecutor(5) as executor:
                await build_worker(
                    client,
                    queue,
                    Activities(engine, origin, pause_after_commit),
                    executor,
                ).run()
        finally:
            engine.dispose()

    asyncio.run(run())


@contextmanager
def start_process(
    database: Database,
    origin: str,
    address: str,
    namespace: str,
    queue: str,
    reached: Event | None = None,
    release: Event | None = None,
) -> Iterator[None]:
    engine = database.engines["worker"]
    process = get_context("spawn").Process(
        target=worker_process,
        args=(
            engine.url.render_as_string(hide_password=False),
            origin,
            address,
            namespace,
            queue,
            reached,
            release,
        ),
    )
    process.start()
    try:
        yield
    finally:
        if process.is_alive():
            process.kill()
        process.join(timeout=10)
        assert not process.is_alive()


def submit(browser: Browser, body: dict[str, object]) -> str:
    response = browser.client.post(
        "/api/v1/executions", headers=browser.headers(), json=body
    )
    assert response.status_code == 202, response.json()
    identifier = response.json()["id"]
    assert isinstance(identifier, str)
    return identifier


async def result(client: Client, execution: str) -> str:
    outcome = await asyncio.wait_for(
        client.get_workflow_handle(workflow_id(execution)).result(), timeout=40
    )
    assert isinstance(outcome, str)
    return outcome


def test_temporal_worker_kill_replay_budgets_and_cancel(
    workflow_database: tuple[Database, str, str],
) -> None:
    database, address, namespace = workflow_database
    queue = f"test-{uuid4().hex}"
    app = create_app(database.engines["gateway"], local_fake=True)
    with (
        serve_local(app) as origin,
        sign_in_fixture(database, ("developer", "operator", "viewer")) as browser,
    ):
        body = ready_submission(database, browser)

        async def scenario() -> None:
            client = await connect_local(address, namespace)
            dispatcher = Dispatch(database.engines["worker"], client, queue)
            marker = "synthetic-workflow-private-marker"
            execution = submit(browser, {**body, "task": marker})
            reached = get_context("spawn").Event()
            with start_process(database, origin, address, namespace, queue, reached):
                await dispatcher.tick()
                assert await asyncio.to_thread(reached.wait, 30)
                running = browser.client.get(f"/api/v1/executions/{execution}").json()
                assert running["state"] == "RUNNING"
            with start_process(database, origin, address, namespace, queue):
                assert await result(client, execution) == "SUCCEEDED"
                history = await client.get_workflow_handle(
                    workflow_id(execution)
                ).fetch_history()
                assert marker not in history.to_json()
                assert any(
                    event.activity_task_started_event_attributes.attempt >= 2
                    for event in history.events
                )
                with transaction(
                    database.engines["worker"], team_id=browser.team
                ) as conn:
                    assert (
                        conn.execute(
                            text(
                                "SELECT count(*) FROM agentops.model_usage WHERE execution_id=:id"
                            ),
                            {"id": UUID(execution)},
                        ).scalar_one()
                        == 1
                    )

                denied = submit(
                    browser,
                    {
                        **body,
                        "task": "synthetic:propose a tool",
                        "limits": {"maxToolCalls": 1, "maxModelTurns": 2},
                    },
                )
                await dispatcher.tick()
                assert await result(client, denied) == "FAILED"
                frames = browser.client.get(f"/api/v1/executions/{denied}/events").text
                assert (
                    frames.count("event: tool.decision") == 1
                    and "dispatch_unavailable" in frames
                )
                with transaction(
                    database.engines["worker"], team_id=browser.team
                ) as conn:
                    assert (
                        conn.execute(
                            text(
                                "SELECT count(*) FROM agentops.tool_invocations WHERE execution_id=:id"
                            ),
                            {"id": UUID(denied)},
                        ).scalar_one()
                        == 0
                    )

            cancelling = submit(browser, {**body, "task": "Synthetic cancellation"})
            blocked, release = (
                get_context("spawn").Event(),
                get_context("spawn").Event(),
            )
            with start_process(
                database, origin, address, namespace, queue, blocked, release
            ):
                await dispatcher.tick()
                assert await asyncio.to_thread(blocked.wait, 30)
                route = f"/api/v1/executions/{cancelling}"
                revision = browser.client.get(route).json()["revision"]
                cancelled = browser.client.post(
                    route + "/cancel",
                    json={"reason": "Stop test"},
                    headers={**browser.headers(), "If-Match": str(revision)},
                )
                assert (
                    cancelled.status_code == 202
                    and cancelled.json()["state"] == "CANCELLING"
                )
                await dispatcher.tick()
                release.set()
                assert await result(client, cancelling) == "CANCELLED"
                assert browser.client.get(route).json()["result_redacted"] is None

        asyncio.run(scenario())
