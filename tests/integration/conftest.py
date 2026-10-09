from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from secrets import token_urlsafe
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine
from sqlalchemy.engine import URL

from database.connection import postgres_engine
from scripts.local_compose import ROOT, LocalCompose

ROLES = (
    "migration",
    "control",
    "worker",
    "gateway",
    "audit_writer",
    "audit_reader",
    "archive",
)


@dataclass(frozen=True)
class Database:
    engines: dict[str, Engine]
    compose: LocalCompose
    migrated_from_empty: bool
    round_trip: bool


@contextmanager
def database_project() -> Iterator[Database]:
    compose = LocalCompose(
        project=f"agentops-db-{uuid4().hex}", port="0", postgres_access=True
    )
    compose.argv.extend(["--file", str(ROOT / "infrastructure/local/opa-access.yaml")])
    compose.env["AGENTOPS_POSTGRES_PORT"] = "0"
    engines: dict[str, Engine] = {}
    try:
        compose.run(
            "up", "-d", "--wait", "--wait-timeout", "90", "postgres", timeout=120
        )
        host, _, port = (
            compose.run("port", "postgres", "5432", capture=True)
            .stdout.strip()
            .partition(":")
        )
        assert host == "127.0.0.1" and 0 < int(port) <= 65535
        with psycopg.connect(
            host=host,
            port=int(port),
            dbname="agentops",
            user="postgres",
            password="local-postgres-only",
            connect_timeout=5,
        ) as admin:
            admin.execute((ROOT / "database/roles.sql").read_text(), prepare=False)
            for role in ROLES:
                username = f"agentops_{role}"
                password = token_urlsafe(32)
                admin.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(username), sql.Literal(password)
                    )
                )
                url = URL.create(
                    "postgresql+psycopg",
                    username,
                    password,
                    host,
                    int(port),
                    "agentops",
                )
                engines[role] = postgres_engine(
                    url.render_as_string(hide_password=False), pool_size=2
                )
        cfg = Config(str(ROOT / "alembic.ini"))
        command_args = ("head", "base", "head")
        migration = engines["migration"]
        with migration.connect() as conn:
            assert (
                conn.exec_driver_sql("SELECT to_regnamespace('agentops')").scalar_one()
                is None
            )
        for target in command_args:
            with migration.connect() as conn:
                cfg.attributes["connection"] = conn
                if target == "base":
                    command.downgrade(cfg, target)
                    assert (
                        conn.exec_driver_sql(
                            "SELECT to_regnamespace('agentops')"
                        ).scalar_one()
                        is None
                    )
                else:
                    command.upgrade(cfg, target)
                    assert (
                        conn.exec_driver_sql(
                            "SELECT to_regnamespace('agentops')"
                        ).scalar_one()
                        is not None
                    )
        yield Database(engines, compose, migrated_from_empty=True, round_trip=True)
    finally:
        for engine in engines.values():
            engine.dispose()
        compose.run("down", "--volumes")


@pytest.fixture(scope="session")
def database() -> Iterator[Database]:
    with database_project() as project:
        yield project
