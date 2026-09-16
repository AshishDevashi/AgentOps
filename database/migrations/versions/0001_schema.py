"""Create the AgentOps relational baseline."""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    for name in ("0001_schema.sql", "0001_access.sql"):
        source = Path(__file__).with_name(name).read_text(encoding="utf-8")
        connection.execution_options(no_parameters=True).exec_driver_sql(source)


def downgrade() -> None:
    op.execute("DROP SCHEMA agentops CASCADE")
