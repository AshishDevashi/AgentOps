"""Verify fixed task identity at STS, then issue one scoped runner capability."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from xml.etree import ElementTree

import httpx
from agentops_domain.ecs_identity import (
    AUDIENCE,
    AUTH,
    BODY,
    SIGNED,
    IdentityProof,
    request_headers,
    sts_host,
)
from agentops_domain.runner import Bootstrap
from fastapi import HTTPException
from sqlalchemy import Engine, text

from agentops_gateway.bootstrap_binding import ExpectedTask, VerifiedIdentity, matches
from database.connection import transaction
from database.runtime import hash_capability

NS = "{https://sts.amazonaws.com/doc/2011-06-15/}"


@dataclass(frozen=True)
class Broker:
    origin: str
    region: str
    role_arn: str
    role_id: str
    transport: httpx.BaseTransport | None = None

    def verify(self, proof: IdentityProof, now: datetime) -> VerifiedIdentity:
        authorization = AUTH.fullmatch(proof.authorization)
        dated = datetime.strptime(proof.date, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if (
            not authorization
            or authorization.groups() != (proof.date[:8], self.region, SIGNED)
            or not timedelta(0) <= now - dated <= timedelta(seconds=30)
        ):
            raise ValueError("Invalid runner proof.")
        headers = request_headers(self.region, proof.turn, proof.challenge)
        headers.update(
            {
                "Authorization": proof.authorization,
                "X-Amz-Date": proof.date,
                "X-Amz-Security-Token": proof.session_token,
            }
        )
        with (
            httpx.Client(
                timeout=3,
                trust_env=False,
                follow_redirects=False,
                transport=self.transport,
            ) as client,
            client.stream(
                "POST",
                f"https://{sts_host(self.region)}/",
                headers=headers,
                content=BODY,
            ) as reply,
        ):
            reply.raise_for_status()
            body = bytearray()
            for part in reply.iter_bytes(chunk_size=1024):
                body.extend(part)
                if len(body) > 8192:
                    raise ValueError("Unexpected STS response.")
        if b"<!" in body:
            raise ValueError("Unexpected STS response.")
        result = ElementTree.fromstring(body).find(f"{NS}GetCallerIdentityResult")
        if result is None:
            raise ValueError("Unexpected STS response.")
        return VerifiedIdentity(
            arn=result.findtext(f"{NS}Arn") or "",
            principal_id=result.findtext(f"{NS}UserId") or "",
            signed_turn=proof.turn,
            signed_challenge=proof.challenge,
            audience=AUDIENCE,
            signed_at=dated,
        )

    def bootstrap(self, engine: Engine, proof: IdentityProof) -> Bootstrap:
        with transaction(engine) as conn:
            task = conn.execute(
                text("SELECT agentops.expected_runner_task(:session,:challenge)"),
                {"session": proof.turn, "challenge": proof.challenge},
            ).scalar_one()
        if not isinstance(task, str):
            raise HTTPException(409, "Runner binding unavailable.")
        if not re.fullmatch(
            rf"arn:aws:ecs:{re.escape(self.region)}:[0-9]{{12}}:task/[A-Za-z0-9_-]+/[0-9a-f]{{32}}",
            task,
        ):
            raise HTTPException(403, "Runner identity rejected.")
        try:
            verified = self.verify(proof, datetime.now(UTC))
        except (ValueError, httpx.HTTPError, ElementTree.ParseError):
            raise HTTPException(403, "Runner identity rejected.") from None
        expected = ExpectedTask(
            task, self.role_arn, self.role_id, proof.turn, proof.challenge
        )
        if not matches(expected, verified, datetime.now(UTC)):
            raise HTTPException(403, "Runner identity rejected.")
        token, nonce = token_urlsafe(32), token_urlsafe(32)
        with transaction(engine) as conn:
            accepted = conn.execute(
                text(
                    "SELECT agentops.claim_runner_task(:session,:challenge,:task,:token,:nonce)"
                ),
                {
                    "session": proof.turn,
                    "challenge": proof.challenge,
                    "task": task,
                    "token": hash_capability(token),
                    "nonce": hash_capability(nonce),
                },
            ).scalar_one()
        if not accepted:
            raise HTTPException(409, "Runner binding unavailable.")
        return Bootstrap(
            origin=self.origin, turn_id=proof.turn, token=token, nonce=nonce
        )
