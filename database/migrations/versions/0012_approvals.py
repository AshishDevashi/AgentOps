"""Enable durable independent approvals and separate wait time from active time."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

RUNNER = """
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
      AND (e.started_at IS NULL OR e.started_at+make_interval(
        secs=>(e.limits->>'maxActiveSeconds')::int {wait})>clock_timestamp())
      AND a.enabled AND i.enabled AND env.enabled
      AND e.policy_epoch=p.epoch AND e.policy_version_id=p.active_version_id
      AND EXISTS (
        SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
        WHERE m.team_id=e.team_id AND m.user_id=e.requester_id AND m.role='operator' AND m.active AND u.active
      )
  $session$;
"""


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.executions ADD COLUMN waiting_since timestamptz,
        ADD COLUMN approval_wait_seconds double precision NOT NULL DEFAULT 0
          CHECK (approval_wait_seconds>=0);
      GRANT UPDATE(state,revision,updated_at,waiting_since,approval_wait_seconds)
        ON agentops.executions TO agentops_gateway;
      GRANT SELECT ON agentops.approval_requests,agentops.approval_decisions
        TO agentops_gateway,agentops_control;
      GRANT SELECT(id,team_id,execution_id,tool_version_id,ordinal,args_redacted,digest,state,revision)
        ON agentops.tool_invocations TO agentops_control;
      GRANT INSERT ON agentops.approval_requests TO agentops_gateway;
      GRANT INSERT ON agentops.approval_decisions TO agentops_control;
      GRANT UPDATE(state,revision,updated_at) ON agentops.approval_requests
        TO agentops_gateway,agentops_control;
      GRANT UPDATE(state,revision,updated_at) ON agentops.tool_invocations TO agentops_gateway;

      CREATE FUNCTION agentops.locate_approval(resource uuid) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lookup$
        SELECT a.team_id FROM agentops.approval_requests a
        WHERE a.id=resource AND agentops.is_active_member(a.team_id)
      $lookup$;
      CREATE FUNCTION agentops.is_live_operator(team uuid, requester uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $operator$
        SELECT agentops.can_access_team(team) AND EXISTS (
          SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
          WHERE m.team_id=team AND m.user_id=requester AND m.role='operator' AND m.active AND u.active
        )
      $operator$;
      CREATE FUNCTION agentops.lock_approval_invocation(target uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lock$
      BEGIN
        IF NOT agentops.can_access_team(agentops.scoped_team()) THEN RETURN false; END IF;
        PERFORM 1 FROM agentops.tool_invocations
          WHERE id=target AND team_id=agentops.scoped_team() FOR UPDATE;
        RETURN FOUND;
      END
      $lock$;
      REVOKE ALL ON FUNCTION agentops.locate_approval(uuid),agentops.is_live_operator(uuid,uuid),
        agentops.lock_approval_invocation(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.locate_approval(uuid),agentops.is_live_operator(uuid,uuid),
        agentops.lock_approval_invocation(uuid) TO agentops_control;

      CREATE FUNCTION agentops.invalidate_cancelled_approvals(target uuid) RETURNS SETOF uuid
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $cancel$
        UPDATE agentops.approval_requests a SET state='INVALIDATED',
          revision=a.revision+1,updated_at=clock_timestamp()
        FROM agentops.tool_invocations i,agentops.executions e
        WHERE a.team_id=agentops.scoped_team() AND agentops.can_access_team(a.team_id)
          AND a.invocation_id=i.id AND i.team_id=a.team_id
          AND i.execution_id=e.id AND e.team_id=i.team_id AND e.id=target
          AND e.state IN ('CANCELLED','CANCELLING') AND a.state IN ('PENDING','APPROVED')
          AND (e.requester_id=agentops.scoped_actor() OR EXISTS (
            SELECT FROM agentops.memberships m WHERE m.team_id=a.team_id
              AND m.user_id=agentops.scoped_actor() AND m.role='admin' AND m.active
          ))
        RETURNING a.id
      $cancel$;
      REVOKE ALL ON FUNCTION agentops.invalidate_cancelled_approvals(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.invalidate_cancelled_approvals(uuid) TO agentops_control;

      CREATE FUNCTION agentops.protect_approval_binding() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog AS $binding$
      BEGIN
        IF ROW(OLD.id,OLD.team_id,OLD.invocation_id,OLD.digest,OLD.expires_at,OLD.created_at)
          IS DISTINCT FROM ROW(NEW.id,NEW.team_id,NEW.invocation_id,NEW.digest,NEW.expires_at,NEW.created_at)
        THEN RAISE EXCEPTION 'Approval binding is immutable' USING ERRCODE='55000';
        END IF;
        IF OLD.state<>NEW.state AND NOT (
          (OLD.state='PENDING' AND NEW.state IN ('APPROVED','REJECTED','EXPIRED','INVALIDATED'))
          OR (OLD.state='APPROVED' AND NEW.state IN ('CONSUMED','INVALIDATED'))
        ) THEN RAISE EXCEPTION 'Invalid approval transition' USING ERRCODE='55000';
        END IF;
        IF current_user='agentops_control' AND NEW.state NOT IN ('APPROVED','REJECTED')
        THEN RAISE EXCEPTION 'Approval transition requires the gateway' USING ERRCODE='42501';
        END IF;
        RETURN NEW;
      END
      $binding$;
      REVOKE ALL ON FUNCTION agentops.protect_approval_binding() FROM PUBLIC;
      CREATE TRIGGER immutable_approval_binding BEFORE UPDATE ON agentops.approval_requests
        FOR EACH ROW EXECUTE FUNCTION agentops.protect_approval_binding();
    """)
    op.execute(RUNNER.format(wait="+e.approval_wait_seconds"))


def downgrade() -> None:
    op.execute(RUNNER.format(wait=""))
    op.execute("""
      DROP TRIGGER immutable_approval_binding ON agentops.approval_requests;
      DROP FUNCTION agentops.protect_approval_binding(),agentops.locate_approval(uuid),
        agentops.is_live_operator(uuid,uuid),agentops.lock_approval_invocation(uuid),
        agentops.invalidate_cancelled_approvals(uuid);
      REVOKE SELECT ON agentops.approval_requests,agentops.approval_decisions
        FROM agentops_gateway,agentops_control;
      REVOKE SELECT(id,team_id,execution_id,tool_version_id,ordinal,args_redacted,digest,state,revision)
        ON agentops.tool_invocations FROM agentops_control;
      REVOKE INSERT ON agentops.approval_requests FROM agentops_gateway;
      REVOKE INSERT ON agentops.approval_decisions FROM agentops_control;
      REVOKE UPDATE(state,revision,updated_at) ON agentops.approval_requests
        FROM agentops_gateway,agentops_control;
      REVOKE UPDATE(state,revision,updated_at) ON agentops.tool_invocations FROM agentops_gateway;
      REVOKE UPDATE(state,revision,updated_at,waiting_since,approval_wait_seconds)
        ON agentops.executions FROM agentops_gateway;
      ALTER TABLE agentops.executions DROP COLUMN waiting_since,DROP COLUMN approval_wait_seconds;
    """)
