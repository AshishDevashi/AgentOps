"""Provision and verify the isolated synthetic reference scenarios."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_urlsafe
from time import monotonic, sleep
from uuid import uuid4

import httpx
from agentops_domain.manifest import parse_manifest
from agentops_domain.policy import Rule, Rules
from agentops_models.reference import SCENARIOS
from agentops_telemetry.runtime import configure, shutdown
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy import Engine, text

from scripts.local_compose import ROOT
from scripts.local_observability import Observability
from scripts.seed_local_identity import OPERATOR, TEAMS


def provision(engine: Engine) -> None:
    with engine.begin() as conn:
        if (
            conn.exec_driver_sql("SELECT current_user").scalar_one()
            != "agentops_migration"
        ):
            raise ValueError(
                "Synthetic reference provisioning requires the migration login."
            )
        environment = conn.execute(
            text(
                "SELECT id FROM agentops.environments WHERE slug='sandbox' AND account_id='000000000000' AND sandbox"
            )
        ).scalar_one()
        team = TEAMS["platform"]
        author = conn.execute(
            text("SELECT id FROM agentops.users WHERE subject=:subject"),
            {"subject": str(OPERATOR)},
        ).scalar_one()
        for name in SCENARIOS:
            manifest = parse_manifest((ROOT / "agents" / name / "v1.yaml").read_bytes())
            grants = [tool.model_dump() for tool in manifest.spec.tools]
            conn.execute(
                text("""
                  INSERT INTO agentops.identity_profiles(team_id,environment_id,role_alias,tool_allowlist)
                  VALUES (:team,:environment,:alias,CAST(:grants AS jsonb))
                """),
                {
                    "team": team,
                    "environment": environment,
                    "alias": manifest.spec.identity_profile,
                    "grants": json.dumps(grants),
                },
            )
            policy = conn.execute(
                text(
                    "INSERT INTO agentops.policies(team_id,slug) VALUES (:team,:slug) RETURNING id"
                ),
                {"team": team, "slug": manifest.spec.policy},
            ).scalar_one()
            rules = Rules(
                rules=[
                    Rule(
                        tool=tool,
                        environments=["sandbox"],
                        decision="require_approval",
                        tags={"AgentOpsManaged": "true"},
                        resource_aliases=["synthetic-instance"],
                    )
                    if tool.name == "aws.ec2.reboot_instance"
                    else Rule(tool=tool, environments=["sandbox"], decision="allow")
                    for tool in manifest.spec.tools
                ]
            )
            version = conn.execute(
                text("""
                  INSERT INTO agentops.policy_versions(team_id,policy_id,version,bundle_digest,rules,publisher_id)
                  VALUES (:team,:policy,1,:digest,CAST(:rules AS jsonb),:actor) RETURNING id
                """),
                {
                    "team": team,
                    "policy": policy,
                    "digest": rules.digest(),
                    "actor": author,
                    "rules": rules.model_dump_json(),
                },
            ).scalar_one()
            conn.execute(
                text(
                    "UPDATE agentops.policies SET active_version_id=:version,epoch=1 WHERE id=:policy"
                ),
                {"version": version, "policy": policy},
            )


@contextmanager
def dashboard(password: str | None = None) -> Iterator[httpx.Client]:
    password = password or token_urlsafe(24)
    stack = Observability(f"agentops-demo-obs-{uuid4().hex}", "0", "0", password)
    try:
        stack.compose("up", "-d", "--wait", "--wait-timeout", "90")
        os.environ["AGENTOPS_OTLP_ORIGIN"] = stack.address("collector", "4318")
        grafana = stack.address("grafana", "3000")
        os.environ["AGENTOPS_GRAFANA_ORIGIN"] = grafana
        configure("agentops-reference-demo")
        with httpx.Client(
            base_url=grafana,
            auth=("local-observer", password),
            trust_env=False,
            timeout=4,
        ) as client:
            yield client
    finally:
        shutdown()
        stack.compose("down", "--volumes")


def verify(engine: Engine, grafana: httpx.Client) -> None:
    with engine.connect() as conn:
        approved = conn.execute(
            text("""
              SELECT e.trace_id,i.state FROM agentops.executions e
              JOIN agentops.tool_invocations i ON i.execution_id=e.id AND i.team_id=e.team_id
              JOIN agentops.tool_versions v ON v.id=i.tool_version_id
              JOIN agentops.tools t ON t.id=v.tool_id
              WHERE e.task_redacted='synthetic:approved remediation' AND t.slug='aws.ec2.reboot_instance'
            """)
        ).one()
        assert approved.state == "SUCCEEDED"
        rejected = conn.execute(
            text("""
              SELECT i.state FROM agentops.executions e
              JOIN agentops.tool_invocations i ON i.execution_id=e.id AND i.team_id=e.team_id
              JOIN agentops.tool_versions v ON v.id=i.tool_version_id
              JOIN agentops.tools t ON t.id=v.tool_id
              WHERE e.task_redacted='synthetic:rejected remediation' AND t.slug='aws.ec2.reboot_instance'
            """)
        ).scalar_one()
        assert rejected == "DENIED"
    tracer = trace.get_tracer_provider()
    meter = metrics.get_meter_provider()
    assert isinstance(tracer, TracerProvider) and tracer.force_flush(5000)
    assert isinstance(meter, MeterProvider) and meter.force_flush(5000)
    deadline = monotonic() + 30
    while monotonic() < deadline:
        try:
            stored = grafana.get(
                f"/api/datasources/proxy/uid/agentops-tempo/api/traces/{approved.trace_id}"
            )
            update = grafana.get(
                "/api/datasources/proxy/uid/agentops-prometheus/api/v1/query",
                params={
                    "query": 'agentops_tool_calls_total{tool="aws.ec2.reboot_instance",outcome="succeeded"}'
                },
            )
            if (
                stored.is_success
                and update.is_success
                and update.json()["data"]["result"]
            ):
                print(
                    "Verified the synthetic remediation trace and its Prometheus counter through Grafana."
                )
                return
        except httpx.HTTPError:
            pass
        sleep(1)
    raise RuntimeError(
        "Grafana did not return both the demo trace and the dispatch counter."
    )
