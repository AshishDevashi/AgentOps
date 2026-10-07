"""Fixed local turn process. Boot material is accepted once on stdin."""

import os
import ssl
import sys
from time import monotonic, sleep
from uuid import UUID

import httpx
from agentops_domain.ecs_identity import private_origin, sign, trust
from agentops_domain.runner import DECISION, Bootstrap, Context, local_gateway_origin
from agentops_domain.wire import strict_json
from agentops_telemetry.runtime import configure, event, operation, trace_headers


def run(bootstrap: Bootstrap, workload_ca: ssl.SSLContext | None = None) -> None:
    valid_origin = (
        private_origin(bootstrap.origin)
        if workload_ca
        else local_gateway_origin(bootstrap.origin)
    )
    if not valid_origin:
        raise ValueError("Local runner expects a loopback gateway.")
    base = f"{bootstrap.origin}/internal/turns/{bootstrap.turn_id}"
    with httpx.Client(
        timeout=25 if workload_ca else 5,
        verify=workload_ca or True,
        trust_env=False,
        headers={"Authorization": f"Bearer {bootstrap.token}", **trace_headers()},
    ) as client:
        response = client.get(base + "/context")
        response.raise_for_status()
        context = Context.model_validate_json(response.content)
        if context.turn_id != bootstrap.turn_id:
            raise ValueError("Runner context is bound to a different turn.")
        model = client.post(base + "/model", json={})
        if model.status_code == 422:
            model = client.post(base + "/model", json={})
        model.raise_for_status()
        decision = DECISION.validate_python(strict_json(model.content))
        result = client.post(
            base + "/result",
            json={
                "nonce": bootstrap.nonce,
                "decision": decision.model_dump(mode="json"),
            },
        )
        result.raise_for_status()


def ecs_bootstrap(origin: str, ca: ssl.SSLContext) -> Bootstrap:
    if not private_origin(origin):
        raise ValueError("Invalid private gateway origin.")
    session = UUID(os.environ["AGENTOPS_RUNNER_SESSION"])
    challenge = UUID(os.environ["AGENTOPS_RUNNER_CHALLENGE"])
    deadline = monotonic() + 25
    with httpx.Client(verify=ca, trust_env=False, timeout=5) as client:
        while monotonic() < deadline:
            proof = sign(os.environ["AWS_REGION"], session, challenge)
            response = client.post(
                origin + "/internal/bootstrap", json=proof.model_dump(mode="json")
            )
            # Retry only while the association from RunTask is not committed.
            if response.status_code == 409:
                sleep(0.5)
                continue
            response.raise_for_status()
            result = Bootstrap.model_validate_json(response.content)
            if result.origin != origin or result.turn_id != session:
                raise ValueError("Broker response was for a different task.")
            return result
    raise ValueError("Runner registration expired.")


def main() -> None:
    configure("agentops-runner")
    try:
        if os.environ.get("AGENTOPS_RUNNER_SESSION"):
            ca = trust(os.environ["AGENTOPS_WORKLOAD_CA_PEM"])
            with operation("runner.turn"):
                run(ecs_bootstrap(os.environ["AGENTOPS_GATEWAY_ORIGIN"], ca), ca)
            return
        raw = sys.stdin.buffer.read(4097)
        if len(raw) > 4096:
            raise ValueError("Bootstrap was too large.")
        with operation(
            "runner.turn", remote_parent=os.environ.get("AGENTOPS_TRACE_PARENT")
        ):
            run(Bootstrap.model_validate_json(raw))
            event("runner.turn_completed")
    except (ValueError, KeyError, httpx.HTTPError):
        raise SystemExit("Runner turn rejected.") from None


if __name__ == "__main__":
    main()
