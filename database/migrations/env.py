"""Run checked-in migrations using the dedicated migration connection."""

import os

from alembic import context
from sqlalchemy import Connection

from database.connection import postgres_engine


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, version_table="agentops_alembic_version")
    with context.begin_transaction():
        if (
            connection.exec_driver_sql("SELECT current_user").scalar_one()
            != "agentops_migration"
        ):
            raise RuntimeError(
                "Migrations require the dedicated AgentOps migration role."
            )
        context.run_migrations()


def run() -> None:
    if context.is_offline_mode():
        raise RuntimeError(
            "AgentOps migrations require an online PostgreSQL connection."
        )
    config = context.config
    supplied = config.attributes.get("connection")
    if isinstance(supplied, Connection):
        migrate(supplied)
        return
    engine = postgres_engine(os.environ["AGENTOPS_MIGRATION_DSN"])
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()


run()
