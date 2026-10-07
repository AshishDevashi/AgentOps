"""Fixed STS request shared by the runner and its private bootstrap broker."""

import re
import ssl
from importlib import import_module
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, StringConstraints

from agentops_domain.manifest import StrictModel

BODY = b"Action=GetCallerIdentity&Version=2011-06-15"
AUDIENCE = "agentops.runner.bootstrap.v1"
CONTENT_TYPE = "application/x-www-form-urlencoded"
AUTH = re.compile(
    r"AWS4-HMAC-SHA256 Credential=[A-Z0-9]{16,32}/([0-9]{8})/([a-z0-9-]+)/sts/aws4_request, "
    r"SignedHeaders=([a-z0-9;-]+), Signature=[a-f0-9]{64}"
)
SIGNED = (
    "content-type;host;x-agentops-audience;x-agentops-challenge;x-agentops-turn;"
    "x-amz-date;x-amz-security-token"
)


class IdentityProof(StrictModel):
    turn: UUID = Field(strict=False)
    challenge: UUID = Field(strict=False)
    authorization: Annotated[str, StringConstraints(max_length=1024)] = Field(
        repr=False
    )
    session_token: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z0-9+/=_-]{16,8192}$")
    ] = Field(repr=False)
    date: Annotated[str, StringConstraints(pattern=r"^[0-9]{8}T[0-9]{6}Z$")]


def private_origin(value: str) -> bool:
    address = urlsplit(value)
    return (
        address.scheme == "https"
        and bool(
            address.hostname and re.fullmatch(r"[a-z0-9][a-z0-9.-]+", address.hostname)
        )
        and address.port == 8443
        and not (
            address.username
            or address.password
            or address.path
            or address.query
            or address.fragment
        )
    )


def trust(ca: str) -> ssl.SSLContext:
    if not ca:
        raise ValueError("The workload CA is required.")
    return ssl.create_default_context(cadata=ca)


def sts_host(region: str) -> str:
    if not re.fullmatch(r"[a-z]{2}-[a-z]+-[0-9]+", region):
        raise ValueError("Use an exact AWS commercial region.")
    return f"sts.{region}.amazonaws.com"


def request_headers(region: str, turn: UUID, challenge: UUID) -> dict[str, str]:
    return {
        "Host": sts_host(region),
        "Content-Type": CONTENT_TYPE,
        "X-AgentOps-Audience": AUDIENCE,
        "X-AgentOps-Turn": str(turn),
        "X-AgentOps-Challenge": str(challenge),
    }


def sign(region: str, turn: UUID, challenge: UUID) -> IdentityProof:
    session = import_module("botocore.session").get_session()
    credentials = session.get_credentials()
    if credentials is None or credentials.method != "container-role":
        raise ValueError("Only ECS task identity can sign the runner proof.")
    request = import_module("botocore.awsrequest").AWSRequest(
        method="POST",
        url=f"https://{sts_host(region)}/",
        data=BODY,
        headers=request_headers(region, turn, challenge),
    )
    import_module("botocore.auth").SigV4Auth(
        credentials.get_frozen_credentials(), "sts", region
    ).add_auth(request)
    return IdentityProof(
        turn=turn,
        challenge=challenge,
        authorization=request.headers["Authorization"],
        session_token=request.headers["X-Amz-Security-Token"],
        date=request.headers["X-Amz-Date"],
    )
