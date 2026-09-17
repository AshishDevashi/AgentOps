"""Add the OIDC login state and browser session store."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE agentops.oidc_attempts (
            state_hash agentops.digest PRIMARY KEY,
            expires_at timestamptz NOT NULL
        );
        CREATE INDEX oidc_attempts_expiry ON agentops.oidc_attempts (expires_at);
        CREATE TABLE agentops.web_sessions (
            token_hash agentops.digest PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
            expires_at timestamptz NOT NULL
        );
        CREATE INDEX web_sessions_user ON agentops.web_sessions (user_id);
        CREATE INDEX web_sessions_expiry ON agentops.web_sessions (expires_at);
        GRANT SELECT, INSERT, DELETE ON agentops.oidc_attempts, agentops.web_sessions TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE agentops.web_sessions, agentops.oidc_attempts")
