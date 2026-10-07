"""Bind an ECS task identity to one runner session before issuing a capability."""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.runtime_sessions
        ADD COLUMN bootstrap_task text,
        ADD COLUMN bootstrap_challenge uuid,
        ADD COLUMN bootstrap_consumed boolean NOT NULL DEFAULT false,
        ADD CONSTRAINT runtime_bootstrap_binding CHECK (
          (bootstrap_task IS NULL) = (bootstrap_challenge IS NULL)
          AND (NOT bootstrap_consumed OR bootstrap_task IS NOT NULL)
        );
      GRANT UPDATE (bootstrap_task, bootstrap_challenge) ON agentops.runtime_sessions TO agentops_worker;

      CREATE FUNCTION agentops.expected_runner_task(session_id uuid, challenge uuid)
      RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $expected$
        SELECT s.bootstrap_task FROM agentops.runtime_sessions s
        JOIN agentops.executions e ON (e.team_id,e.id)=(s.team_id,s.execution_id)
        WHERE s.id=session_id AND s.bootstrap_challenge=challenge AND NOT s.bootstrap_consumed
          AND s.revoked_at IS NULL AND s.expires_at>statement_timestamp()
          AND e.state='RUNNING' AND e.deadline_at>statement_timestamp()
      $expected$;

      CREATE FUNCTION agentops.claim_runner_task(session_id uuid, challenge uuid, task_arn text,
                                                  new_capability bytea, new_nonce bytea)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $claim$
      BEGIN
        PERFORM 1 FROM agentops.executions e
        JOIN agentops.runtime_sessions s ON (e.team_id,e.id)=(s.team_id,s.execution_id)
        WHERE s.id=session_id AND e.state='RUNNING' AND e.deadline_at>clock_timestamp()
        FOR UPDATE OF e;
        IF NOT FOUND THEN RETURN false; END IF;
        UPDATE agentops.runtime_sessions s SET bootstrap_consumed=true, token_hash=new_capability, nonce_hash=new_nonce
        WHERE s.id=session_id AND s.bootstrap_challenge=challenge AND s.bootstrap_task=task_arn
          AND NOT s.bootstrap_consumed AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp();
        RETURN FOUND;
      END
      $claim$;
      REVOKE ALL ON FUNCTION agentops.expected_runner_task(uuid,uuid),
        agentops.claim_runner_task(uuid,uuid,text,bytea,bytea) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.expected_runner_task(uuid,uuid),
        agentops.claim_runner_task(uuid,uuid,text,bytea,bytea) TO agentops_gateway;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.claim_runner_task(uuid,uuid,text,bytea,bytea);
      DROP FUNCTION agentops.expected_runner_task(uuid,uuid);
      ALTER TABLE agentops.runtime_sessions DROP CONSTRAINT runtime_bootstrap_binding,
        DROP COLUMN bootstrap_consumed, DROP COLUMN bootstrap_challenge, DROP COLUMN bootstrap_task;
    """)
