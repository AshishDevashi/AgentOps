"""Launch a fixed local runner without forwarding operator credentials."""

import os
import subprocess
import sys
from pathlib import Path

from agentops_domain.runner import Bootstrap, local_gateway_origin
from agentops_telemetry.runtime import trace_headers

from database.runtime import Capability

ROOT = Path(__file__).resolve().parents[3]


def runner_environment() -> dict[str, str]:
    return {
        "PATH": os.defpath,
        "PYTHONPATH": os.pathsep.join(
            str(ROOT / location)
            for location in (
                "services/agent-runner",
                "packages/domain-models",
                "packages/telemetry",
            )
        ),
        "PYTHONDONTWRITEBYTECODE": "1",
        "AWS_EC2_METADATA_DISABLED": "true",
        **(
            {"AGENTOPS_OTLP_ORIGIN": origin}
            if (origin := os.environ.get("AGENTOPS_OTLP_ORIGIN"))
            else {}
        ),
        **(
            {"AGENTOPS_TRACE_PARENT": parent}
            if (parent := trace_headers().get("traceparent"))
            else {}
        ),
    }


def launch_local(origin: str, capability: Capability, *, timeout: float = 30) -> None:
    if not local_gateway_origin(origin) or not 0 < timeout <= 90:
        raise ValueError("Invalid local runner configuration.")
    bootstrap = Bootstrap(
        origin=origin,
        turn_id=capability.id,
        token=capability.token,
        nonce=capability.nonce,
    )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "agentops_runner.entry"],
            cwd=ROOT,
            env=runner_environment(),
            input=bootstrap.model_dump_json(),
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError("Runner subprocess exceeded its deadline.") from None
    if result.returncode:
        raise RuntimeError("Fixed runner subprocess failed.")
