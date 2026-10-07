"""Application PostgreSQL connection and transaction context."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url

from database.telemetry import attach


def postgres_engine(dsn: str, *, pool_size: int = 5, max_overflow: int = 0) -> Engine:
    url = make_url(dsn)
    if url.drivername != "postgresql+psycopg" or url.database != "agentops":
        raise ValueError("Expected a psycopg PostgreSQL URL for the AgentOps database.")
    if os.environ.get("AGENTOPS_ENVIRONMENT", "local") != "local" and (
        url.query.get("sslmode") != "verify-full"
        or url.query.get("sslrootcert") != "/etc/agentops/rds-ca.pem"
    ):
        raise ValueError(
            "Cloud PostgreSQL requires hostname verification using the pinned RDS CA."
        )
    engine = create_engine(
        url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        pool_timeout=5,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "options": "-c timezone=UTC -c statement_timeout=10000 -c idle_in_transaction_session_timeout=15000",
        },
    )
    attach(engine)
    return engine


def set_scope(
    connection: Connection, *, team_id: UUID | None = None, actor_id: UUID | None = None
) -> None:
    if not connection.in_transaction():
        raise RuntimeError("AgentOps database scope requires an explicit transaction.")
    connection.execute(
        text(
            "SELECT set_config('agentops.team_id', :team, true), "
            "set_config('agentops.actor_id', :actor, true)"
        ),
        {
            "team": str(team_id) if team_id else "",
            "actor": str(actor_id) if actor_id else "",
        },
    )


@contextmanager
def transaction(
    engine: Engine, *, team_id: UUID | None = None, actor_id: UUID | None = None
) -> Iterator[Connection]:
    with engine.begin() as connection:
        set_scope(connection, team_id=team_id, actor_id=actor_id)
        yield connection
