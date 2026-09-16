import json
from collections.abc import Iterator, Mapping
from subprocess import CalledProcessError, CompletedProcess, TimeoutExpired, run
from typing import Any
from uuid import uuid4

import pytest

from scripts.local_compose import LocalCompose

pytestmark = pytest.mark.integration
SERVICES = {"postgres", "temporal", "temporal-schema", "keycloak", "opa"}
CLOUD_ENV_PREFIXES = ("AWS_", "OPENAI_", "AZURE_OPENAI_", "BEDROCK_")


@pytest.fixture(scope="module")
def compose() -> LocalCompose:
    stack = LocalCompose(project=f"agentops-smoke-{uuid4().hex}", port="0")
    stack.env = {
        key: value
        for key, value in stack.env.items()
        if not key.startswith(CLOUD_ENV_PREFIXES)
    }
    return stack


@pytest.fixture(scope="module")
def stack(compose: LocalCompose) -> Iterator[LocalCompose]:
    try:
        compose.up()
        yield compose
    except (CalledProcessError, TimeoutExpired, OSError, ValueError):
        compose.run("ps", "--all", check=False)
        compose.run("logs", "--tail", "30", check=False)
        raise
    finally:
        compose.run("down", "--volumes")


def test_compose_configuration_is_local_and_pinned(compose: LocalCompose) -> None:
    config: dict[str, Any] = json.loads(
        compose.run("config", "--format", "json", capture=True).stdout
    )
    services = config["services"]
    assert set(services) == SERVICES
    assert config["networks"]["backend"]["internal"] is True
    assert services["keycloak"]["networks"].keys() == {"backend", "identity"}
    assert all("@sha256:" in service["image"] for service in services.values())
    assert all(not service.get("privileged") for service in services.values())
    for name, service in services.items():
        assert all(
            "docker.sock" not in mount.get("source", "")
            for mount in service.get("volumes", [])
        )
        assert not any(
            key.startswith(CLOUD_ENV_PREFIXES) for key in service.get("environment", {})
        )
        ports = service.get("ports", [])
        if name == "keycloak":
            assert len(ports) == 1
            assert ports[0]["host_ip"] == "127.0.0.1"
            assert ports[0]["target"] == 8080
        else:
            assert ports == []
            assert service["networks"].keys() == {"backend"}


def test_services_are_healthy_on_the_requested_platform(stack: LocalCompose) -> None:
    def docker_output(*args: str) -> str:
        return run(
            [*stack.docker, *args],
            env=stack.env,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()

    expected_platform = stack.env.get("DOCKER_DEFAULT_PLATFORM") or docker_output(
        "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"
    )
    for service in sorted(SERVICES):
        container = stack.run(
            "ps", "--all", "--quiet", service, capture=True
        ).stdout.strip()
        assert container
        metadata = json.loads(docker_output("container", "inspect", container))[0]
        state = metadata["State"]
        if service == "temporal-schema":
            assert (state["Status"], state["ExitCode"]) == ("exited", 0)
        else:
            assert state["Health"]["Status"] == "healthy", service

        descriptor = metadata.get("ImageManifestDescriptor") or {}
        variant = descriptor.get("platform")
        if variant:
            platform = f"{variant['os']}/{variant['architecture']}"
        else:
            platform = docker_output(
                "image",
                "inspect",
                "--format",
                "{{.Os}}/{{.Architecture}}",
                metadata["Image"],
            )
        assert platform == expected_platform, service


def psql(
    stack: LocalCompose,
    database: str,
    query: str,
    *,
    user: str = "postgres",
    check: bool = True,
) -> CompletedProcess[str]:
    return stack.run(
        "exec",
        "-T",
        "--env",
        f"PGPASSWORD=local-{user}-only",
        "postgres",
        "psql",
        "-X",
        "-h",
        "127.0.0.1",
        "-U",
        user,
        "-d",
        database,
        "-At",
        "--set",
        "ON_ERROR_STOP=1",
        "-c",
        query,
        capture=True,
        check=check,
    )


def test_postgres_service_roles_are_isolated(stack: LocalCompose) -> None:
    for database, login in [
        ("agentops", "postgres"),
        ("temporal", "temporal"),
        ("temporal_visibility", "temporal"),
        ("keycloak", "keycloak"),
    ]:
        result = psql(stack, database, "SELECT current_database()", user=login)
        assert result.stdout.strip() == database

    for database, login in [("keycloak", "temporal"), ("temporal", "keycloak")]:
        result = psql(stack, database, "SELECT 1", user=login, check=False)
        assert result.returncode != 0
        assert f'permission denied for database "{database}"' in result.stderr


def test_temporal_serves_namespace_operations(stack: LocalCompose) -> None:
    namespace = "agentops-smoke"
    stack.temporal("operator", "namespace", "create", "--namespace", namespace)
    result = stack.temporal(
        "operator", "namespace", "describe", "--namespace", namespace, capture=True
    )
    assert namespace in result.stdout


def test_keycloak_oidc_discovery(stack: LocalCompose) -> None:
    body = stack.keycloak_discovery()
    assert body["jwks_uri"] == f"{body['issuer']}/protocol/openid-connect/certs"


def opa_request(
    stack: LocalCompose, path: str, data: Mapping[str, object] | None = None
) -> dict[str, Any]:
    request: dict[str, object] = {
        "url": f"http://opa:8181{path}",
        "method": "GET",
        "timeout": "3s",
    }
    if data is not None:
        request.update({"method": "POST", "body": {"input": data}})
    response = stack.run(
        "exec",
        "-T",
        "opa",
        "/opa",
        "eval",
        "--format",
        "raw",
        "--fail",
        f"http.send({json.dumps(request)})",
        capture=True,
    )
    result: dict[str, Any] = json.loads(response.stdout)
    assert result["status_code"] == 200
    return result


def test_opa_health_and_default_deny(stack: LocalCompose) -> None:
    assert opa_request(stack, "/health")["body"] == {}
    for inputs in (
        {},
        {"user_role": "admin", "tool": "aws.ec2.reboot_instance", "decision": "allow"},
    ):
        result = opa_request(stack, "/v1/data/agentops/authz/decision", inputs)
        assert result["body"]["result"] == {
            "decision": "deny",
            "policy_version": "bootstrap-v1",
            "reason_codes": ["no_approved_rule"],
        }


def test_postgres_data_survives_normal_shutdown(stack: LocalCompose) -> None:
    psql(
        stack,
        "agentops",
        "CREATE TABLE compose_smoke (id integer); INSERT INTO compose_smoke VALUES (42)",
    )
    stack.run("down")
    stack.up()
    assert (
        psql(stack, "agentops", "SELECT id FROM compose_smoke").stdout.strip() == "42"
    )
