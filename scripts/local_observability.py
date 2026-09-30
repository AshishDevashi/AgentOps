"""Manage the private, checkout-specific observability stack."""

import os
from dataclasses import dataclass
from subprocess import CompletedProcess, run
from sys import argv

from scripts.local_compose import LOCAL_PROJECT, ROOT, local_docker_host


@dataclass(frozen=True)
class Observability:
    project: str = LOCAL_PROJECT + "-observability"
    otlp_port: str = "14318"
    grafana_port: str = "3000"
    password: str | None = None

    def compose(self, *args: str, capture: bool = False) -> CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("DOCKER_HOST", None)
        env.pop("DOCKER_CONTEXT", None)
        if self.password is not None:
            env["AGENTOPS_GRAFANA_PASSWORD"] = self.password
        env["AGENTOPS_OTLP_PORT"] = self.otlp_port
        env["AGENTOPS_GRAFANA_PORT"] = self.grafana_port
        return run(
            [
                "docker",
                "--host",
                local_docker_host(),
                "compose",
                "--project-directory",
                str(ROOT),
                "--project-name",
                self.project,
                "--file",
                str(ROOT / "observability/compose.yaml"),
                *args,
            ],
            env=env,
            cwd=ROOT,
            capture_output=capture,
            text=True,
            timeout=240,
            check=True,
        )

    def address(self, service: str, port: str) -> str:
        address = self.compose("port", service, port, capture=True).stdout.strip()
        host, _, number = address.partition(":")
        if (
            host != "127.0.0.1"
            or not number.isdecimal()
            or not 0 < int(number) <= 65535
        ):
            raise ValueError(
                "Observability endpoints must use assigned loopback ports."
            )
        return f"http://{address}"


if __name__ == "__main__":
    if len(argv) != 2 or argv[1] not in {"telemetry-up", "telemetry-down"}:
        raise SystemExit("Expected telemetry-up or telemetry-down.")
    settings = Observability(
        otlp_port=os.environ.get("AGENTOPS_OTLP_PORT", "14318"),
        grafana_port=os.environ.get("AGENTOPS_GRAFANA_PORT", "3000"),
    )
    if argv[1] == "telemetry-up":
        settings.compose("up", "-d", "--wait", "--wait-timeout", "90")
    else:
        settings.compose("down")
