"""Run browser journeys against the real local Keycloak and BFF."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from secrets import token_bytes
from socket import AF_INET, SOCK_STREAM, socket
from subprocess import run
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

import uvicorn
from agentops_api.main import create_app
from agentops_api.oidc import Settings
from sqlalchemy import text

from scripts.local_compose import ROOT
from scripts.seed_local_identity import TEAMS, seed
from tests.integration.conftest import Database, database_project


def configure_identity(database: Database, directory: Path, origin: str) -> str:
    realm = json.loads(
        (ROOT / "infrastructure/local/keycloak/agentops-local-realm.json").read_text(
            encoding="utf-8"
        )
    )
    realm["clients"][0]["redirectUris"] = [origin + "/api/v1/auth/callback"]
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
        conn.execute(
            text(
                "INSERT INTO agentops.policies(team_id,slug) VALUES (:team,'infrastructure-readonly')"
            ),
            {"team": team},
        )


@contextmanager
def portal(database: Database, directory: Path) -> Iterator[str]:
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        issuer = configure_identity(database, directory, origin)
        seed(database.engines["migration"], issuer)
        provision_registry(database)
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


if __name__ == "__main__":
    with (
        TemporaryDirectory(prefix="agentops-e2e-") as temporary,
        database_project() as database,
    ):
        with portal(database, Path(temporary)) as origin:
            run(
                ["pnpm", "--filter", "@agentops/web-portal", "run", "e2e"],
                cwd=ROOT,
                env={**os.environ, "AGENTOPS_E2E_ORIGIN": origin},
                check=True,
                timeout=180,
            )
