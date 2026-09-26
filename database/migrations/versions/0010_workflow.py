"""Track the running budget's start independently of status updates."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.executions ADD COLUMN started_at timestamptz;
      GRANT UPDATE (started_at) ON agentops.executions TO agentops_worker;

      CREATE OR REPLACE FUNCTION agentops.runner_session(turn_id uuid, capability bytea)
      RETURNS SETOF agentops.runtime_sessions
      LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $session$
        SELECT s.* FROM agentops.runtime_sessions s
        JOIN agentops.executions e ON e.id=s.execution_id AND e.team_id=s.team_id
        JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id
        JOIN agentops.agents a ON a.id=v.agent_id AND a.team_id=e.team_id
        JOIN agentops.identity_profiles i ON i.id=e.identity_profile_id AND i.team_id=e.team_id
        JOIN agentops.environments env ON env.id=e.environment_id
        JOIN agentops.policies p ON p.id=v.policy_id AND p.team_id=e.team_id
        WHERE s.id=turn_id AND s.token_hash=capability
          AND s.audience='agentops.runner.v1' AND s.nonce_hash IS NOT NULL
          AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()
          AND e.deadline_at>clock_timestamp() AND e.state='RUNNING'
          AND (e.started_at IS NULL OR e.started_at+make_interval(secs=>(e.limits->>'maxActiveSeconds')::int)>clock_timestamp())
          AND a.enabled AND i.enabled AND env.enabled
          AND e.policy_epoch=p.epoch AND e.policy_version_id=p.active_version_id
          AND EXISTS (
            SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
            WHERE m.team_id=e.team_id AND m.user_id=e.requester_id AND m.role='operator' AND m.active AND u.active
          )
      $session$;
    """)


def downgrade() -> None:
    op.execute("""
      CREATE OR REPLACE FUNCTION agentops.runner_session(turn_id uuid, capability bytea)
      RETURNS SETOF agentops.runtime_sessions
      LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $session$
        SELECT s.* FROM agentops.runtime_sessions s
        JOIN agentops.executions e ON e.id=s.execution_id AND e.team_id=s.team_id
        WHERE s.id=turn_id AND s.token_hash=capability
          AND s.audience='agentops.runner.v1' AND s.nonce_hash IS NOT NULL
          AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()
          AND e.deadline_at>clock_timestamp() AND e.state='RUNNING'
      $session$;
      ALTER TABLE agentops.executions DROP COLUMN started_at;
    """)
