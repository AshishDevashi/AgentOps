from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from agentops_domain.ecs_identity import BODY, SIGNED, IdentityProof
from agentops_gateway.bootstrap_binding import ExpectedTask, matches
from agentops_gateway.ecs_bootstrap import Broker

REGION = "eu-west-2"
ROLE = "arn:aws:iam::123456789012:role/agentops-staging-runner-bootstrap"
ROLE_ID = "AROAFIXTURE0123456789"
TASK_ID = "a" * 32


def test_sts_proof_requires_exact_signed_fields_and_fixed_origin() -> None:
    now = datetime.now(UTC)
    date = now.strftime("%Y%m%dT%H%M%SZ")
    turn, challenge = uuid4(), uuid4()
    proof = IdentityProof(
        turn=turn,
        challenge=challenge,
        date=date,
        authorization=(
            "AWS4-HMAC-SHA256 Credential=ASIASYNTHETIC0000000/"
            f"{date[:8]}/{REGION}/sts/aws4_request, SignedHeaders={SIGNED}, Signature="
            + "a"
            * 64
        ),
        session_token="synthetic-session-token",
    )
    requests = []

    def exchange(message: httpx.Request) -> httpx.Response:
        requests.append(message.url)
        assert message.method == "POST"
        assert str(message.url) == f"https://sts.{REGION}.amazonaws.com/"
        assert message.content == BODY
        assert message.headers["x-agentops-turn"] == str(turn)
        assert message.headers["x-agentops-challenge"] == str(challenge)
        return httpx.Response(
            200,
            text=(
                '<GetCallerIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">'
                "<GetCallerIdentityResult>"
                f"<Arn>arn:aws:sts::123456789012:assumed-role/agentops-staging-runner-bootstrap/{TASK_ID}</Arn>"
                f"<UserId>{ROLE_ID}:{TASK_ID}</UserId>"
                "</GetCallerIdentityResult></GetCallerIdentityResponse>"
            ),
        )

    broker = Broker(
        "https://gateway.staging.internal:8443",
        REGION,
        ROLE,
        ROLE_ID,
        httpx.MockTransport(exchange),
    )
    result = broker.verify(proof, now)
    expected = ExpectedTask(
        f"arn:aws:ecs:{REGION}:123456789012:task/agentops-staging/{TASK_ID}",
        ROLE,
        ROLE_ID,
        turn,
        challenge,
    )
    assert matches(expected, result, now)
    bad = proof.model_copy(
        update={"authorization": proof.authorization.replace(SIGNED, "host;x-amz-date")}
    )
    with pytest.raises(ValueError, match="Invalid runner proof"):
        broker.verify(bad, now)
    assert len(requests) == 1
