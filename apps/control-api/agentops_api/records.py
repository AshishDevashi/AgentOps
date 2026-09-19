"""Database-backed idempotency and signed keyset pagination."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
from typing import Annotated, Any
from uuid import UUID

import rfc8785
from fastapi import Header
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, text

from agentops_api.oidc import Settings, base64url
from agentops_api.problems import Problem

IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]
IfMatch = Annotated[str, Header(alias="If-Match", max_length=14)]


def revision_header(value: str) -> int:
    value = (
        value.removeprefix('"').removesuffix('"')
        if value.startswith('"') and value.endswith('"')
        else value
    )
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) <= 2147483647:
        raise Problem(422, "invalid_revision", "If-Match requires a positive revision.")
    return int(value)


@dataclass(frozen=True)
class Mutation:
    team: UUID
    actor: UUID
    route: str
    key: UUID
    digest: bytes

    @classmethod
    def for_request(
        cls, team: UUID, actor: UUID, route: str, key: UUID, payload: Mapping[str, Any]
    ) -> "Mutation":
        return cls(
            team, actor, route, key, sha256(rfc8785.dumps(dict(payload))).digest()
        )

    def _params(self) -> dict[str, object]:
        return {
            "team": self.team,
            "actor": self.actor,
            "route": self.route,
            "key": self.key,
        }

    def previous(self, conn: Connection) -> object | None:
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock,0))"),
            {"lock": f"{self.team}:{self.actor}:{self.route}:{self.key}"},
        )
        params = self._params()
        lookup = "team_id=:team AND actor_id=:actor AND route=:route AND key=:key"
        conn.execute(
            text(
                f"DELETE FROM agentops.idempotency_keys WHERE {lookup} AND expires_at<=statement_timestamp()"
            ),
            params,
        )
        row = conn.execute(
            text(
                f"SELECT request_digest,response_body FROM agentops.idempotency_keys WHERE {lookup}"
            ),
            params,
        ).one_or_none()
        if row is None:
            return None
        if bytes(row.request_digest) != self.digest or row.response_body is None:
            raise Problem(
                409,
                "idempotency_conflict",
                "This idempotency key has a different request.",
            )
        response: object = row.response_body
        return response

    def save(self, conn: Connection, response_ref: UUID, response: BaseModel) -> None:
        conn.execute(
            text(
                "INSERT INTO agentops.idempotency_keys"
                "(team_id,actor_id,route,key,request_digest,response_ref,response_body,expires_at) "
                "VALUES (:team,:actor,:route,:key,:digest,:ref,CAST(:body AS jsonb),statement_timestamp()+interval '24 hours')"
            ),
            {
                **self._params(),
                "digest": self.digest,
                "ref": response_ref,
                "body": response.model_dump_json(by_alias=True),
            },
        )


class Cursor(BaseModel):
    created_at: datetime
    id: UUID

    def encode(self, settings: Settings, scope: str) -> str:
        payload = base64url(self.model_dump_json().encode())
        return f"{payload}.{settings.bind('cursor', f'{scope}:{payload}')}"

    @classmethod
    def decode(
        cls, value: str | None, settings: Settings, scope: str
    ) -> "Cursor | None":
        if value is None:
            return None
        from base64 import urlsafe_b64decode

        payload, _, signature = value.partition(".")
        if not signature.isascii() or not compare_digest(
            signature, settings.bind("cursor", f"{scope}:{payload}")
        ):
            raise Problem(422, "invalid_cursor", "Invalid page cursor.")
        try:
            content = urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
            return cls.model_validate_json(content)
        except (ValueError, ValidationError, json.JSONDecodeError):
            raise Problem(422, "invalid_cursor", "Invalid page cursor.") from None
