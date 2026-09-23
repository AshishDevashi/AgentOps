"""Bind runtime capabilities to execution turns and one-time results."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.runtime_sessions ADD COLUMN nonce_hash agentops.digest,
        ADD CONSTRAINT runtime_session_team_id UNIQUE (team_id,id);
      CREATE UNIQUE INDEX one_active_runtime_session ON agentops.runtime_sessions(execution_id)
        WHERE revoked_at IS NULL AND nonce_hash IS NOT NULL;
      CREATE TABLE agentops.turn_results (
        session_id uuid PRIMARY KEY,
        team_id uuid NOT NULL,
        execution_id uuid NOT NULL,
        turn integer NOT NULL CHECK (turn BETWEEN 1 AND 12),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        safe_result agentops.json_object NOT NULL,
        FOREIGN KEY (team_id,session_id) REFERENCES agentops.runtime_sessions(team_id,id) ON DELETE RESTRICT,
        FOREIGN KEY (team_id,execution_id) REFERENCES agentops.executions(team_id,id) ON DELETE RESTRICT,
        UNIQUE (execution_id,turn)
      );
      CREATE INDEX turn_results_execution ON agentops.turn_results(team_id,execution_id);
      ALTER TABLE agentops.turn_results ENABLE ROW LEVEL SECURITY;
      ALTER TABLE agentops.turn_results FORCE ROW LEVEL SECURITY;
      CREATE POLICY turn_result_migration ON agentops.turn_results TO agentops_migration USING (true) WITH CHECK (true);
      CREATE POLICY turn_result_worker ON agentops.turn_results FOR SELECT TO agentops_worker
        USING (team_id=agentops.scoped_team());
      GRANT SELECT ON agentops.turn_results TO agentops_worker;

      CREATE FUNCTION agentops.runner_session(turn_id uuid, capability bytea)
      RETURNS SETOF agentops.runtime_sessions
      LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $session$
        SELECT s.* FROM agentops.runtime_sessions s
        JOIN agentops.executions e ON e.id=s.execution_id AND e.team_id=s.team_id
        WHERE s.id=turn_id AND s.token_hash=capability
          AND s.audience='agentops.runner.v1' AND s.nonce_hash IS NOT NULL
          AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()
          AND e.deadline_at>clock_timestamp() AND e.state='RUNNING'
      $session$;

      CREATE FUNCTION agentops.commit_turn(
        turn_id uuid, capability bytea, nonce bytea, output jsonb
      ) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $result$
      DECLARE
        item agentops.runtime_sessions;
      BEGIN
        SELECT * INTO item FROM agentops.runner_session(turn_id,capability);
        IF NOT FOUND OR item.nonce_hash<>nonce THEN RETURN false; END IF;
        PERFORM 1 FROM agentops.executions WHERE id=item.execution_id AND team_id=item.team_id
          AND state='RUNNING' AND deadline_at>clock_timestamp() FOR UPDATE;
        IF NOT FOUND THEN RETURN false; END IF;
        UPDATE agentops.runtime_sessions SET revoked_at=clock_timestamp()
          WHERE id=item.id AND nonce_hash=nonce AND revoked_at IS NULL AND expires_at>clock_timestamp();
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO agentops.turn_results(session_id,team_id,execution_id,turn,safe_result)
          VALUES (item.id,item.team_id,item.execution_id,item.turn,output)
          ON CONFLICT (execution_id,turn) DO NOTHING;
        RETURN FOUND;
      END
      $result$;

      REVOKE ALL ON FUNCTION agentops.runner_session(uuid,bytea),
        agentops.commit_turn(uuid,bytea,bytea,jsonb) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.runner_session(uuid,bytea),
        agentops.commit_turn(uuid,bytea,bytea,jsonb) TO agentops_gateway;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.commit_turn(uuid,bytea,bytea,jsonb);
      DROP FUNCTION agentops.runner_session(uuid,bytea);
      DROP TABLE agentops.turn_results;
      DROP INDEX agentops.one_active_runtime_session;
      ALTER TABLE agentops.runtime_sessions DROP CONSTRAINT runtime_session_team_id, DROP COLUMN nonce_hash;
    """)
