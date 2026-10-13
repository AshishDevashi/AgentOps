"""Run browser journeys against the real local Keycloak and BFF."""

import asyncio
import json
import os
import signal
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from secrets import token_bytes
from socket import AF_INET, SOCK_STREAM, socket
from subprocess import run
from sys import argv
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

import uvicorn
from agentops_api.main import create_app
from agentops_api.oidc import Settings
from agentops_domain.opa import Evaluator
from agentops_domain.policy import Rules
from agentops_gateway.api import create_app as create_gateway
from agentops_gateway.invocations import InvocationSettings
from agentops_worker.activities import Activities
from agentops_worker.service import Dispatch, build_worker, connect_local
from sqlalchemy import text

from database.telemetry import register_gauges
from scripts.local_compose import ROOT
from scripts.reference_demo import dashboard, provision, verify
from scripts.seed_local_identity import OPERATOR, TEAMS, seed
from tests.integration.conftest import Database, database_project
from tests.integration.test_runner_identity import serve_local

AUDITOR_SUBJECT = "10000000-0000-4000-8000-000000000003"


def configure_identity(database: Database, directory: Path, origin: str) -> str:
    realm = json.loads(
        (ROOT / "infrastructure/local/keycloak/agentops-local-realm.json").read_text(
            encoding="utf-8"
        )
    )
    realm["clients"][0]["redirectUris"] = [origin + "/api/v1/auth/callback"]
    realm["users"].append(
        {
            "id": AUDITOR_SUBJECT,
            "username": "local-auditor",
            "enabled": True,
            "emailVerified": True,
            "firstName": "Local",
            "lastName": "Auditor",
            "email": "auditor@example.invalid",
            "credentials": [
                {"type": "password", "value": "local-auditor-demo", "temporary": False}
            ],
        }
    )
    fixture = directory / "realm.json"
    fixture.write_text(json.dumps(realm), encoding="utf-8")
    compose = directory / "compose.json"
    compose.write_text(
        json.dumps(
            {
                "services": {
                    "keycloak": {
                        "volumes": [
                            f"{fixture}:/opt/keycloak/data/import/agentops-local-realm.json:ro"
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    database.compose.argv.extend(["--file", str(compose)])
    database.compose.run(
        "up", "-d", "--wait", "--wait-timeout", "100", "keycloak", timeout=150
    )
    issuer = database.compose.keycloak_discovery()["issuer"]
    if not isinstance(issuer, str):
        raise ValueError("Local identity provider returned no issuer.")
    return issuer


def provision_registry(database: Database) -> None:
    with database.engines["migration"].begin() as conn:
        team = TEAMS["platform"]
        environment = conn.execute(
            text("""
              INSERT INTO agentops.environments(slug,account_id,region,sandbox)
              VALUES ('sandbox','000000000000','eu-west-2',true) RETURNING id
            """)
        ).scalar_one()
        conn.execute(
            text("""
              INSERT INTO agentops.identity_profiles(team_id,environment_id,role_alias,tool_allowlist)
              VALUES (:team,:environment,'sandbox-readonly',CAST(:tools AS jsonb))
            """),
            {
                "team": team,
                "environment": environment,
                "tools": json.dumps(
                    [
                        {"name": "aws.ec2.list_instances", "version": 1},
                        {"name": "aws.cloudwatch.get_metrics", "version": 1},
                    ]
                ),
            },
        )
        policy = conn.execute(
            text(
                "INSERT INTO agentops.policies(team_id,slug) VALUES (:team,'infrastructure-readonly') RETURNING id"
            ),
            {"team": team},
        ).scalar_one()
        rules = Rules.model_validate(
            {
                "rules": [
                    {
                        "tool": {"name": "aws.ec2.list_instances", "version": 1},
                        "decision": "require_approval",
                        "environments": ["sandbox"],
                    }
                ]
            }
        )
        version = conn.execute(
            text("""
              INSERT INTO agentops.policy_versions(team_id,policy_id,version,bundle_digest,rules,publisher_id)
              SELECT :team,:policy,1,:digest,CAST(:rules AS jsonb),id
              FROM agentops.users WHERE subject=:subject RETURNING id
            """),
            {
                "team": team,
                "policy": policy,
                "digest": rules.digest(),
                "rules": rules.model_dump_json(),
                "subject": str(OPERATOR),
            },
        ).scalar_one()
        conn.execute(
            text(
                "UPDATE agentops.policies SET active_version_id=:version,epoch=1 WHERE id=:policy"
            ),
            {"version": version, "policy": policy},
        )


@contextmanager
def workflow_runtime(database: Database, *, approval_ttl: int = 15) -> Iterator[str]:
    database.compose.argv.extend(
        ["--file", str(ROOT / "infrastructure/local/temporal-access.yaml")]
    )
    database.compose.env["AGENTOPS_TEMPORAL_PORT"] = "0"
    database.compose.run(
        "up", "-d", "--wait", "--wait-timeout", "120", "temporal", "opa", timeout=180
    )
    address = database.compose.run(
        "port", "temporal", "7233", capture=True
    ).stdout.strip()
    opa = (
        "http://"
        + database.compose.run("port", "opa", "8181", capture=True).stdout.strip()
    )
    namespace = f"browser-{uuid4().hex[:12]}"
    database.compose.temporal(
        "operator", "namespace", "create", "--namespace", namespace
    )
    settings = InvocationSettings(
        token_bytes(32), token_bytes(32), Evaluator(opa), approval_ttl=approval_ttl
    )
    gateway = create_gateway(
        database.engines["gateway"], local_fake=True, invocations=settings
    )
    with serve_local(gateway) as origin:
        finished, ready = Event(), Event()

        async def work() -> None:
            client = await connect_local(address, namespace)
            queue = "agentops-browser-tests"
            engine = database.engines["worker"]
            activities = Activities(engine, origin, worker_key=settings.worker_key)
            dispatch = Dispatch(engine, client, queue)
            with ThreadPoolExecutor(5) as executor:
                async with build_worker(client, queue, activities, executor):
                    ready.set()
                    while not finished.is_set():
                        await dispatch.tick()
                        await asyncio.sleep(0.3)

        thread = Thread(target=lambda: asyncio.run(work()), daemon=True)
        thread.start()
        try:
            if not ready.wait(15):
                raise RuntimeError(
                    "The disposable Temporal worker did not become ready."
                )
            yield opa
        finally:
            finished.set()
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("The disposable Temporal worker did not shut down.")


@contextmanager
def portal(
    database: Database, directory: Path, opa: str, *, demo: bool = False
) -> Iterator[str]:
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        issuer = configure_identity(database, directory, origin)
        seed(database.engines["migration"], issuer)
        with database.engines["migration"].begin() as conn:
            user = conn.execute(
                text("""
                  INSERT INTO agentops.users(issuer,subject,display_name)
                  VALUES (:issuer,:subject,'Local Auditor') RETURNING id
                """),
                {"issuer": issuer, "subject": AUDITOR_SUBJECT},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO agentops.memberships(team_id,user_id,role) VALUES (:team,:id,'auditor')"
                ),
                {"team": TEAMS["platform"], "id": user},
            )
        provision_registry(database)
        if demo:
            provision(database.engines["migration"])
            register_gauges(database.engines["control"])
        key, cert = directory / "local.key", directory / "local.crt"
        run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-noenc",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            stdin=None,
            capture_output=True,
            check=True,
            timeout=10,
        )
        app = create_app(
            settings=Settings(issuer, "agentops-bff", origin, token_bytes(32)),
            engine=database.engines["control"],
            portal_dir=ROOT / "apps/web-portal/dist",
            opa_endpoint=opa,
            audit_reader=database.engines["audit_reader"],
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                log_level="warning",
                access_log=False,
                ssl_certfile=str(cert),
                ssl_keyfile=str(key),
            )
        )
        service = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        service.start()
        try:
            until = monotonic() + 10
            while not server.started and service.is_alive() and monotonic() < until:
                sleep(0.05)
            if not server.started:
                raise RuntimeError("The HTTPS BFF did not become ready.")
            yield origin
        finally:
            server.should_exit = True
            service.join(timeout=10)


def main() -> None:
    arguments = argv[1:]
    if arguments not in ([], ["--demo"], ["--serve"]):
        raise SystemExit(
            "Expected --demo or --serve, or no argument for browser acceptance."
        )
    demo, interactive = arguments == ["--demo"], arguments == ["--serve"]
    password = os.environ.get("AGENTOPS_GRAFANA_PASSWORD") if interactive else None
    if interactive and not password:
        raise SystemExit("Set AGENTOPS_GRAFANA_PASSWORD for the local demo account.")
    stop = Event()
    if interactive:
        # Make and uv can both forward the terminal signal to this process.
        # Leave cleanup uninterrupted while the disposable contexts unwind.
        def stop_demo(_: int, __: object) -> None:
            stop.set()

        signal.signal(signal.SIGINT, stop_demo)
        signal.signal(signal.SIGTERM, stop_demo)
    capture = demo and os.environ.get("AGENTOPS_CAPTURE_DEMO") == "1"
    artifacts = ROOT / ".local/release/demo"
    if capture:
        artifacts.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(prefix="agentops-e2e-") as temporary,
        database_project() as database,
        dashboard(password) if demo or interactive else nullcontext() as evidence,
        workflow_runtime(database, approval_ttl=900 if interactive else 15) as opa,
        portal(database, Path(temporary), opa, demo=demo or interactive) as origin,
    ):
        if interactive:
            print(f"AgentOps fake-mode portal  {origin}", flush=True)
            print(f"Grafana  {os.environ['AGENTOPS_GRAFANA_ORIGIN']}", flush=True)
            print("Press Ctrl-C to stop this disposable stack.", flush=True)
            stop.wait()
            return
        run(
            ["pnpm", "--filter", "@agentops/web-portal", "run", "e2e"],
            cwd=ROOT,
            env={
                **os.environ,
                "AGENTOPS_E2E_ORIGIN": origin,
                "AGENTOPS_E2E_DEMO": "1" if demo else "0",
                "AGENTOPS_E2E_CAPTURE_DIR": str(artifacts) if capture else "",
            },
            check=True,
            timeout=180,
        )
        if evidence is not None:
            verify(database.engines["migration"], evidence)


if __name__ == "__main__":
    main()
