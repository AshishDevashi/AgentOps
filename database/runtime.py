"""Issue short-lived runner credentials through the worker database role."""

from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import Engine, text

from database.connection import transaction

AUDIENCE = "agentops.runner.v1"


def hash_capability(value: str) -> bytes:
    return sha256(value.encode()).digest()


@dataclass(frozen=True)
class Capability:
    id: UUID
    token: str = field(repr=False)
    nonce: str = field(repr=False)
    team: UUID | None = None


def issue(
    engine: Engine, team: UUID, execution: UUID, turn: int, *, lifetime: int = 45
) -> Capability:
    if not 1 <= lifetime <= 120 or not 1 <= turn <= 12:
        raise ValueError("Invalid runner capability lifetime or turn.")
    token, nonce = token_urlsafe(32), token_urlsafe(32)
    with transaction(engine, team_id=team) as conn:
        row = conn.execute(
            text(
                "SELECT deadline_at>clock_timestamp() AS current,state FROM agentops.executions "
                "WHERE id=:id AND team_id=:team FOR UPDATE"
            ),
            {"id": execution, "team": team},
        ).one_or_none()
        if row is None or row.state != "RUNNING" or not row.current:
            raise ValueError("Execution is unavailable for a runner turn.")
        conn.execute(
            text(
                "UPDATE agentops.runtime_sessions SET revoked_at=clock_timestamp() "
                "WHERE execution_id=:id AND revoked_at IS NULL AND expires_at<=clock_timestamp()"
            ),
            {"id": execution},
        )
        if (
            conn.execute(
                text(
                    "SELECT 1 FROM agentops.turn_results WHERE execution_id=:id AND turn=:turn"
                ),
                {"id": execution, "turn": turn},
            ).first()
            or conn.execute(
                text(
                    "SELECT 1 FROM agentops.runtime_sessions WHERE execution_id=:id AND revoked_at IS NULL "
                    "AND nonce_hash IS NOT NULL"
                ),
                {"id": execution},
            ).first()
        ):
            raise ValueError("A runner turn is already active or completed.")
        identifier = conn.execute(
            text(
                "INSERT INTO agentops.runtime_sessions(team_id,execution_id,turn,token_hash,nonce_hash,audience,expires_at) "
                "SELECT :team,id,:turn,:hash,:nonce,:audience,"
                "least(deadline_at,clock_timestamp()+make_interval(secs=>:lifetime)) "
                "FROM agentops.executions WHERE id=:execution RETURNING id"
            ),
            {
                "team": team,
                "turn": turn,
                "execution": execution,
                "hash": hash_capability(token),
                "nonce": hash_capability(nonce),
                "audience": AUDIENCE,
                "lifetime": lifetime,
            },
        ).scalar_one()
    if not isinstance(identifier, UUID):
        raise RuntimeError("Runtime session identifier was invalid.")
    return Capability(identifier, token, nonce, team)


def revoke(engine: Engine, team: UUID, capability: UUID) -> None:
    with transaction(engine, team_id=team) as conn:
        conn.execute(
            text(
                "UPDATE agentops.runtime_sessions SET revoked_at=clock_timestamp() "
                "WHERE id=:id AND revoked_at IS NULL"
            ),
            {"id": capability},
        )
