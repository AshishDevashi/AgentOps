"""Fixed local turn process. Boot material is accepted once on stdin."""

import os
import sys

import httpx
from agentops_domain.runner import DECISION, Bootstrap, Context, local_gateway_origin
from agentops_domain.wire import strict_json
from agentops_telemetry.runtime import configure, event, operation, trace_headers


def run(bootstrap: Bootstrap) -> None:
    if not local_gateway_origin(bootstrap.origin):
        raise ValueError("Local runner expects a loopback gateway.")
    base = f"{bootstrap.origin}/internal/turns/{bootstrap.turn_id}"
    with httpx.Client(
        timeout=5,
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


def main() -> None:
    configure("agentops-runner")
    try:
        raw = sys.stdin.buffer.read(4097)
        if len(raw) > 4096:
            raise ValueError("Bootstrap was too large.")
        with operation(
            "runner.turn", remote_parent=os.environ.get("AGENTOPS_TRACE_PARENT")
        ):
            run(Bootstrap.model_validate_json(raw))
            event("runner.turn_completed")
    except (ValueError, httpx.HTTPError):
        raise SystemExit("Runner turn rejected.") from None


if __name__ == "__main__":
    main()
