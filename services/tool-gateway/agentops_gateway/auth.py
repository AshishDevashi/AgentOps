"""Validate opaque runner credentials against authoritative PostgreSQL state."""

from typing import Annotated
from uuid import UUID

from fastapi import Header, HTTPException
from sqlalchemy import Connection, RowMapping, text

from database.connection import set_scope
from database.runtime import hash_capability

Authorization = Annotated[str | None, Header(max_length=160)]


def denied() -> HTTPException:
    return HTTPException(401, "Runner capability is unavailable.")


def capability(authorization: str | None) -> bytes:
    prefix, _, token = (authorization or "").partition(" ")
    if prefix != "Bearer" or not 32 <= len(token) <= 128 or not token.isascii():
        raise denied()
    return hash_capability(token)


def authorize(conn: Connection, turn_id: UUID, hashed: bytes) -> RowMapping:
    record = (
        conn.execute(
            text(
                "SELECT id,team_id,execution_id,turn,expires_at FROM agentops.runner_session(:id,:hash)"
            ),
            {"id": turn_id, "hash": hashed},
        )
        .mappings()
        .one_or_none()
    )
    if record is None:
        raise denied()
    set_scope(conn, team_id=record["team_id"])
    return record
