"""Linearize approver revocation and preserve auditable policy invalidation."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

BASE = """
  CREATE FUNCTION agentops.invalidate_policy_approvals(target_team uuid, target_policy uuid)
    RETURNS {result}
  LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $invalidate$
  BEGIN
    IF target_team IS DISTINCT FROM agentops.scoped_team() OR NOT EXISTS (
      SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id
      WHERE m.team_id=target_team AND m.user_id=agentops.scoped_actor()
        AND m.role='admin' AND m.active AND u.active
    ) THEN
      RAISE EXCEPTION 'Policy approval invalidation denied' USING ERRCODE='42501';
    END IF;
    {return_query}
    UPDATE agentops.approval_requests a SET state='INVALIDATED',
      revision=a.revision+1,updated_at=statement_timestamp()
    FROM agentops.tool_invocations i,agentops.executions e,agentops.policy_versions v
    WHERE a.team_id=target_team AND a.state IN ('PENDING','APPROVED')
      AND i.team_id=a.team_id AND i.id=a.invocation_id
      AND e.team_id=i.team_id AND e.id=i.execution_id
      AND v.team_id=e.team_id AND v.id=e.policy_version_id AND v.policy_id=target_policy
    {returning};
  END
  $invalidate$;
  REVOKE ALL ON FUNCTION agentops.invalidate_policy_approvals(uuid,uuid) FROM PUBLIC;
  GRANT EXECUTE ON FUNCTION agentops.invalidate_policy_approvals(uuid,uuid) TO agentops_control;
"""


def upgrade() -> None:
    op.execute("DROP FUNCTION agentops.invalidate_policy_approvals(uuid,uuid);")
    op.execute(
        BASE.format(
            result="TABLE(approval_id uuid,execution_id uuid,trace_id text)",
            return_query="RETURN QUERY",
            returning="RETURNING a.id,e.id,e.trace_id",
        )
    )
    op.execute("""
      CREATE FUNCTION agentops.lock_dispatch_approver(target uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $lock$
      BEGIN
        PERFORM 1 FROM agentops.approval_requests a
          JOIN agentops.approval_decisions d ON d.approval_id=a.id AND d.team_id=a.team_id
          JOIN agentops.tool_invocations i ON i.id=a.invocation_id AND i.team_id=a.team_id
          JOIN agentops.executions e ON e.id=i.execution_id AND e.team_id=i.team_id
          JOIN agentops.memberships m ON m.user_id=d.approver_id AND m.team_id=a.team_id
          JOIN agentops.users u ON u.id=m.user_id
        WHERE a.id=target AND a.team_id=agentops.scoped_team() AND a.state='APPROVED'
          AND a.expires_at>clock_timestamp() AND d.decision='approve'
          AND d.approver_id<>e.requester_id AND m.role='approver' AND m.active AND u.active
        FOR SHARE OF m,u;
        RETURN FOUND;
      END
      $lock$;
      REVOKE ALL ON FUNCTION agentops.lock_dispatch_approver(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.lock_dispatch_approver(uuid) TO agentops_gateway;
    """)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION agentops.invalidate_policy_approvals(uuid,uuid),agentops.lock_dispatch_approver(uuid);"
    )
    op.execute(BASE.format(result="void", return_query="", returning=""))
