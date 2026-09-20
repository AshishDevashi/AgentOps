"""Permit scoped policy resource lookup and atomic approval invalidation."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE FUNCTION agentops.locate_policy(resource uuid) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lookup$
        SELECT p.team_id FROM agentops.policies p WHERE p.id=resource AND agentops.is_active_member(p.team_id)
      $lookup$;
      CREATE FUNCTION agentops.invalidate_policy_approvals(target_team uuid, target_policy uuid) RETURNS void
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $invalidate$
      BEGIN
        IF target_team IS DISTINCT FROM agentops.scoped_team() OR NOT EXISTS (
          SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
          WHERE m.team_id=target_team AND m.user_id=agentops.scoped_actor()
            AND m.role='admin' AND m.active AND u.active
        ) THEN
          RAISE EXCEPTION 'Policy approval invalidation denied' USING ERRCODE='42501';
        END IF;
        UPDATE agentops.approval_requests a SET state='INVALIDATED',
          revision=a.revision+1,updated_at=statement_timestamp()
        FROM agentops.tool_invocations i, agentops.executions e, agentops.policy_versions v
        WHERE a.team_id=target_team AND a.state IN ('PENDING','APPROVED')
          AND i.team_id=a.team_id AND i.id=a.invocation_id
          AND e.team_id=i.team_id AND e.id=i.execution_id
          AND v.team_id=e.team_id AND v.id=e.policy_version_id AND v.policy_id=target_policy;
      END
      $invalidate$;
      REVOKE ALL ON FUNCTION agentops.locate_policy(uuid),agentops.invalidate_policy_approvals(uuid,uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.locate_policy(uuid),agentops.invalidate_policy_approvals(uuid,uuid)
        TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.invalidate_policy_approvals(uuid,uuid);
      DROP FUNCTION agentops.locate_policy(uuid);
    """)
