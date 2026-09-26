"""Manage the checkout's local Compose project."""

import argparse
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess, TimeoutExpired, run
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
LOCAL_PROJECT = f"agentops-local-{sha256(os.fsencode(ROOT)).hexdigest()[:12]}"


def local_docker_host() -> str:
    context = os.environ.get("DOCKER_CONTEXT")
    endpoint = os.environ.get("DOCKER_HOST")
    if context or not endpoint:
        context = (
            context
            or run(
                ["docker", "context", "show"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
        )
        endpoint = run(
            [
                "docker",
                "context",
                "inspect",
                context,
                "--format",
                "{{.Endpoints.docker.Host}}",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    if not endpoint.startswith("unix:///"):
        raise ValueError(
            "AgentOps local Compose requires a local Unix Docker endpoint."
        )
    return endpoint


class LocalCompose:
    def __init__(
        self,
        project: str = LOCAL_PROJECT,
        port: str = "8080",
        *,
        postgres_access: bool = False,
    ) -> None:
        if not port.isascii() or not port.isdecimal() or not 0 <= int(port) <= 65535:
            raise ValueError("AGENTOPS_KEYCLOAK_PORT must be a port number (0–65535).")
        self.docker = ["docker", "--host", local_docker_host()]
        self.argv = [
            *self.docker,
            "compose",
            "--project-name",
            project,
            "--project-directory",
            str(ROOT),
            "--file",
            str(ROOT / "compose.yaml"),
            "--env-file",
            str(ROOT / ".env.example"),
        ]
        if postgres_access:
            self.argv.extend(
                [
                    "--file",
                    str(ROOT / "infrastructure/local/postgres/compose-access.yaml"),
                ]
            )
        self.env = os.environ.copy()
        self.env.pop("DOCKER_HOST", None)
        self.env.pop("DOCKER_CONTEXT", None)
        self.env["AGENTOPS_KEYCLOAK_PORT"] = port

    def run(
        self,
        *args: str,
        capture: bool = False,
        check: bool = True,
        timeout: int = 90,
    ) -> CompletedProcess[str]:
        return run(
            [*self.argv, *args],
            cwd=ROOT,
            env=self.env,
            check=check,
            capture_output=capture,
            text=True,
            timeout=timeout,
        )

    def temporal(self, *args: str, capture: bool = False) -> CompletedProcess[str]:
        return self.run(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "temporal-schema",
            "temporal",
            "--address",
            "temporal:7233",
            "--command-timeout",
            "10s",
            *args,
            capture=capture,
        )

    def up(self) -> None:
        self.run("up", "--detach", "--wait", "--wait-timeout", "240", timeout=600)
        self.temporal("operator", "cluster", "health")
        self.keycloak_discovery()

    def keycloak_discovery(self) -> dict[str, object]:
        address = self.run("port", "keycloak", "8080", capture=True).stdout.strip()
        host, _, port = address.partition(":")
        if host != "127.0.0.1" or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise ValueError("Keycloak must publish an HTTP port on 127.0.0.1.")

        issuer = f"http://127.0.0.1:{port}/realms/agentops-local"
        with build_opener(ProxyHandler({})).open(
            f"{issuer}/.well-known/openid-configuration", timeout=10
        ) as response:
            discovery: dict[str, object] = json.load(response)
        if discovery.get("issuer") != issuer:
            raise ValueError("Keycloak OIDC discovery returned the wrong issuer.")
        return discovery


def main() -> None:
    commands = {
        "down": ("down",),
        "status": ("ps", "--all"),
        "logs": ("logs", "--tail", "100"),
        "reset-demo": ("down", "--volumes"),
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", *commands))
    action = parser.parse_args().action
    if action == "reset-demo" and os.environ.get("CONFIRM_LOCAL_RESET") != "1":
        parser.error("Local demo reset requires CONFIRM_LOCAL_RESET=1.")

    try:
        development = os.environ.get("AGENTOPS_DEV_ENDPOINTS") == "1"
        stack = LocalCompose(
            port=os.environ.get("AGENTOPS_KEYCLOAK_PORT", "8080"),
            postgres_access=development,
        )
        if development:
            for service in ("opa", "temporal"):
                stack.argv.extend(
                    [
                        "--file",
                        str(ROOT / f"infrastructure/local/{service}-access.yaml"),
                    ]
                )
        if action == "up":
            stack.up()
        else:
            stack.run(*commands[action])
    except CalledProcessError as error:
        if error.stderr:
            print(error.stderr.strip(), file=sys.stderr)
        raise SystemExit(error.returncode) from None
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except TimeoutExpired:
        raise SystemExit("Local Docker Compose command timed out.") from None


if __name__ == "__main__":
    main()
