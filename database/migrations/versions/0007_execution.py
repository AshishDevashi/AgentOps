"""Add scoped execution lookup and serialized admission control."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE TABLE agentops.request_windows (
        team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
        actor_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
        minute timestamptz NOT NULL,
        count integer NOT NULL CHECK (count BETWEEN 1 AND 60),
        PRIMARY KEY (team_id, actor_id, minute)
      );
      CREATE INDEX request_windows_actor ON agentops.request_windows (actor_id);
      ALTER TABLE agentops.request_windows ENABLE ROW LEVEL SECURITY;
      ALTER TABLE agentops.request_windows FORCE ROW LEVEL SECURITY;
      CREATE POLICY request_window_migration ON agentops.request_windows
        TO agentops_migration USING (true) WITH CHECK (true);

      CREATE FUNCTION agentops.consume_request_quota(target uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $quota$
      DECLARE
        actor uuid := agentops.scoped_actor();
        current_minute timestamptz := date_trunc('minute', statement_timestamp());
      BEGIN
        IF target IS DISTINCT FROM agentops.scoped_team() OR NOT agentops.is_active_member(target) THEN
          RETURN false;
        END IF;
        DELETE FROM agentops.request_windows
          WHERE team_id=target AND actor_id=actor AND minute<current_minute;
        INSERT INTO agentops.request_windows(team_id,actor_id,minute,count)
          VALUES (target,actor,current_minute,1)
          ON CONFLICT (team_id,actor_id,minute) DO UPDATE SET count=request_windows.count+1
          WHERE request_windows.count<60;
        RETURN FOUND;
      END
      $quota$;
      REVOKE ALL ON FUNCTION agentops.consume_request_quota(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.consume_request_quota(uuid) TO agentops_control;

      CREATE FUNCTION agentops.locate_execution(resource uuid) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lookup$
        SELECT e.team_id FROM agentops.executions e WHERE e.id=resource AND agentops.is_active_member(e.team_id)
      $lookup$;
      CREATE FUNCTION agentops.execution_capacity(target uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $admission$
      BEGIN
        IF target IS DISTINCT FROM agentops.scoped_team() OR NOT EXISTS (
          SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
          WHERE m.team_id=target AND m.user_id=agentops.scoped_actor()
            AND m.role='operator' AND m.active AND u.active
        ) THEN
          RAISE EXCEPTION 'Execution admission denied' USING ERRCODE='42501';
        END IF;
        PERFORM pg_advisory_xact_lock(1840621);
        RETURN (
          SELECT count(*)<50 AND count(*) FILTER (WHERE team_id=target)<5
          FROM agentops.executions WHERE state IN ('QUEUED','RUNNING','WAITING_APPROVAL','CANCELLING','NEEDS_RECONCILIATION')
        ) AND (
          SELECT count(*)<10 FROM agentops.executions
          WHERE team_id=target AND created_at>statement_timestamp()-interval '1 minute'
        );
      END
      $admission$;
      REVOKE ALL ON FUNCTION agentops.locate_execution(uuid),agentops.execution_capacity(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.locate_execution(uuid),agentops.execution_capacity(uuid) TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.locate_execution(uuid),agentops.execution_capacity(uuid),
        agentops.consume_request_quota(uuid);
      DROP TABLE agentops.request_windows;
    """)
