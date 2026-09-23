"""Fixed local turn process. Boot material is accepted once on stdin."""

import sys

import httpx
from agentops_domain.runner import Bootstrap, Context, local_gateway_origin


def run(bootstrap: Bootstrap) -> None:
    if not local_gateway_origin(bootstrap.origin):
        raise ValueError("Local runner expects a loopback gateway.")
    base = f"{bootstrap.origin}/internal/turns/{bootstrap.turn_id}"
    with httpx.Client(
        timeout=5,
        trust_env=False,
        headers={"Authorization": f"Bearer {bootstrap.token}"},
    ) as client:
        response = client.get(base + "/context")
        response.raise_for_status()
        context = Context.model_validate_json(response.content)
        if context.turn_id != bootstrap.turn_id:
            raise ValueError("Runner context is bound to a different turn.")
        result = client.post(
            base + "/result",
            json={
                "nonce": bootstrap.nonce,
                "decision": {
                    "kind": "final",
                    "text": "Synthetic runner completed the turn.",
                },
            },
        )
        result.raise_for_status()


def main() -> None:
    try:
        raw = sys.stdin.buffer.read(4097)
        if len(raw) > 4096:
            raise ValueError("Bootstrap was too large.")
        run(Bootstrap.model_validate_json(raw))
    except (ValueError, httpx.HTTPError):
        raise SystemExit("Runner turn rejected.") from None


if __name__ == "__main__":
    main()
