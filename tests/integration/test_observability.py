"""Push test signals through the pinned local collector and query Grafana."""

import json
import os
import subprocess
import sys
from secrets import token_urlsafe
from time import monotonic, sleep, time_ns
from uuid import uuid4

import httpx
import pytest

from scripts.local_compose import ROOT
from scripts.local_observability import Observability

pytestmark = pytest.mark.integration

PROBE = """
import json
from opentelemetry import metrics, trace
from agentops_telemetry.runtime import configure, count, event, operation, trace_headers
configure('agentops-observability-test')
with operation('control.http') as root:
    primary = root.get_span_context().trace_id
    header = trace_headers()['traceparent']
with operation('temporal.outbox_delivery', link_to=header) as child:
    count('model_tokens', 12, provider='fake', direction='input')
    event('probe.completed')
    linked = child.get_span_context().trace_id
trace.get_tracer_provider().force_flush(5000)
metrics.get_meter_provider().force_flush(5000)
print(json.dumps({'primary': f'{primary:032x}', 'linked': f'{linked:032x}'}))
"""


def test_observability_pipeline() -> None:
    password = token_urlsafe(24)
    stack = Observability(f"agentops-obs-{uuid4().hex}", "0", "0", password)
    try:
        stack.compose("up", "--detach", "--wait", "--wait-timeout", "90")
        collector = stack.address("collector", "4318")
        grafana = stack.address("grafana", "3000")
        with httpx.Client(
            base_url=grafana,
            auth=("local-observer", password),
            trust_env=False,
            timeout=4,
        ) as client:
            ready = monotonic() + 40
            while monotonic() < ready:
                try:
                    if (
                        client.get("/api/health").status_code == 200
                        and client.get(
                            "/api/datasources/proxy/uid/agentops-loki/ready"
                        ).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                sleep(0.5)
            else:
                pytest.fail("Grafana did not become available.")
            child = subprocess.run(
                [sys.executable, "-c", PROBE],
                cwd=ROOT,
                env={
                    **os.environ,
                    "PYTHONPATH": "packages/domain-models:packages/telemetry",
                    "AGENTOPS_OTLP_ORIGIN": collector,
                },
                stdin=subprocess.DEVNULL,
                text=True,
                capture_output=True,
                timeout=25,
                check=True,
            )
            ids = json.loads(child.stdout.strip().splitlines()[-1])
            assert ids["primary"] != ids["linked"]
            stop = monotonic() + 40
            statuses: list[int] = []
            while monotonic() < stop:
                try:
                    trace = client.get(
                        "/api/datasources/proxy/uid/agentops-tempo/api/traces/"
                        + ids["linked"]
                    )
                    metrics = client.get(
                        "/api/datasources/proxy/uid/agentops-prometheus/api/v1/query",
                        params={
                            "query": 'agentops_model_tokens_total{provider="fake",direction="input"}'
                        },
                    )
                    logs = client.get(
                        "/api/datasources/proxy/uid/agentops-loki/loki/api/v1/query_range",
                        params={
                            "query": '{service_name="agentops-observability-test"} |= "probe.completed"',
                            "start": str(time_ns() - 60_000_000_000),
                            "limit": "10",
                        },
                    )
                except httpx.HTTPError:
                    sleep(1)
                    continue
                statuses = [trace.status_code, metrics.status_code, logs.status_code]
                if (
                    trace.is_success
                    and "temporal.outbox_delivery" in trace.text
                    and metrics.is_success
                    and metrics.json()["data"]["result"]
                    and logs.is_success
                    and logs.json()["data"]["result"]
                ):
                    break
                sleep(1)
            else:
                pytest.fail(
                    f"Signal delivery missing with HTTP codes {statuses}. Probe stderr: {child.stderr}"
                )
            boards = client.get("/api/search", params={"type": "dash-db"})
            assert boards.is_success and len(boards.json()) >= 7
    finally:
        stack.compose("down", "--volumes")
