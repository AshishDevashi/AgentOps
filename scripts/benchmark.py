"""Run a bounded fake-only application workload on an isolated local stack."""

import json
import os
import platform
import re
from collections.abc import Sequence
from pathlib import Path
from secrets import token_bytes
from subprocess import Popen, run
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from typing import Any

from agentops_api.auth import SESSION_COOKIE
from agentops_api.main import create_app
from agentops_api.oidc import Settings, token_digest
from agentops_domain.policy import Rules
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from sqlalchemy import text

from scripts.local_compose import ROOT
from scripts.portal_e2e import workflow_runtime
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database, database_project
from tests.integration.test_dispatch import approve
from tests.integration.test_execution_api import ready_submission
from tests.integration.test_runner_identity import serve_local

LOCAL_CSRF = "https://127.0.0.1:8090"
SPAN_NAMES = frozenset(
    {
        "policy.evaluate",
        "model.request",
        "gateway.http",
        "worker.agent_turn",
        "temporal.outbox_delivery",
    }
)


class Timings(SpanExporter):
    def __init__(self, output: Path) -> None:
        self.path = output

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for span in spans:
            if span.start_time is None or span.end_time is None:
                continue
            name = "db.query" if span.name.startswith("db.") else span.name
            if name in SPAN_NAMES or name == "db.query":
                row = json.dumps(
                    {
                        "operation": name,
                        "ms": (span.end_time - span.start_time) / 1_000_000,
                    }
                )
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(row + "\n")
        return SpanExportResult.SUCCESS


def rules(decision: str, team: object) -> Rules:
    return Rules.model_validate(
        {
            "rules": [
                {
                    "tool": {"name": "aws.ec2.list_instances", "version": 1},
                    "decision": decision,
                    "environments": [f"registry-{team}"],
                }
            ]
        }
    )


def users(
    database: Database, settings: Settings, count: int
) -> list[dict[str, object]]:
    fixtures = []
    for _ in range(count):
        with sign_in_fixture(database, ("operator", "developer", "viewer")) as browser:
            body = ready_submission(database, browser, rules("allow", browser.team))
            body["task"] = "synthetic:propose performance investigation"
            session = browser.client.cookies.get(SESSION_COOKIE)
            assert session
            with database.engines["migration"].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE agentops.web_sessions SET expires_at=clock_timestamp()+interval '40 minutes' WHERE token_hash=:hash"
                    ),
                    {"hash": token_digest(session)},
                )
            fixtures.append(
                {
                    "session": session,
                    "csrf": settings.bind("csrf", session),
                    "body": body,
                }
            )
    return fixtures


def approval_resume(database: Database) -> float:
    with sign_in_fixture(database, ("operator", "developer", "viewer")) as owner:
        body = ready_submission(database, owner, rules("require_approval", owner.team))
        body["task"] = "synthetic:propose approval timing"
        result = owner.client.post(
            "/api/v1/executions", headers=owner.headers(), json=body
        )
        result.raise_for_status()
        execution = result.json()["id"]
        with sign_in_fixture(database, ("approver",), team=owner.team) as approver:
            limits = monotonic() + 30
            while monotonic() < limits:
                rows = approver.client.get(
                    "/api/v1/approvals", params={"team_id": str(owner.team)}
                ).json()["data"]
                if rows:
                    break
                sleep(1)
            else:
                raise ValueError("Approval benchmark did not reach the control point.")
            started = monotonic()
            approve(approver, rows[0]["id"])
            while monotonic() - started < 20:
                state = owner.client.get(f"/api/v1/executions/{execution}").json()[
                    "state"
                ]
                if state == "SUCCEEDED":
                    return (monotonic() - started) * 1000
                sleep(0.25)
    raise ValueError("Approval benchmark did not resume successfully.")


def resource_samples(database: Database, destination: Path, stop: Event) -> None:
    ids = database.compose.run(
        "ps", "--quiet", "postgres", "temporal", "opa", capture=True
    ).stdout.split()
    elapsed = monotonic()
    while not stop.is_set():
        result = run(
            [
                *database.compose.docker,
                "stats",
                "--no-stream",
                "--format",
                "{{json .}}",
                *ids,
            ],
            env=database.compose.env,
            capture_output=True,
            text=True,
            timeout=8,
        )
        if result.returncode == 0:
            with destination.open("a") as target:
                for row in result.stdout.splitlines():
                    sample = json.loads(row)
                    target.write(
                        json.dumps(
                            {
                                "seconds": monotonic() - elapsed,
                                "service": sample["Name"].rsplit("-", 2)[-2],
                                "cpu": sample["CPUPerc"],
                                "memory": sample["MemUsage"],
                            }
                        )
                        + "\n"
                    )
        stop.wait(30)


def benchmark(database: Database, out: Path, duration: str, count: int) -> int:
    settings = Settings(
        "http://127.0.0.1:1/test", "benchmark", LOCAL_CSRF, token_bytes(32)
    )
    fixture = users(database, settings, count)
    provider = TracerProvider()
    provider.add_span_processor(
        SimpleSpanProcessor(Timings(out / "component-timings.ndjson"))
    )
    trace.set_tracer_provider(provider)
    with (
        workflow_runtime(database) as opa,
        TemporaryDirectory(prefix="agentops-k6-") as private,
    ):
        sample = approval_resume(database)
        api = create_app(
            settings=settings, engine=database.engines["control"], opa_endpoint=opa
        )
        with serve_local(api) as origin:
            path = Path(private) / "synthetic-users.json"
            path.write_text(
                json.dumps(
                    {
                        "origin": origin,
                        "csrfOrigin": LOCAL_CSRF,
                        "sessionCookie": SESSION_COOKIE,
                        "users": fixture,
                    }
                )
            )
            path.chmod(0o600)
            environment: dict[str, str] = {
                "PATH": os.environ["PATH"],
                "TMPDIR": private,
                "AGENTOPS_BENCHMARK_FIXTURE": str(path),
                "AGENTOPS_BENCHMARK_DURATION": duration,
                "AGENTOPS_BENCHMARK_SUMMARY": str(out / "summary.json"),
            }
            with (
                (out / "k6.log").open("w") as log,
                Popen(
                    [
                        "k6",
                        "run",
                        "--quiet",
                        "--out",
                        f"json={out / 'k6.ndjson'}",
                        str(ROOT / "tests/performance/executions.js"),
                    ],
                    cwd=ROOT,
                    env=environment,
                    stdout=log,
                    stderr=log,
                ) as process,
            ):
                peak_active, peak_live = 0, 0
                ending = Event()
                resources = Thread(
                    target=resource_samples,
                    args=(database, out / "resources.ndjson", ending),
                    daemon=True,
                )
                resources.start()
                while process.poll() is None:
                    with database.engines["migration"].connect() as conn:
                        active, live = conn.execute(
                            text("""
                            SELECT count(*) FILTER (WHERE state='RUNNING'),
                            count(*) FILTER (WHERE state IN ('QUEUED','RUNNING','WAITING_APPROVAL'))
                            FROM agentops.executions
                        """)
                        ).one()
                    peak_active, peak_live = (
                        max(peak_active, active),
                        max(peak_live, live),
                    )
                    sleep(0.25)
                status = process.wait()
                ending.set()
                resources.join(timeout=9)
        with database.engines["migration"].connect() as conn:
            state_counts: dict[str, int] = dict(
                conn.execute(
                    text(
                        "SELECT state::text,count(*) FROM agentops.executions GROUP BY state"
                    )
                )
                .tuples()
                .all()
            )
            queue = (
                conn.execute(
                    text("""
                SELECT extract(epoch from (started_at-created_at))*1000
                FROM agentops.executions WHERE started_at IS NOT NULL
            """)
                )
                .scalars()
                .all()
            )
        info: dict[str, Any] = {
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "k6": run(
                ["k6", "version"], capture_output=True, check=True, text=True, timeout=5
            ).stdout.strip(),
            "duration": duration,
            "vus": count,
            "worker_activity_limit": 5,
            "dataset": "synthetic per-user team and version",
            "peak_running": peak_active,
            "peak_inflight_including_queued": peak_live,
            "approval_ms": sample,
            "workflow_scheduling_ms": [float(item) for item in queue],
            "states": state_counts,
            "k6_exit": status,
        }
        docker = run(
            [
                "docker",
                "info",
                "--format",
                "{{.OSType}}/{{.Architecture}} CPUs={{.NCPU}} Memory={{.MemTotal}}",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        info["docker"] = docker.stdout.strip()
        (out / "environment.json").write_text(json.dumps(info, indent=2) + "\n")
    provider.shutdown()
    return status


def main() -> None:
    duration = os.environ.get("AGENTOPS_BENCHMARK_DURATION", "10m")
    count = int(os.environ.get("AGENTOPS_BENCHMARK_VUS", "50"))
    if not re.fullmatch(r"[1-9][0-9]*(?:s|m)", duration) or not 1 <= count <= 50:
        raise ValueError(
            "Use a bounded synthetic benchmark duration and at most 50 virtual users."
        )
    output = (
        ROOT / os.environ.get("AGENTOPS_BENCHMARK_OUTPUT", ".local/benchmark")
    ).resolve()
    if not output.is_relative_to((ROOT / ".local").resolve()):
        raise ValueError("Keep benchmark artifacts in the ignored local directory.")
    output.mkdir(parents=True, exist_ok=False)
    with database_project() as database:
        raise SystemExit(benchmark(database, output, duration, count))


if __name__ == "__main__":
    main()
