"""Keep tool proposal arguments private and protect invocation bindings."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE TABLE agentops.turn_tool_proposals (
        team_id uuid NOT NULL,
        execution_id uuid NOT NULL,
        ordinal integer NOT NULL CHECK (ordinal BETWEEN 1 AND 12),
        ciphertext bytea NOT NULL CHECK (octet_length(ciphertext) BETWEEN 29 AND 16412),
        PRIMARY KEY (execution_id,ordinal),
        FOREIGN KEY (team_id,execution_id) REFERENCES agentops.executions(team_id,id) ON DELETE RESTRICT,
        FOREIGN KEY (execution_id,ordinal) REFERENCES agentops.turn_results(execution_id,turn) ON DELETE RESTRICT
      );
      ALTER TABLE agentops.turn_tool_proposals ENABLE ROW LEVEL SECURITY;
      ALTER TABLE agentops.turn_tool_proposals FORCE ROW LEVEL SECURITY;
      CREATE POLICY proposal_migration ON agentops.turn_tool_proposals
        TO agentops_migration USING (true) WITH CHECK (true);
      CREATE POLICY proposal_gateway ON agentops.turn_tool_proposals
        TO agentops_gateway USING (team_id=agentops.scoped_team())
        WITH CHECK (team_id=agentops.scoped_team());
      GRANT SELECT,INSERT ON agentops.turn_tool_proposals TO agentops_gateway;
      GRANT SELECT,INSERT ON agentops.tool_invocations,agentops.execution_steps TO agentops_gateway;
      GRANT SELECT,INSERT ON agentops.execution_events TO agentops_gateway;

      CREATE FUNCTION agentops.lock_gateway_execution(target uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $body$
      BEGIN
        PERFORM 1 FROM agentops.executions
        WHERE id=target AND team_id=agentops.scoped_team() FOR UPDATE;
        RETURN FOUND;
      END
      $body$;
      REVOKE ALL ON FUNCTION agentops.lock_gateway_execution(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.lock_gateway_execution(uuid) TO agentops_gateway;

      CREATE FUNCTION agentops.protect_invocation_binding() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog AS $binding$
      BEGIN
        IF ROW(OLD.id,OLD.team_id,OLD.execution_id,OLD.tool_version_id,OLD.ordinal,
               OLD.args_redacted,OLD.args_ciphertext,OLD.digest,OLD.created_at)
          IS DISTINCT FROM ROW(NEW.id,NEW.team_id,NEW.execution_id,NEW.tool_version_id,NEW.ordinal,
                               NEW.args_redacted,NEW.args_ciphertext,NEW.digest,NEW.created_at)
        THEN RAISE EXCEPTION 'Invocation binding is immutable' USING ERRCODE='55000';
        END IF;
        RETURN NEW;
      END
      $binding$;
      REVOKE ALL ON FUNCTION agentops.protect_invocation_binding() FROM PUBLIC;
      CREATE TRIGGER immutable_invocation_binding BEFORE UPDATE ON agentops.tool_invocations
        FOR EACH ROW EXECUTE FUNCTION agentops.protect_invocation_binding();
    """)


def downgrade() -> None:
    op.execute("""
      DROP TRIGGER immutable_invocation_binding ON agentops.tool_invocations;
      DROP FUNCTION agentops.protect_invocation_binding(),agentops.lock_gateway_execution(uuid);
      REVOKE SELECT,INSERT ON agentops.execution_events,agentops.execution_steps,
        agentops.tool_invocations FROM agentops_gateway;
      DROP TABLE agentops.turn_tool_proposals;
    """)
