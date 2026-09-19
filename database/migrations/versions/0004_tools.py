"""Install the fixed v1 tool catalog."""

from pathlib import Path

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    body = Path(__file__).with_name("0004_tool_catalog.sql").read_text(encoding="utf-8")
    op.get_bind().execution_options(no_parameters=True).exec_driver_sql(body)


def downgrade() -> None:
    """Preserve the immutable catalog rows and any references on downgrade."""
