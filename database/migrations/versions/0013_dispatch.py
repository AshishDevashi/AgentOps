"""Record dispatch intent and independently reviewed reconciliation."""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.tool_invocations ADD COLUMN lease_until timestamptz;
      ALTER TABLE agentops.execution_events DROP CONSTRAINT execution_events_kind_check;
      ALTER TABLE agentops.execution_events ADD CONSTRAINT execution_events_kind_check
        CHECK (kind IN ('execution.state','tool.decision','tool.dispatch','tool.reconciled',
          'approval.updated','execution.result'));
      ALTER TABLE agentops.tool_invocations ADD CONSTRAINT dispatch_requires_lease
        CHECK ((state='DISPATCHING')=(lease_until IS NOT NULL));
      CREATE INDEX invocation_dispatch_expiry ON agentops.tool_invocations(lease_until)
        WHERE state='DISPATCHING';
      GRANT UPDATE(dispatch_started_at,lease_until,outcome_redacted) ON agentops.tool_invocations TO agentops_gateway;
      CREATE FUNCTION agentops.protect_dispatch_transition() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog AS $state$
      BEGIN
        IF OLD.state<>NEW.state AND NOT (
          (OLD.state='PROPOSED' AND NEW.state IN ('AUTHORIZED','WAITING_APPROVAL','DENIED'))
          OR (OLD.state IN ('AUTHORIZED','WAITING_APPROVAL') AND NEW.state IN ('DENIED','DISPATCHING'))
          OR (OLD.state='DISPATCHING' AND NEW.state IN ('SUCCEEDED','FAILED','UNKNOWN'))
        ) THEN RAISE EXCEPTION 'Invalid dispatch transition' USING ERRCODE='55000';
        END IF;
        RETURN NEW;
      END
      $state$;
      REVOKE ALL ON FUNCTION agentops.protect_dispatch_transition() FROM PUBLIC;
      CREATE TRIGGER dispatch_state_transition BEFORE UPDATE ON agentops.tool_invocations
        FOR EACH ROW EXECUTE FUNCTION agentops.protect_dispatch_transition();
      CREATE TABLE agentops.invocation_reconciliations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        team_id uuid NOT NULL,
        invocation_id uuid NOT NULL UNIQUE,
        reviewer_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
        outcome text NOT NULL CHECK (outcome IN ('confirmed_succeeded','confirmed_failed')),
        evidence_redacted text NOT NULL CHECK (length(evidence_redacted) BETWEEN 1 AND 1000),
        FOREIGN KEY (team_id,invocation_id) REFERENCES agentops.tool_invocations(team_id,id) ON DELETE RESTRICT
      );
      ALTER TABLE agentops.invocation_reconciliations ENABLE ROW LEVEL SECURITY;
      ALTER TABLE agentops.invocation_reconciliations FORCE ROW LEVEL SECURITY;
      CREATE POLICY reconcile_migration ON agentops.invocation_reconciliations TO agentops_migration
        USING (true) WITH CHECK (true);
      CREATE POLICY reconcile_control ON agentops.invocation_reconciliations TO agentops_control
        USING (agentops.can_access_team(team_id)) WITH CHECK (agentops.can_access_team(team_id));
      CREATE TRIGGER invocation_reconciliation_immutable BEFORE UPDATE OR DELETE ON agentops.invocation_reconciliations
        FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
      GRANT SELECT ON agentops.invocation_reconciliations TO agentops_control;

      CREATE FUNCTION agentops.lock_dispatch_configuration(target uuid, tool uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lock$
      BEGIN
        PERFORM 1 FROM agentops.executions e
          JOIN agentops.agent_versions v ON v.id=e.agent_version_id AND v.team_id=e.team_id
          JOIN agentops.agents a ON a.id=v.agent_id AND a.team_id=e.team_id
          JOIN agentops.identity_profiles p ON p.id=e.identity_profile_id AND p.team_id=e.team_id
          JOIN agentops.environments env ON env.id=e.environment_id
          JOIN agentops.policies policy ON policy.id=v.policy_id AND policy.team_id=e.team_id
          JOIN agentops.tool_versions tv ON tv.id=tool JOIN agentops.tools t ON t.id=tv.tool_id
          JOIN agentops.users u ON u.id=e.requester_id
          JOIN agentops.memberships m ON m.user_id=u.id AND m.team_id=e.team_id AND m.role='operator'
        WHERE e.id=target AND e.team_id=agentops.scoped_team()
        FOR SHARE OF a,p,env,policy,t,u,m;
        RETURN FOUND;
      END
      $lock$;

      CREATE FUNCTION agentops.expired_dispatches()
      RETURNS TABLE(team_id uuid,execution_id uuid,ordinal integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $expired$
        SELECT i.team_id,i.execution_id,i.ordinal FROM agentops.tool_invocations i
        WHERE i.state='DISPATCHING' AND i.lease_until<=statement_timestamp()
        ORDER BY i.lease_until,i.id LIMIT 20
      $expired$;
      REVOKE ALL ON FUNCTION agentops.lock_dispatch_configuration(uuid,uuid),agentops.expired_dispatches() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.lock_dispatch_configuration(uuid,uuid),agentops.expired_dispatches()
        TO agentops_gateway;

      CREATE FUNCTION agentops.reconcile_invocation(
        target_execution uuid, target_invocation uuid, resolution text, evidence text
      ) RETURNS uuid
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $reconcile$
      DECLARE
        actor uuid := agentops.scoped_actor();
        team uuid := agentops.scoped_team();
        recorded uuid;
      BEGIN
        IF NOT EXISTS (
          SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
          WHERE m.team_id=team AND m.user_id=actor AND m.role='admin' AND m.active AND u.active
        ) THEN RAISE EXCEPTION 'Reconciliation is unauthorized' USING ERRCODE='42501'; END IF;
        PERFORM 1 FROM agentops.executions WHERE id=target_execution AND team_id=team FOR UPDATE;
        IF NOT FOUND THEN RETURN NULL; END IF;
        PERFORM 1 FROM agentops.tool_invocations WHERE id=target_invocation AND execution_id=target_execution
          AND team_id=team AND state='UNKNOWN' FOR UPDATE;
        IF NOT FOUND THEN RETURN NULL; END IF;
        INSERT INTO agentops.invocation_reconciliations(team_id,invocation_id,reviewer_id,outcome,evidence_redacted)
          VALUES (team,target_invocation,actor,resolution,evidence)
          ON CONFLICT (invocation_id) DO NOTHING RETURNING id INTO recorded;
        RETURN recorded;
      END
      $reconcile$;
      REVOKE ALL ON FUNCTION agentops.reconcile_invocation(uuid,uuid,text,text) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.reconcile_invocation(uuid,uuid,text,text) TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.reconcile_invocation(uuid,uuid,text,text),
        agentops.expired_dispatches(),agentops.lock_dispatch_configuration(uuid,uuid);
      DROP TABLE agentops.invocation_reconciliations;
      DROP INDEX agentops.invocation_dispatch_expiry;
      DROP TRIGGER dispatch_state_transition ON agentops.tool_invocations;
      DROP FUNCTION agentops.protect_dispatch_transition();
      REVOKE UPDATE(dispatch_started_at,lease_until,outcome_redacted) ON agentops.tool_invocations FROM agentops_gateway;
      ALTER TABLE agentops.tool_invocations DROP CONSTRAINT dispatch_requires_lease,DROP COLUMN lease_until;
      ALTER TABLE agentops.execution_events DROP CONSTRAINT execution_events_kind_check;
      ALTER TABLE agentops.execution_events ADD CONSTRAINT execution_events_kind_check
        CHECK (kind IN ('execution.state','tool.decision','approval.updated','execution.result')) NOT VALID;
    """)
